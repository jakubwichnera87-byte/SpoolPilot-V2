"""Opt-in TLS listener for scoped phone access, independent of the admin UI."""
from contextlib import closing
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import hmac
import json
from pathlib import Path
import secrets
import ssl
from threading import RLock, Thread
from time import monotonic, time_ns
from datetime import datetime, timezone, timedelta

from inventory import EditConflict, connect, field, update_profile_fields, weigh


def prepare(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS share_identity (
            id INTEGER PRIMARY KEY CHECK(id=1), uuid TEXT UNIQUE NOT NULL);
        INSERT OR IGNORE INTO share_identity VALUES(1,lower(hex(randomblob(16))));
        CREATE TABLE IF NOT EXISTS mobile_operations (
            operation TEXT PRIMARY KEY, digest TEXT NOT NULL);
        -- Local concurrency tokens never enter a portable inventory backup.
        CREATE TABLE IF NOT EXISTS scale_tokens (
            reel_id INTEGER PRIMARY KEY REFERENCES reels(id) ON DELETE CASCADE,
            token TEXT NOT NULL);
        INSERT OR IGNORE INTO scale_tokens SELECT id,lower(hex(randomblob(16))) FROM reels;
        CREATE TRIGGER IF NOT EXISTS new_scale_token AFTER INSERT ON reels
        BEGIN
            INSERT INTO scale_tokens VALUES(NEW.id,lower(hex(randomblob(16))));
        END;
        -- A change to notes, barcode or shelf does not invalidate a weighing.
        DROP TRIGGER IF EXISTS revise_scale_token;
        CREATE TRIGGER IF NOT EXISTS revise_scale_token_v2
        AFTER UPDATE OF grams,tare,name,material,color,slot,price ON reels
        WHEN OLD.shelf IS NEW.shelf OR OLD.grams IS NOT NEW.grams OR OLD.tare IS NOT NEW.tare
          OR OLD.name IS NOT NEW.name OR OLD.material IS NOT NEW.material
          OR OLD.color IS NOT NEW.color OR OLD.slot IS NOT NEW.slot OR OLD.price IS NOT NEW.price
        BEGIN
            UPDATE scale_tokens SET token=lower(hex(randomblob(16))) WHERE reel_id=NEW.id;
        END;
        CREATE TRIGGER IF NOT EXISTS measured_scale_token AFTER INSERT ON measurements
        BEGIN
            UPDATE scale_tokens SET token=lower(hex(randomblob(16))) WHERE reel_id=NEW.reel_id;
        END;
    """)
    return db.execute("SELECT uuid FROM share_identity").fetchone()[0]


def apply_shelf(db,data):
    return apply_change(db,data,"shelf")


def apply_change(db,data,kind):
    if kind not in ("weigh","shelf","memo"):
        raise ValueError("Nieznana operacja")
    fields={"version","gross"} if kind=="weigh" else {"before","after"}
    if kind=="memo":
        fields.add("memo")
    if kind=="weigh" and isinstance(data,dict):
        fields.update({"measuredMs","scaleToken"}.intersection(data))
    if not isinstance(data,dict) or set(data)!={"id","operation","database"}|fields:
        raise ValueError("Niepoprawna edycja")
    rid = data["id"]
    if type(rid) is not int or not 1<=rid<=2**53-1:
        raise ValueError("Niepoprawna szpula")
    if kind!="weigh":
        if kind=="memo" and data["memo"] is not True:
            raise ValueError("Niepoprawna notatka")
        limit = 1000 if kind=="memo" else 80
        before = field(data,"before",False,limit)
        after = field(data,"after",False,limit)
    elif type(data["version"]) is not int:
        raise ValueError("Niepoprawna wersja szpuli")
    operation = field(data,"operation")
    digest = sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()
    with db:
        db.execute("BEGIN IMMEDIATE")
        if data["database"] != db.execute("SELECT uuid FROM share_identity").fetchone()[0]:
            return "rejected"
        seen = db.execute("SELECT digest FROM mobile_operations WHERE operation=?",(operation,)).fetchone()
        if seen:
            return "duplicate" if seen[0]==digest else "rejected"
        current = db.execute("""SELECT * FROM reels WHERE id=? AND
                             NOT EXISTS (SELECT 1 FROM archive WHERE reel_id=?)""",(rid,rid)).fetchone()
        if current is None:
            return "rejected"
        if kind=="weigh":
            if "scaleToken" in data:
                guard=db.execute("SELECT token FROM scale_tokens WHERE reel_id=?",(rid,)).fetchone()
                if not guard or guard[0]!=data["scaleToken"] or not 1<=data["version"]<=current["version"]:
                    return "conflict"
            elif current["version"]!=data["version"]:
                return "conflict"
            measured=None
            if "measuredMs" in data:
                stamp=data["measuredMs"]
                if type(stamp) is not int or not 0<stamp<=time_ns()//1000000:
                    return "clock"
                measured=(datetime(1970,1,1,tzinfo=timezone.utc)+timedelta(milliseconds=stamp)
                          ).replace(tzinfo=None).isoformat(" ",timespec="milliseconds")
                if db.execute("""SELECT 1 FROM measurements WHERE reel_id=?
                                 AND julianday(created)>julianday(?)""",(rid,measured)).fetchone():
                    return "clock"
            weigh(db,current,data,measured)
        else:
            try:
                update_profile_fields(db,dict(id=rid,patch={kind:dict(before=before,after=after)}))
            except EditConflict:
                return "conflict"
        db.execute("INSERT INTO mobile_operations VALUES(?,?)",(operation,digest))
        return "applied"


class Access:
    def __init__(self, address, fingerprint, clock=monotonic):
        self.address = address
        self.fingerprint = fingerprint
        self.clock = clock
        self.lock = RLock()
        self.pending = None
        self.authorized = {}

    def invite(self, writable=False, weighing=False, telemetry=False, notes=False):
        with self.lock:
            ticket = secrets.token_urlsafe(32)
            roles=(("shelf",writable),("weigh",weighing),("telemetry",telemetry),("memo",notes))
            self.pending = (ticket,self.clock()+300,frozenset(k for k,v in roles if v is True))
            return f"spoolpilot://{self.address}/{self.fingerprint}/{ticket}"

    def exchange(self, ticket):
        with self.lock:
            if (not self.pending or self.clock()>=self.pending[1] or
                    not secrets.compare_digest(ticket,self.pending[0])):
                return None
            writable = self.pending[2]
            self.pending = None
            token = secrets.token_urlsafe(32)
            self.authorized[sha256(token.encode()).digest()] = writable
            return token

    def valid(self, token):
        with self.lock:
            return sha256(token.encode()).digest() in self.authorized

    def can_edit(self,token,kind="shelf"):
        with self.lock:
            return kind in self.authorized.get(sha256(token.encode()).digest(),())

    def revoke(self):
        with self.lock:
            self.authorized.clear()
            self.pending = None


class PhoneHandler(BaseHTTPRequestHandler):
    def handle(self):
        try:
            super().handle()
        except (ConnectionError,ssl.SSLError,TimeoutError):
            # A client can reject the certificate before sending a request.
            self.close_connection = True

    def log_message(self, *args):
        pass

    def respond(self, obj, status=200):
        body = json.dumps(obj,ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type","application/json")
        self.send_header("Cache-Control","no-store")
        self.send_header("Content-Length",str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        header = self.headers.get("Authorization","")
        if not header.startswith("Bearer ") or not header.isascii() or len(header)!=50:
            return self.respond({},403)
        credential = header[7:]
        if self.path=="/pair":
            token = self.server.access.exchange(credential)
            if token:
                return self.respond({"token":token})
        elif self.path=="/telemetry" and self.server.access.can_edit(credential,"telemetry"):
            return self.respond(self.server.readings())
        elif self.path=="/inventory" and self.server.access.valid(credential):
            with self.server.access.lock, closing(connect(self.server.database)) as db:
                db.execute("BEGIN")
                if (not self.server.access.valid(credential) or
                        db.execute("SELECT uuid FROM share_identity").fetchone()[0]!=self.server.identity):
                    return self.respond({},403)
                weighing=self.server.access.can_edit(credential,"weigh")
                notes=self.server.access.can_edit(credential,"memo")
                columns="id,name,material,color,grams,slot,shelf"
                if notes:
                    columns+=",COALESCE((SELECT memo FROM material_details WHERE reel_id=reels.id),'') AS memo"
                if weighing:
                    columns+=",tare,version,(SELECT token FROM scale_tokens WHERE reel_id=reels.id) AS scaleToken"
                rows = db.execute(f"""SELECT {columns} FROM reels
                                     WHERE id NOT IN (SELECT reel_id FROM archive) ORDER BY id""")
                payload={"reels":[dict(row) for row in rows],
                                     "database":self.server.identity,"weighing":weighing,"notes":notes,
                                     "serverMs":time_ns()//1000000,
                                     "printer":self.server.readings(credential) if self.server.access.can_edit(credential,"telemetry") else None,
                                     "writable":self.server.access.can_edit(credential)}
            return self.respond(payload)
        elif self.path in ("/shelf","/weigh","/memo") and self.server.access.can_edit(credential,self.path[1:]):
            try:
                length = int(self.headers.get("Content-Length",0))
                if not 0<length<=(16384 if self.path=="/memo" else 4096):
                    return self.respond({},400)
                data = json.loads(self.rfile.read(length))
                with closing(connect(self.server.database)) as db:
                    with self.server.access.lock:
                        if self.path[1:] not in self.server.access.authorized.get(sha256(credential.encode()).digest(),()):
                            return self.respond({},403)
                        outcome = apply_change(db,data,self.path[1:])
                return self.respond({"status":outcome})
            except (ValueError,RecursionError):
                return self.respond({"status":"rejected"})
        self.respond({},403)


class PhoneServer(ThreadingHTTPServer):
    def __init__(self, ip, port, cert, key, database, monitor=None, recorder=None):
        self.recorder=recorder
        self.monitor=monitor
        address = ipaddress.IPv4Address(ip)
        if not (address.is_private and not address.is_unspecified and
                not address.is_multicast and not address.is_reserved):
            raise ValueError("Wybierz prywatny adres serwera")
        self.tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.tls.minimum_version = ssl.TLSVersion.TLSv1_2
        self.tls.load_cert_chain(cert,key)
        der = ssl.PEM_cert_to_DER_cert(Path(cert).read_text(encoding="ascii").strip())
        self.database = database
        with closing(connect(database)) as db:
            self.identity = prepare(db)
        super().__init__((str(address),port),PhoneHandler)
        self.access = Access(f"{address}:{self.server_port}",sha256(der).hexdigest())

    def readings(self,credential=None):
        import lan
        binding={}
        current=self.recorder() if self.recorder else None
        report=(lan.local_readings(self.monitor,current,binding=binding) if self.monitor
                else dict(status="disabled",values={}))
        allowed=("state","cooling","mc_percent","layer_num","total_layer_num","mc_remaining_time",
                 "nozzle_temper","bed_temper","chamber_temper","active","slots","platePlan","cloudPlan","forecast")
        result=dict(status=report["status"],time=report.get("time",0),etaMs=report.get("etaMs"),
                    values={k:v for k,v in report["values"].items() if k in allowed})
        if credential and "identity" in binding:
            result["match"]=hmac.new(credential.encode(),binding["identity"].encode(),sha256).hexdigest()
            result["feedCheck"]={k:binding[k] for k in ("material","color")}
            if binding["tag"]:
                # Bind to this task and pairing. Never send a reusable RFID digest.
                tag=(result["match"]+"."+binding["tag"]).encode()
                result["feedCheck"]["tag"]=hmac.new(credential.encode(),tag,sha256).hexdigest()
        return result

    def get_request(self):
        sock,peer = super().get_request()
        sock.settimeout(8)
        return self.tls.wrap_socket(sock,server_side=True,do_handshake_on_connect=False),peer

    def start(self):
        Thread(target=self.serve_forever,daemon=True).start()
