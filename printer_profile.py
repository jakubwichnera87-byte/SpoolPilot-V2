"""One device-local, opt-in printer profile. Never includes a cloud token."""
import json
import os
from pathlib import Path
import stat
import sys
import tempfile

AAD=b"SpoolPilot V2 LAN profile 1"


def _windows(data,encrypt):
    import ctypes as c
    from ctypes import wintypes as w
    class Blob(c.Structure):
        _fields_=[("size",w.DWORD),("buffer",c.c_void_p)]
    source=c.create_string_buffer(data)
    plain=Blob(len(data),c.addressof(source))
    output=Blob()
    api=c.windll.crypt32
    operation=api.CryptProtectData if encrypt else api.CryptUnprotectData
    if not operation(c.byref(plain),None,None,None,None,1,c.byref(output)):
        raise c.WinError()
    try:
        return c.string_at(output.buffer,output.size)
    finally:
        c.windll.kernel32.LocalFree(c.c_void_p(output.buffer))


def _private(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size>32768:
        raise ValueError("Invalid local profile")
    if os.name!="nt":
        info=path.stat()
        if info.st_uid!=os.getuid() or stat.S_IMODE(info.st_mode)&0o077:
            raise ValueError("Unsafe permissions")
    return path.read_bytes()


def _linux(data,encrypt):
    from Cryptodome.Cipher import AES
    folder=Path(os.environ.get("XDG_CONFIG_HOME") or Path.home()/".config")/"spoolpilot-v2"
    keyfile=folder/"device.key"
    if encrypt:
        folder.mkdir(parents=True,mode=0o700,exist_ok=True)
    if folder.is_symlink() or folder.stat().st_uid!=os.getuid() or folder.stat().st_mode&0o077:
        raise ValueError("Unsafe key directory")
    if encrypt and not keyfile.exists():
        with os.fdopen(os.open(keyfile,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600),"wb") as stream:
            stream.write(os.urandom(32))
    key=_private(keyfile)
    if len(key)!=32:
        raise ValueError("Invalid device key")
    nonce=os.urandom(12) if encrypt else data[:12]
    cipher=AES.new(key,AES.MODE_GCM,nonce=nonce)
    cipher.update(AAD)
    if encrypt:
        ciphertext,tag=cipher.encrypt_and_digest(data)
        return nonce+tag+ciphertext
    return cipher.decrypt_and_verify(data[28:],data[12:28])


def _protect(data,encrypt):
    if hasattr(sys,"getandroidapilevel") or sys.platform=="android" or os.getenv("ANDROID_ROOT") and os.getenv("ANDROID_DATA"):
        from java import jclass
        vault=jclass("dev.spoolpilot.v2.LanKey")
        return str(vault.apply(data.decode("ascii"),encrypt)).encode("ascii")
    if os.name=="nt":
        return _windows(data,encrypt)
    return _linux(data,encrypt)


def location(database):
    return Path(str(database)+".lan")


def save(database,host,serial,code,pem):
    profile=json.dumps(dict(host=host,serial=serial,code=code,pem=pem),ensure_ascii=True).encode("ascii")
    data=_protect(profile,True)
    path=location(database)
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as out:
        tmp=Path(out.name)
        try:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        except Exception:
            out.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        os.replace(tmp,path)
    finally:
        tmp.unlink(missing_ok=True)


def load(database):
    try:
        value=json.loads(_protect(_private(location(database)),False))
        if set(value)=={"host","serial","code","pem"}:
            return value
    except Exception:
        pass
    raise ValueError("Nie można odczytać zapisanego połączenia. Skonfiguruj LAN ponownie.")


def forget(database):
    location(database).unlink(missing_ok=True)
