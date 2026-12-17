"""A pairing link authenticates one server certificate before any token is sent."""
import hashlib
import hmac
from http.client import HTTPResponse, HTTPException
import ipaddress
import json
from pathlib import Path
import re
import secrets
import socket
import ssl

LINK = re.compile(r"spoolpilot://([0-9.]{7,15}):([0-9]{1,5})/([a-f0-9]{64})/([A-Za-z0-9_-]{43})")


def fetch(link, action, data=None):
    match = LINK.fullmatch(link)
    if not match or action not in ("pair","inventory","shelf"):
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
            body = json.dumps(data).encode() if data else b""
            channel.sendall((f"POST /{action} HTTP/1.1\r\nHost: {ip}:{port}\r\n"
                             f"Authorization: Bearer {token}\r\nContent-Length: {len(body)}\r\n"
                             "Connection: close\r\n\r\n").encode("ascii")+body)
            with HTTPResponse(channel) as response:
                response.begin()
                if response.status!=200:
                    raise ValueError("Brak dostępu. Wygeneruj nowy link na serwerze.")
                payload = response.read(4194305)
                if len(payload)>4194304:
                    raise ValueError("Za duży magazyn")
                return json.loads(payload)


def persist(path, state):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(state),encoding="ascii")
    temp.replace(path)


def view(state, **extra):
    if not state:
        return json.dumps(dict(paired=False,**extra))
    return json.dumps(dict(paired=True,host=LINK.fullmatch(state["session"])[1],
                           reels=state["reels"],writable=state["writable"],
                           pending=list(state["pending"].values()),**extra))


def remote(directory,action,link):
    path = Path(directory)/"phone-session"
    state = None
    try:
        if action=="forget":
            path.unlink(missing_ok=True)
            return view(None)
        if path.exists():
            saved = path.read_text(encoding="ascii")
            state = (dict(session=saved,reels=[],pending={},database=None,writable=False)
                     if LINK.fullmatch(saved) else json.loads(saved))
        if action=="pair":
            link = link.strip()
            if state and state["pending"] and link.rsplit("/",1)[0]!=state["session"].rsplit("/",1)[0]:
                return view(state,error="Rozwiąż kolejkę przed zmianą serwera.")
            token = fetch(link,"pair")["token"]
            if not re.fullmatch(r"[A-Za-z0-9_-]{43}",token):
                raise ValueError("Niepoprawna odpowiedź")
            session = link.rsplit("/",1)[0]+"/"+token
            fresh = fetch(session,"inventory")
            if state and state["pending"] and state["database"]!=fresh["database"]:
                return view(state,error="Inna baza. Zachowano pierwotną kolejkę.")
            state = dict(session=session,pending=state["pending"] if state else {},**fresh)
            persist(path,state)
            return view(state)
        if not state:
            return view(None)
        pending = state["pending"]
        if action in ("queue","discard"):
            data = json.loads(link)
            rid = str(data["id"])
            if action=="discard":
                pending.pop(rid,None)
            else:
                row = next((r for r in state["reels"] if str(r["id"])==rid),None)
                value = data["after"].strip()
                if not state["writable"] or not row or len(value)>80 or rid in pending:
                    raise ValueError("Nie można dodać zmiany")
                if row["shelf"]!=value:
                    pending[rid] = dict(id=row["id"],before=row["shelf"],after=value,
                                        operation=secrets.token_hex(16),database=state["database"])
            persist(path,state)
            return view(state,cached=True)
        session = state["session"]
        summary = {}
        if action=="sync" and state["writable"]:
            for rid,entry in list(pending.items()):
                outcome = fetch(session,"shelf",entry)["status"]
                summary[outcome] = summary.get(outcome,0)+1
                if outcome in ("applied","duplicate"):
                    del pending[rid]
                    persist(path,state)
        fresh = fetch(session,"inventory")
        if state["database"] and fresh["database"]!=state["database"]:
            raise ValueError("Inna baza")
        state.update(fresh)
        persist(path,state)
        return view(state,**({"summary":summary} if summary else {}))
    except (OSError,ValueError,TypeError,KeyError,HTTPException,RecursionError,AttributeError):
        return view(state,error="Sprawdź połączenie, certyfikat lub ważność linku.",cached=True)
