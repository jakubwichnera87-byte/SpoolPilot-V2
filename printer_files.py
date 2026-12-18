"""Read-only implicit FTPS with the same device identity as Bambu LAN."""
from contextlib import closing
from ftplib import FTP, FTP_TLS, Error, error_perm
from io import BytesIO
import json
import secrets
import socket
import ssl
import tempfile
from threading import Lock, Timer
from time import monotonic

from slices import LIMIT, inspect_stream, plate_curve

FOLDERS=("/", "/cache", "/model")


class MultipleArchives(ValueError):
    pass


def valid(name):
    return (isinstance(name,str) and 0<len(name)<=255 and name.isprintable()
            and name==name.strip() and not name.startswith((".", "-"))
            and not any(c in name for c in "/\\:*?[]")
            and name.lower().endswith((".3mf",".gcode")))


class LoginDenied(Error):
    """The printer refused USER/PASS before the file commands started."""


class Implicit(FTP_TLS):
    def open(self,host,port,code):
        self.host=host
        with socket.create_connection((host,port),timeout=self.timeout) as plain:
            self.af=plain.family
            self.sock=self.context.wrap_socket(plain,server_hostname=host)
        self.file=self.sock.makefile("r",encoding="utf-8")
        self.getresp()
        try:
            self.login("bblp",code)
        except error_perm as exc:
            if str(exc).startswith("530"):
                raise LoginDenied("Login refused") from None
            raise
        self.prot_p()

    def ntransfercmd(self,cmd,rest=None):
        # Passive connections always use the authenticated control peer's IP.
        plain,size=FTP.ntransfercmd(self,cmd,rest)
        with plain:
            channel=self.context.wrap_socket(plain,server_hostname=self.host,session=self.sock.session)
        return channel,size

    def receive(self,command,out,limit):
        deadline=monotonic()+90
        with self.transfercmd(command) as stream:
            while True:
                block=stream.recv(65536)
                if not block:
                    break
                if monotonic()>deadline or out.tell()+len(block)>limit:
                    raise ValueError("Przekroczono limit rozmiaru lub czasu pobierania FTPS.")
                out.write(block)
        self.voidresp()


class PrinterFiles:
    def __init__(self,host,code,tls,port=990,directory=None):
        self.host=host
        self.code=code
        self.tls=tls
        self.port=port
        self.directory=directory
        self.lock=Lock()
        self.stream=None
        self.token=None
        self.timer=None

    def clear(self):
        if self.timer:
            self.timer.cancel()
            self.timer=None
        if self.stream is not None:
            self.stream.close()
        self.stream=self.token=None

    def expire(self,token,started):
        with self.lock:
            if self.token==token and self.started==started:
                self.clear()

    def renew(self):
        if self.timer:
            self.timer.cancel()
        self.started=monotonic()
        self.timer=Timer(900,self.expire,args=(self.token,self.started))
        self.timer.daemon=True
        self.timer.start()

    def close(self):
        with self.lock:
            self.clear()
            self.code=None

    def remote(self,folder,name=None,alternatives=()):
        if folder not in FOLDERS or name is not None and not valid(name) or not all(map(valid,alternatives)):
            raise ValueError("Sprawdź katalog i nazwę G-code lub 3MF.")
        with closing(Implicit(context=self.tls,timeout=12)) as ftp:
            ftp.open(self.host,self.port,self.code)
            ftp.cwd(folder)
            def files():
                listing=BytesIO()
                ftp.voidcmd("TYPE A")
                ftp.receive("NLST",listing,512*1024)
                names={line.removeprefix(folder.rstrip("/")+"/").removeprefix("./")
                       for line in listing.getvalue().decode("utf-8").splitlines()}
                return sorted(filter(valid,names),key=str.casefold)
            if name is None:
                return dict(files=files())
            ftp.voidcmd("TYPE I")
            try:
                size=ftp.size(name)
            except error_perm as error:
                if str(error)[:3] not in ("500","502","504"):
                    raise
                size=None
            if alternatives:
                # Some printers keep the previous slice under the other extension.
                # Require one exact candidate. The explicit project_file path is exempt.
                need_listing=size is None
                for other in alternatives:
                    if need_listing:
                        break
                    try:
                        need_listing=ftp.size(other) is None
                    except error_perm as error:
                        if str(error).startswith("550"):
                            continue
                        if str(error)[:3] not in ("500","502","504"):
                            raise
                        need_listing=True
                    if not need_listing:
                        raise MultipleArchives
                if need_listing:
                    existing={n.casefold() for n in files()}
                    if name.casefold() not in existing:
                        raise error_perm("550 Missing archive")
                    if any(n.casefold() in existing for n in alternatives):
                        raise MultipleArchives
                    ftp.voidcmd("TYPE I")
            if size is not None and not 0<size<=LIMIT:
                raise ValueError("Pusty plik lub przekroczono 64 MiB.")
            self.clear()
            stream=tempfile.TemporaryFile(dir=self.directory)
            try:
                ftp.receive("RETR "+name,stream,LIMIT)
                if size is not None and stream.tell()!=size:
                    raise ValueError("Niepełny plik z drukarki. Ponów pobieranie.")
                result=inspect_stream(stream)
            except BaseException:
                stream.close()
                raise
            self.stream=stream
            self.token=secrets.token_urlsafe(24)
            self.renew()
            return dict(result,token=self.token)

    def perform(self,data):
        if not self.lock.acquire(blocking=False):
            raise ValueError("Trwa odczyt pliku. Spróbuj za chwilę.")
        try:
            if not self.code:
                raise ValueError("Sesja LAN została zakończona.")
            action=data.get("action")
            if action=="list":
                return self.remote(data.get("folder"))
            if action=="open" and valid(data.get("name")):
                return self.remote(data.get("folder"),data["name"])
            if self.token and data.get("token")==self.token:
                if action=="release":
                    self.clear()
                    return dict(ok=True)
                if action=="inspect":
                    plate=data.get("plate")
                    if plate is not None and type(plate) is not int:
                        raise ValueError("Sprawdź płytę.")
                    self.renew()
                    return inspect_stream(self.stream,plate,data.get("layer",1))
            raise ValueError("Wybierz plik z drukarki ponownie.")
        finally:
            self.lock.release()


def request(source,body):
    try:
        if not source:
            raise ValueError("Najpierw skonfiguruj połączenie LAN drukarki.")
        data=json.loads(body)
        if not isinstance(data,dict):
            raise ValueError("Sprawdź wybór pliku.")
        result=source.perform(data)
    except LoginDenied:
        result=dict(error="Drukarka odrzuciła logowanie FTPS. Sprawdź kod LAN tej drukarki.")
    except ssl.SSLCertVerificationError:
        result=dict(error="Certyfikat FTPS nie zgadza się z certyfikatem LAN lub utracił ważność.")
    except (OSError,Error,EOFError,UnicodeError,RecursionError,OverflowError):
        result=dict(error="Błąd FTPS. Sprawdź dostęp LAN, certyfikat, katalog i plik drukarki.")
    except ValueError as error:
        result=dict(error=str(error))
    return json.dumps(result,separators=(",",":"))


def locate_job(name, file, plate):
    """Use a printer-supplied location, or derive the two exact archive names in its cache."""
    import re
    if not isinstance(file,str) or not isinstance(name,str):
        return ()
    if isinstance(plate,str) and re.fullmatch("[1-9][0-9]{0,3}",plate):
        plate=int(plate)
    if plate is not None and (type(plate) is not int or not 1<=plate<=9999):
        return ()
    part=re.fullmatch(r"(?:/?(?:data/)?Metadata/)?plate_([0-9]{1,4})\.gcode",file,re.I)
    if part:
        if not int(part[1]) or plate and plate!=int(part[1]):
            return ()
        plate=int(part[1])
    elif file:
        if file.startswith("/sdcard/"):
            file=file.removeprefix("/sdcard")
        parent,_,leaf=file.rpartition("/")
        folder=(parent or "/") if "/" in file else "/cache"
        if folder not in FOLDERS or not valid(leaf):
            return ()
        return ((folder,leaf,plate),)
    if not name or not name.strip() or len(name)>240 or name!=name.strip():
        return ()
    # Only a project title is encoded. Never reinterpret an arbitrary file path.
    if name.startswith(("/","\\")) or any(seg in (".","..") for seg in name.replace("\\","/").split("/")):
        return ()
    reserved='/\\:*?"<>|'
    name="".join(format(ord(c),"02x") if c in reserved else c for c in name)
    names=(name,) if valid(name) else (name+".3mf",name+".gcode.3mf")
    return tuple(("/cache",leaf,plate) for leaf in names if valid(leaf))


def announced_file(command):
    """Extract only a local filename, plate, job and optional transfer checksum."""
    import re
    from urllib.parse import unquote,urlsplit
    if not isinstance(command,dict) or command.get("command")!="project_file" or command.get("result") not in (None,"success"):
        return
    url=command.get("url")
    task=command.get("subtask_id")
    if type(task) not in (int,str) or not re.fullmatch(r"[1-9][0-9]{0,30}",str(task)):
        return
    if not isinstance(url,str) or not url.isprintable() or len(url)>1024:
        return
    try:
        split=urlsplit(url)
        if split.scheme!="file" or split.netloc or split.query or split.fragment:
            return
        path=unquote(split.path,errors="strict")
    except ValueError:
        return
    folder,_,name=path.rpartition("/")
    if folder in ("/sdcard","/sdcard/cache","/sdcard/model"):
        folder=folder.removeprefix("/sdcard")
    if not path.startswith("/") or (folder or "/") not in FOLDERS or not valid(name):
        return
    plate=command.get("plate_idx")
    if type(plate) not in (int,str) or not re.fullmatch("[1-9][0-9]{0,3}",str(plate)):
        return
    digest=command.get("md5")
    if digest in (None,"","0"):
        digest=None
    elif not isinstance(digest,str) or not re.fullmatch("[a-fA-F0-9]{32}",digest):
        return
    return str(task),(folder or "/",name,int(plate)),digest.lower() if digest else None


def inspect_job(source,candidates,layers,digest=None):
    """Isolate automatic reads from the file kept open by the interactive planner."""
    probe=PrinterFiles(source.host,source.code,source.tls,source.port,source.directory)
    try:
        for folder,name,plate in candidates:
            try:
                other=tuple(leaf for directory,leaf,_ in candidates if directory==folder and leaf!=name)
                summary=probe.remote(folder,name,other)
            except error_perm as exc:
                if str(exc).startswith("550"):
                    continue
                raise
            if digest:
                from hashlib import md5
                checksum=md5(usedforsecurity=False)
                probe.stream.seek(0)
                while block:=probe.stream.read(65536):
                    checksum.update(block)
                if checksum.hexdigest()!=digest:
                    return {"reason":"identity"}
                probe.stream.seek(0)
            if "plates" in summary:
                if plate not in summary["plates"]:
                    return {"reason":"plate"}
                summary=probe.perform(dict(action="inspect",token=summary["token"],plate=plate))
            if plate and summary.get("plate") and summary["plate"]!=plate:
                return {"reason":"plate"}
            if summary.get("layers")!=layers:
                return {"reason":"layers"}
            mass=summary.get("grams")
            if not mass or not 0<mass<=100000:
                return {"reason":"weight"}
            single=(sum(g>0 for g in summary["tools"])==1 and not summary["count"])
            result=dict(grams=mass,plate=summary.get("plate"),layers=layers,single=single)
            if single and "materials" in summary:
                # Tool numbers belong to the slicer, not to AMS slot numbers.
                tool=next(i for i,g in enumerate(summary["tools"]) if g>0)
                names=summary["materials"]
                if tool>=len(names) or not names[tool]:
                    result["single"]=False
                else:
                    result["material"]=names[tool]
            curve=plate_curve(summary)
            if curve:
                result["curve"]=curve
            return result
        return {"reason":"missing"}
    except MultipleArchives:
        return {"reason":"ambiguous"}
    except LoginDenied:
        return {"reason":"login"}
    except ssl.SSLCertVerificationError:
        return {"reason":"certificate"}
    except error_perm:
        return {"reason":"access"}
    except (OSError,Error,EOFError,ValueError,RecursionError,OverflowError):
        return {"reason":"transfer"}
    finally:
        probe.close()
