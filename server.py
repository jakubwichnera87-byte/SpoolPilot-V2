from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import recovery
import cloud
import feeders
from capture import Recorder
from pathlib import Path
from telemetry import Monitor
from slices import LIMIT, inspect_file
from inventory import connect, change, snapshot

monitor = Monitor()
recorder = None
phone = None
ROOT = Path(__file__).parent / "web"
DB = os.getenv("SPOOL_DB", str(Path.home() / ".spoolpilot-v2.sqlite"))
FILES = {"/path.js": ("path.js","text/javascript"),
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
            return self.reply(dict(monitor.read(),captureError=bool(recorder and recorder.error)))
        if self.path == "/state":
            with closing(connect(DB)) as db:
                db.execute("BEGIN")
                return self.reply(snapshot(db))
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
            if not 0 < size <= (LIMIT if upload else recovery.LIMIT if restore else 16384):
                return self.send_error(413)
            if upload:
                selected = self.headers.get("X-Plate")
                plate = int(selected) if selected is not None else None
                target=int(self.headers.get("X-Layer","1"))
                return self.reply(inspect_file(self.rfile.read(size),plate,target))
            if restore or self.path in ("/backup","/repair-preview","/repair-apply"):
                body = self.rfile.read(size).decode("utf-8-sig")
                with closing(connect(DB)) as db:
                    return self.reply(recovery.handle(db,self.path,body,monitor,self.headers.get("X-Preview")))
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict):
                raise ValueError("Niepoprawne dane")
            if phone and self.path == "/invite":
                return self.reply({"link":phone.access.invite(data.get("writable"),data.get("weighing"),data.get("telemetry"))})
            if phone and self.path == "/revoke":
                phone.access.revoke()
                return self.reply({"ok":True})
            with closing(connect(DB)) as db:
                if self.path in ("/ams-preview","/ams-apply"):
                    return self.reply(feeders.sync(db,monitor,data if self.path=="/ams-apply" else None))
                if self.path=="/cloud-preview":
                    return self.reply(cloud.parse(db,data))
                change(db, self.path[1:], data)
                self.reply({"ok": True})
        except (ValueError, RecursionError) as error:
            self.reply({"error": str(error)}, status=400)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="SpoolPilot V2")
    parser.add_argument("--browser",action="store_true",help="Open the local dashboard")
    parser.add_argument("--port",type=int,default=8090)
    parser.add_argument("--share",metavar="PRIVATE_IP")
    parser.add_argument("--cert")
    parser.add_argument("--key")
    parser.add_argument("--snapshot",metavar="FILE.sqlite",help="Save and verify a new SQLite backup, then exit")
    args = parser.parse_args()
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
        print(f"SpoolPilot V2 - {url}", flush=True)
        shutdown = None
        if os.getenv("SPOOL_HOST"):
            from lan import start
            from getpass import getpass
            recorder = Recorder(DB,os.environ["SPOOL_SERIAL"])
            shutdown = start(monitor, os.environ["SPOOL_HOST"], os.environ["SPOOL_SERIAL"],
                             getpass("Kod LAN drukarki: "), os.environ["SPOOL_CERT"],on_report=recorder)
        try:
            if args.share:
                from pairing import PhoneServer
                phone = PhoneServer(args.share,8443,args.cert,args.key,DB,monitor)
                phone.start()
            if args.browser:
                import webbrowser
                webbrowser.open(url)
            server.serve_forever()
        finally:
            if phone:
                phone.shutdown()
                phone.server_close()
            if shutdown:
                shutdown()
