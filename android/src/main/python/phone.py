"""A pairing link authenticates one server certificate before any token is sent."""
import hashlib
import hmac
from http.client import HTTPResponse, HTTPException
import ipaddress
import json
from pathlib import Path
import re
import socket
import ssl

LINK = re.compile(r"spoolpilot://([0-9.]{7,15}):([0-9]{1,5})/([a-f0-9]{64})/([A-Za-z0-9_-]{43})")


def fetch(link, action):
    match = LINK.fullmatch(link)
    if not match or action not in ("pair","inventory"):
        raise ValueError("Niepoprawny link")
    ip, port, fingerprint, token = match.groups()
    addr = ipaddress.IPv4Address(ip)
    if not addr.is_private or addr.is_reserved or addr.is_unspecified or not 1<=int(port)<=65535:
        raise ValueError("Niepoprawny adres")
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    # Self-signed endpoint. Authenticate the exact DER digest on this same
    # socket before sending HTTP. No redirects, retries or new connections.
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    with socket.create_connection((ip,int(port)),timeout=6) as raw:
        with ctx.wrap_socket(raw,server_hostname=ip) as channel:
            digest = hashlib.sha256(channel.getpeercert(binary_form=True)).hexdigest()
            if not hmac.compare_digest(digest,fingerprint):
                raise ValueError("Certyfikat nie pasuje do linku parowania")
            channel.sendall((f"POST /{action} HTTP/1.1\r\nHost: {ip}:{port}\r\n"
                             f"Authorization: Bearer {token}\r\nContent-Length: 0\r\n"
                             "Connection: close\r\n\r\n").encode("ascii"))
            with HTTPResponse(channel) as response:
                response.begin()
                if response.status!=200:
                    raise ValueError("Brak dostępu. Wygeneruj nowy link na serwerze.")
                payload = response.read(4194305)
                if len(payload)>4194304:
                    raise ValueError("Za duży magazyn")
                return json.loads(payload)


def remote(directory,action,link):
    path = Path(directory)/"phone-session"
    try:
        if action=="forget":
            path.unlink(missing_ok=True)
            return '{"paired":false}'
        if action=="pair":
            link = link.strip()
            token = fetch(link,"pair")["token"]
            if not re.fullmatch(r"[A-Za-z0-9_-]{43}",token):
                raise ValueError("Niepoprawna odpowiedź")
            session = link.rsplit("/",1)[0]+"/"+token
            temp = path.with_suffix(".tmp")
            temp.write_text(session,encoding="ascii")
            temp.replace(path)
        if not path.exists():
            return '{"paired":false}'
        session = path.read_text(encoding="ascii")
        match = LINK.fullmatch(session)
        if not match:
            raise ValueError("Sparuj urządzenie ponownie")
        result = fetch(session,"inventory")
        return json.dumps(dict(paired=True,host=match[1],reels=result["reels"]))
    except (OSError,ValueError,TypeError,KeyError,HTTPException,RecursionError):
        return json.dumps(dict(error="Sprawdź połączenie, certyfikat lub ważność linku.",
                               paired=path.exists()))
