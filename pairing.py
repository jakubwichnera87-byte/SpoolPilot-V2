"""Opt-in TLS listener for scoped phone access, independent of the admin UI."""
from contextlib import closing
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
from pathlib import Path
import secrets
import ssl
from threading import Lock, Thread
from time import monotonic

from inventory import connect, field


def prepare(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS share_identity (
            id INTEGER PRIMARY KEY CHECK(id=1), uuid TEXT UNIQUE NOT NULL);
        INSERT OR IGNORE INTO share_identity VALUES(1,lower(hex(randomblob(16))));
        CREATE TABLE IF NOT EXISTS mobile_operations (
            operation TEXT PRIMARY KEY, digest TEXT NOT NULL);
    """)
    return db.execute("SELECT uuid FROM share_identity").fetchone()[0]


def apply_shelf(db, data):
    if not isinstance(data,dict) or set(data)!={"id","before","after","operation","database"}:
        raise ValueError("Niepoprawna edycja")
    rid = data["id"]
    if type(rid) is not int or not 1<=rid<=2**53-1:
        raise ValueError("Niepoprawna szpula")
    before = field(data,"before",False)
    after = field(data,"after",False)
    operation = field(data,"operation")
    digest = sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()
    with db:
        db.execute("BEGIN IMMEDIATE")
        if data["database"] != db.execute("SELECT uuid FROM share_identity").fetchone()[0]:
            return "rejected"
        seen = db.execute("SELECT digest FROM mobile_operations WHERE operation=?",(operation,)).fetchone()
        if seen:
            return "duplicate" if seen[0]==digest else "rejected"
        current = db.execute("""SELECT shelf FROM reels WHERE id=? AND
                             NOT EXISTS (SELECT 1 FROM archive WHERE reel_id=?)""",(rid,rid)).fetchone()
        if current is None:
            return "rejected"
        if current["shelf"] != before:
            return "conflict"
        db.execute("UPDATE reels SET shelf=?,version=version+1 WHERE id=?",(after,rid))
        db.execute("INSERT INTO mobile_operations VALUES(?,?)",(operation,digest))
        return "applied"


class Access:
    def __init__(self, address, fingerprint, clock=monotonic):
        self.address = address
        self.fingerprint = fingerprint
        self.clock = clock
        self.lock = Lock()
        self.pending = None
        self.authorized = {}

    def invite(self, writable=False):
        with self.lock:
            ticket = secrets.token_urlsafe(32)
            self.pending = (ticket,self.clock()+300,writable is True)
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

    def can_edit(self,token):
        with self.lock:
            return self.authorized.get(sha256(token.encode()).digest(),False)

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
        body = json.dumps(obj).encode()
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
        elif self.path=="/inventory" and self.server.access.valid(credential):
            with closing(connect(self.server.database)) as db:
                rows = db.execute("""SELECT id,name,material,color,grams,slot,shelf FROM reels
                                     WHERE id NOT IN (SELECT reel_id FROM archive) ORDER BY id""")
                return self.respond({"reels":[dict(row) for row in rows],
                                     "database":self.server.identity,
                                     "writable":self.server.access.can_edit(credential)})
        elif self.path=="/shelf" and self.server.access.can_edit(credential):
            try:
                length = int(self.headers.get("Content-Length",0))
                if not 0<length<=4096:
                    return self.respond({},400)
                data = json.loads(self.rfile.read(length))
                with closing(connect(self.server.database)) as db:
                    with self.server.access.lock:
                        if not self.server.access.authorized.get(sha256(credential.encode()).digest()):
                            return self.respond({},403)
                        outcome = apply_shelf(db,data)
                return self.respond({"status":outcome})
            except (ValueError,RecursionError):
                return self.respond({"status":"rejected"})
        self.respond({},403)


class PhoneServer(ThreadingHTTPServer):
    def __init__(self, ip, port, cert, key, database):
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

    def get_request(self):
        sock,peer = super().get_request()
        sock.settimeout(8)
        return self.tls.wrap_socket(sock,server_side=True,do_handshake_on_connect=False),peer

    def start(self):
        Thread(target=self.serve_forever,daemon=True).start()
