"""Opt-in TLS listener for a read-only phone view, independent of the admin UI."""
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

from inventory import connect


class Access:
    def __init__(self, address, fingerprint, clock=monotonic):
        self.address = address
        self.fingerprint = fingerprint
        self.clock = clock
        self.lock = Lock()
        self.pending = None
        self.authorized = set()

    def invite(self):
        with self.lock:
            ticket = secrets.token_urlsafe(32)
            self.pending = (ticket,self.clock()+300)
            return f"spoolpilot://{self.address}/{self.fingerprint}/{ticket}"

    def exchange(self, ticket):
        with self.lock:
            if (not self.pending or self.clock()>=self.pending[1] or
                    not secrets.compare_digest(ticket,self.pending[0])):
                return None
            self.pending = None
            token = secrets.token_urlsafe(32)
            self.authorized.add(sha256(token.encode()).digest())
            return token

    def valid(self, token):
        with self.lock:
            return sha256(token.encode()).digest() in self.authorized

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
                return self.respond({"reels":[dict(row) for row in rows]})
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
        super().__init__((str(address),port),PhoneHandler)
        self.access = Access(f"{address}:{self.server_port}",sha256(der).hexdigest())

    def get_request(self):
        sock,peer = super().get_request()
        sock.settimeout(8)
        return self.tls.wrap_socket(sock,server_side=True,do_handshake_on_connect=False),peer

    def start(self):
        Thread(target=self.serve_forever,daemon=True).start()
