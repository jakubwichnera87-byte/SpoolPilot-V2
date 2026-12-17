from contextlib import closing, nullcontext
from threading import Lock
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import sys
import recovery
import cloud
import bambu
import printer_files
import printer_profile
import feeders
import stations
import lan
from capture import Recorder
from pathlib import Path
from telemetry import Monitor
from slices import LIMIT, inspect_file
from inventory import connect, change, snapshot

files_source=None
shutdown=None
admin_lock = Lock()
monitor = Monitor()
recorder = None
phone = None
ROOT = Path(__file__).parent / "web"
DB = os.getenv("SPOOL_DB", str(Path.home() / ".spoolpilot-v2.sqlite"))
FILES = {"/path.js": ("path.js","text/javascript"),
         "/stations.js": ("stations.js","text/javascript"),
         "/repair.js": ("repair.js","text/javascript"),
         "/cloud.js": ("cloud.js","text/javascript"),
         "/recovery.js": ("recovery.js","text/javascript"),
         "/maintenance.js": ("maintenance.js","text/javascript"),
         "/workshop.js": ("workshop.js","text/javascript"),
         "/labels.js": ("labels.js","text/javascript"), "/qr.mjs": ("qr.mjs","text/javascript"),
         "/pairing.js": ("pairing.js","text/javascript"),"/slices.js": ("slices.js","text/javascript"),
         "/live.js": ("live.js","text/javascript"), "/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
         "/ledger.mjs": ("ledger.mjs","text/javascript"),
         "/reconcile.js": ("reconcile.js","text/javascript"),
         "/planner.mjs": ("planner.mjs", "text/javascript"),
         "/analysis.mjs": ("analysis.mjs", "text/javascript"), "/style.css": ("style.css", "text/css")}


class Handler(BaseHTTPRequestHandler):
    def reply(self, body, mime="application/json", status=200):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(body)

    def valid_host(self):
        return self.headers.get("Host") in [f"{host}:{self.server.server_port}"
                                            for host in ("127.0.0.1", "localhost")]

    def do_GET(self):
        if not self.valid_host():
            return self.send_error(403)
        if self.path in FILES:
            name, mime = FILES[self.path]
            return self.reply((ROOT / name).read_bytes(), mime)
        if self.path == "/sharing":
            return self.reply({"enabled":phone is not None})
        if self.path == "/telemetry":
            return self.reply(dict(lan.local_readings(monitor,recorder),captureError=bool(recorder and recorder.error),
                                   saved=printer_profile.location(DB).is_file(),saveError=getattr(monitor,"save_error",False)))
        if self.path == "/state":
            with closing(connect(DB)) as db:
                db.execute("BEGIN")
                return self.reply(dict(snapshot(db),epoch=recovery.epoch(db)))
        self.send_error(404)

    def do_POST(self):
        upload = self.path == "/slice"
        expected = "application/octet-stream" if upload else "application/json"
        if (not self.valid_host() or self.headers.get("Origin") != "http://" + self.headers["Host"]
                or self.headers.get_content_type() != expected):
            return self.send_error(403)
        try:
            size = int(self.headers.get("Content-Length", 0))
            restore = self.path in ("/preview","/recover","/legacy-preview")
            if not 0 < size <= (LIMIT if upload else 2*recovery.LIMIT+1024 if self.path=="/replace" else recovery.LIMIT if restore else 16384):
                return self.send_error(413)
            if upload:
                selected = self.headers.get("X-Plate")
                plate = int(selected) if selected is not None else None
                target=int(self.headers.get("X-Layer","1"))
                return self.reply(inspect_file(self.rfile.read(size),plate,target))
            body = self.rfile.read(size).decode("utf-8-sig")
            if self.path=="/printer-files":
                return self.reply(printer_files.request(files_source,body).encode())
            if self.path=="/bambu":
                return self.reply(bambu.request(body).encode())
            with admin_lock, closing(connect(DB)) as db:
                if self.headers.get("X-Database","")!=recovery.epoch(db):
                    raise ValueError("Baza została zastąpiona. Odśwież stronę.")
                result=self.execute_action(db,body,restore)
            self.reply(result)
        except (ValueError, RecursionError) as error:
            self.reply({"error": str(error)}, status=400)


    def execute_action(self,db,body,restore):
        global shutdown,recorder,files_source
        if restore or self.path in ("/backup","/combine-preview","/combine-apply","/repair-preview","/repair-apply","/replace"):
            rotate=phone is not None and self.path=="/replace"
            with phone.access.lock if rotate else nullcontext():
                result=recovery.handle(db,self.path,body,monitor,self.headers.get("X-Preview"))
                if rotate:
                    phone.access.revoke()
                    phone.identity=db.execute("SELECT uuid FROM share_identity").fetchone()[0]
                return result
        data=json.loads(body)
        if not isinstance(data,dict):
            raise ValueError("Niepoprawne dane")
        if self.path=="/station":
            return stations.configure(db,data,monitor)
        if self.path=="/lan":
            if data.get("stop") is True:
                if shutdown:
                    shutdown()
                    if files_source: files_source.close()
                    shutdown=recorder=files_source=None
            elif shutdown or monitor.read()["status"]!="disabled":
                raise ValueError("Najpierw rozłącz bieżącą sesję.")
            else:
                settings=lan.settings(DB,db,data)
                if settings is not None:
                    return settings
                shutdown,recorder,files_source=lan.session(monitor,DB,db,data)
            return {"ok":True}
        if phone and self.path == "/invite":
            return {"link":phone.access.invite(data.get("writable"),data.get("weighing"),data.get("telemetry"),data.get("notes"))}
        if phone and self.path == "/revoke":
            phone.access.revoke()
        elif self.path in ("/ams-preview","/ams-apply"):
            return feeders.sync(db,monitor,data if self.path=="/ams-apply" else None)
        elif self.path=="/cloud-preview":
            return cloud.preview(db,data,monitor)
        else:
            change(db,self.path[1:],data,monitor=monitor)
        return {"ok":True}


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="SpoolPilot V2")
    parser.add_argument("--desktop",action="store_true",help=argparse.SUPPRESS)
    parser.add_argument("--diagnostics",action="store_true",help="Print a read-only aggregate report and exit")
    parser.add_argument("--mcp",action="store_true",help="Serve one read-only diagnostic tool over stdio")
    parser.add_argument("--browser",action="store_true",help="Open the local dashboard")
    parser.add_argument("--port",type=int,default=8090)
    parser.add_argument("--share",metavar="PRIVATE_IP")
    parser.add_argument("--cert")
    parser.add_argument("--key")
    parser.add_argument("--snapshot",metavar="FILE.sqlite",help="Save and verify a new SQLite backup, then exit")
    parser.add_argument("sliced",nargs="?",help="Read a sliced file for a local plan proposal and exit")
    parser.add_argument("--name",help="Final slicer output name")
    parser.add_argument("--plate",type=int,help="Plate number for a multi-plate project")
    args = parser.parse_args()
    if args.mcp or args.diagnostics:
        if len(sys.argv)!=2:
            parser.error("Diagnostykę uruchom jako osobne polecenie.")
        import diagnostics
        if args.mcp:
            diagnostics.serve(DB)
        else:
            print(json.dumps(diagnostics.report(DB)))
        raise SystemExit(0)
    if args.sliced:
        import sqlite3
        from studio import submit
        if args.snapshot or args.browser or args.share or args.desktop:
            parser.error("Wybierz jedną operację.")
        try:
            output=args.name or os.getenv("SLIC3R_PP_OUTPUT_NAME")
            print(json.dumps(submit(DB,args.sliced,output,args.plate)))
        except (sqlite3.Error,OSError,ValueError,OverflowError):
            parser.error("Nie przyjęto planu. Sprawdź nazwę, płytę i masy narzędzi w planerze V2.")
        raise SystemExit(0)
    if args.name or args.plate is not None:
        parser.error("Podaj plik po cięciu.")
    if args.snapshot:
        import sqlite3
        try:
            print(recovery.sqlite_snapshot(DB,args.snapshot))
        except (sqlite3.Error,OSError,ValueError) as error:
            parser.error(str(error))
        raise SystemExit(0)
    if args.share and not (args.cert and args.key):
        parser.error("--share wymaga --cert i --key")
    if not 0 <= args.port <= 65535:
        parser.error("Port poza zakresem")
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        url = f"http://127.0.0.1:{server.server_port}"
        shutdown = None
        if os.getenv("SPOOL_HOST"):
            from lan import start, printer_tls
            from getpass import getpass
            try:
                with closing(connect(DB)) as db:
                    stations.check_device(db,os.environ.get("SPOOL_SERIAL"),os.environ["SPOOL_HOST"])
            except ValueError as error:
                parser.error(str(error))
            recorder = Recorder(DB,os.environ["SPOOL_SERIAL"])
            if args.desktop:
                line=sys.stdin.buffer.readline(131)
                if not line.endswith(b"\n") or len(line)>129:
                    parser.error("Niepoprawny kod LAN")
                code=line.rstrip(b"\r\n").decode("ascii")
                del line
            else:
                code=getpass("Kod LAN drukarki: ")
            tls=printer_tls(os.environ["SPOOL_CERT"])
            files_source=printer_files.PrinterFiles(os.environ["SPOOL_HOST"],code,tls)
            shutdown = start(monitor, os.environ["SPOOL_HOST"], os.environ["SPOOL_SERIAL"],
                             code, tls,port=int(os.getenv("SPOOL_MQTT_PORT","8883")),
                             on_report=recorder,files=files_source)
            del code
        try:
            if args.share:
                from pairing import PhoneServer
                phone = PhoneServer(args.share,8443,args.cert,args.key,DB,monitor,lambda:recorder)
                phone.start()
            print(f"SpoolPilot V2 - {url}", flush=True)
            if args.browser:
                import webbrowser
                webbrowser.open(url)
            if args.desktop:
                from threading import Thread
                def parent_lifetime():
                    try:
                        sys.stdin.buffer.read(1)
                    finally:
                        server.shutdown()
                Thread(target=parent_lifetime,daemon=True).start()
            server.serve_forever()
        finally:
            if phone:
                phone.shutdown()
                phone.server_close()
            if shutdown:
                shutdown()
                if files_source: files_source.close()
