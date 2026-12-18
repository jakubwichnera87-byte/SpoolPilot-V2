"""A pairing link authenticates one server certificate before any token is sent."""
from decimal import Decimal, DecimalException
import hashlib
import hmac
from http.client import HTTPResponse, HTTPException
import ipaddress
import json
from pathlib import Path
import re
import secrets
import socket
import sqlite3
from contextlib import closing
import ssl
import time
from threading import Lock, Thread

LINK = re.compile(r"spoolpilot://([0-9.]{7,15}):([0-9]{1,5})/([a-f0-9]{64})/([A-Za-z0-9_-]{43})")


def fetch(link, action, data=None):
    match = LINK.fullmatch(link)
    if not match or action not in ("pair","inventory","shelf","weigh","telemetry","memo"):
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
            body = json.dumps(data,ensure_ascii=False).encode() if data else b""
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


def clock_ms():
    return time.time_ns()//1000000


def uptime_ms():
    # CLOCK_BOOTTIME includes time spent asleep and survives app restarts.
    if hasattr(time,"CLOCK_BOOTTIME"):
        return time.clock_gettime_ns(time.CLOCK_BOOTTIME)//1000000
    return None


def inventory(session):
    fresh=fetch(session,"inventory")
    # Anchor elapsed offline time to the last response from this server.
    fresh["receivedMs"]=clock_ms()
    fresh["uptimeMs"]=uptime_ms()
    fresh.setdefault("serverMs",None)
    fresh.setdefault("printer",None)
    fresh.setdefault("notes",False)
    return fresh


def persist(path, state):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(state),encoding="ascii")
    temp.replace(path)


def operation_kind(entry):
    if "gross" in entry:
        return "weigh"
    return "memo" if entry.get("memo") is True else "shelf"


def permitted(state, kind):
    return state.get({"memo":"notes","weigh":"weighing","shelf":"writable"}[kind]) is True


def pending_view(state):
    for key, entry in state["pending"].items():
        if operation_kind(entry)=="memo" and not permitted(state,"memo"):
            yield dict(id=entry["id"],operation=entry["operation"],memo=True,outcome="denied")
        else:
            yield dict(entry,outcome=state.get("outcomes",{}).get(key))


def matching_plan(printer,cloud):
    if not cloud:
        return True
    estimate=printer["values"]["forecast"]
    planned=round(estimate["before"]*100)-round(estimate["after"]*100)
    mass,source,plastic,conflict=cloud
    return (not conflict and mass==planned and (not source or source==estimate["slot"])
            and (not plastic or plastic==printer.get("feedCheck",{}).get("material")))


def compatible_feed(db,rid,printer,key,digest):
    """Check all observed material and slot changes, including while the PC was off."""
    slot=printer["values"]["forecast"]["slot"]
    events=db.execute("""SELECT e.slot,i.issue FROM feed_events e LEFT JOIN feed_issues i
                         ON i.event=e.id WHERE e.run_id=?""",(rid,)).fetchall()
    if len(events)!=1 or tuple(events[0])!=(slot,None) or db.execute("""SELECT 1 FROM run_plans WHERE run_id=? AND (skipped OR conflict)
                                      UNION ALL SELECT 1 FROM local_skips WHERE run_id=?""",(rid,rid)).fetchone():
        return False
    check=printer.get("feedCheck",{})
    estimate=printer["values"]["forecast"]
    planned=round(estimate["before"]*100)-round(estimate["after"]*100)
    pc_layers=printer["values"].get("total_layer_num")
    local_layers=db.execute("SELECT layers FROM runs WHERE id=?",(rid,)).fetchone()[0]
    if pc_layers and local_layers and pc_layers!=local_layers:
        return False
    archive=db.execute("SELECT mass,single_tool,plate FROM run_plans WHERE run_id=?",(rid,)).fetchone()
    if archive:
        plate=printer["values"].get("platePlan",{}).get("plate")
        if not archive[1] or archive[0]!=planned or (plate and archive[2] and plate!=archive[2]):
            return False
    cloud=db.execute("SELECT mass,slot,material,conflict FROM local_cloud_checks WHERE run_id=?",(rid,)).fetchone()
    if not matching_plan(printer,cloud):
        return False
    row=db.execute("SELECT material,color,tag,conflict FROM local_trays WHERE run_id=? AND slot=?",
                   (rid,slot)).fetchone()
    if not row:
        return True
    material,color,tag,conflict=row
    if conflict or material and material!=check.get("material") or color and color!=check.get("color"):
        return False
    if tag and check.get("tag"):
        proof=hmac.new(key,(digest+"."+tag).encode(),hashlib.sha256).hexdigest()
        return hmac.compare_digest(check["tag"],proof)
    return True


def cached_result(directory,printer,expected=None):
    """Match only the same printer and job observed independently on the phone."""
    digest=printer.pop("match",None)
    if not digest:
        return
    path=Path(directory)/"inventory.sqlite"
    if not path.is_file():
        return
    try:
        state=json.loads((Path(directory)/"phone-session").read_text(encoding="ascii"))
        key=LINK.fullmatch(state["session"])[4].encode()
        if expected and not hmac.compare_digest(digest,hmac.new(key,expected.encode(),hashlib.sha256).hexdigest()):
            return
        stamp=printer.get("receivedMs",state["receivedMs"])
        if not 0<=clock_ms()-stamp<=7*86400000:
            return "review"
        estimate=printer["values"]["forecast"]
        if any(row.get("id")==estimate["reel"] and "gross" in row for row in state["pending"].values()):
            return "review"
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as db:
            db.execute("BEGIN")
            for rid,identity,phase in db.execute("""SELECT id,identity,phase FROM runs
                    WHERE finished IS NOT NULL ORDER BY id DESC LIMIT 100"""):
                if not hmac.compare_digest(digest,hmac.new(key,identity.encode(),hashlib.sha256).hexdigest()):
                    continue
                if phase=="FAILED":
                    return "failed"
                if phase=="FINISH" and compatible_feed(db,rid,printer,key,digest):
                    return "finished"
                return "review"
    except (OSError,ValueError,TypeError,KeyError,AttributeError,sqlite3.Error):
        return


def finished_projection(directory,expected):
    """Provide an estimate to a local notification, without connecting to the PC."""
    try:
        state=json.loads((Path(directory)/"phone-session").read_text(encoding="ascii"))
        printer=state.get("printer")
        if printer and expected and cached_result(directory,printer,expected)=="finished":
            return printer["values"]["forecast"]
    except (OSError,ValueError,TypeError,KeyError,AttributeError):
        return


def view(state, **extra):
    if not state:
        return json.dumps(dict(paired=False,**extra))
    return json.dumps(dict(paired=True,host=LINK.fullmatch(state["session"])[1],
                           reels=state["reels"],writable=state["writable"],
                           weighing=state.get("weighing",False),printer=state.get("printer"),
                           notes=permitted(state,"memo"),pending=list(pending_view(state)),
                           lastSync=state.get("lastSync"),**extra))


NETWORK_ERRORS=(OSError,ValueError,TypeError,KeyError,HTTPException,RecursionError,AttributeError)
SERVER_OUTCOMES=("applied","duplicate","conflict","rejected","clock","denied")


def send_pending(path, state):
    """Checkpoint acknowledgements separately so a retry never recreates an operation."""
    pending=state["pending"]
    outcomes=state["outcomes"]
    receipt=dict(startedMs=clock_ms(),total=len(pending),items=[])
    state["lastSync"]=receipt
    summary={}
    for key,entry in list(pending.items()):
        kind=operation_kind(entry)
        try:
            outcome=fetch(state["session"],kind,entry)["status"] if permitted(state,kind) else "denied"
            if outcome not in SERVER_OUTCOMES:
                raise ValueError("Nieznany wynik synchronizacji")
        except NETWORK_ERRORS:
            # Delivery may already have succeeded. Keep the original operation id.
            outcome="retry"
        summary[outcome]=summary.get(outcome,0)+1
        receipt["items"].append(dict(id=entry["id"],kind=kind,outcome=outcome))
        if outcome in ("applied","duplicate"):
            del pending[key]
            outcomes.pop(key,None)
        else:
            outcomes[key]=outcome
        persist(path,state)
        if outcome=="retry":
            break
    return summary


_session_lock=Lock()
_background_lock=Lock()
_last_lookup=None
_next_lookup=0
_attempts=0


def _matches(printer,key,expected):
    return (isinstance(printer,dict) and isinstance(printer.get("match"),str)
            and hmac.compare_digest(printer["match"],hmac.new(key,expected.encode(),hashlib.sha256).hexdigest()))


def saved_plan(directory,expected,slot,cloud=None):
    """Match the cached task locally, without reading pairing credentials into the UI."""
    path=Path(directory)/"phone-session"
    try:
        state=json.loads(path.read_bytes())
        key=LINK.fullmatch(state["session"])[4].encode()
        printer=state["printer"]
        from capture import cloud_evidence
        if not _matches(printer,key,expected) or not matching_plan(printer,cloud_evidence(cloud)):
            return
        stamp=printer.get("receivedMs",state["receivedMs"])
        if not 0<=clock_ms()-stamp<=7*86400000:
            return
        estimate=printer["values"]["forecast"]
        if slot==estimate["slot"] and not any("gross" in row and row.get("id")==estimate["reel"]
                                                for row in state.get("pending",{}).values()):
            database=Path(directory)/"inventory.sqlite"
            if database.is_file():
                with closing(sqlite3.connect(database.as_uri()+"?mode=ro",uri=True)) as db:
                    db.execute("BEGIN")
                    run=db.execute("SELECT id,finished FROM runs WHERE identity=?",(expected,)).fetchone()
                    if run and (run[1] or not compatible_feed(db,run[0],printer,key,printer["match"])):
                        return
            summary=dict(slot=slot,after=estimate["after"])
            if estimate.get("studio"):
                summary.update(studio=True,planned=estimate["planned"])
            return summary
    except (*NETWORK_ERRORS,sqlite3.Error):
        return


def _fetch_plan(directory,expected):
    """Only copy a forecast for the observed task. No outbox writes or network sync."""
    path=Path(directory)/"phone-session"
    try:
        # Atomic file replacement means the background read never sees a partial save.
        original=path.read_bytes()
        state=json.loads(original)
        if not isinstance(state.get("printer"),dict) or state.get("pending"):
            return False
        session=state["session"]
        key=LINK.fullmatch(session)[4].encode()
        if _matches(state["printer"],key,expected):
            return True
        fresh=inventory(session)
        if state.get("database")!=fresh.get("database") or not _matches(fresh.get("printer"),key,expected):
            return False
        with _session_lock:
            if original!=path.read_bytes():
                return False
            state["printer"]=dict(fresh["printer"],receivedMs=fresh["receivedMs"])
            persist(path,state)
            return True
    except NETWORK_ERRORS:
        return False


def request_plan(directory,expected):
    """Called from foreground-service ticks, never wait on a PC in the widget thread."""
    global _last_lookup,_next_lookup,_attempts
    if not expected or not _background_lock.acquire(blocking=False):
        return
    if _last_lookup!=(directory,expected):
        _last_lookup=(directory,expected)
        _next_lookup=_attempts=0
    if time.monotonic()<_next_lookup or _attempts>=6:
        _background_lock.release()
        return
    _attempts+=1
    _next_lookup=time.monotonic()+(15,30,60,120,240,480)[_attempts-1]

    def read():
        global _attempts
        try:
            if _fetch_plan(directory,expected):
                _attempts=6
        finally:
            _background_lock.release()

    Thread(target=read,daemon=True,name="phone-plan").start()


def remote(directory,action,link):
    with _session_lock:
        data=json.loads(_remote(directory,action,link))
    printer=data.get("printer")
    if printer and "match" in printer:
        if data.get("cached"):
            result=cached_result(directory,printer)
            if result:
                printer["phoneResult"]=result
        printer.pop("match",None)
    if printer:
        printer.pop("feedCheck",None)
    return json.dumps(data)


def _remote(directory,action,link):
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
            fresh = inventory(session)
            if state and state["pending"] and state["database"]!=fresh["database"]:
                return view(state,error="Inna baza. Zachowano pierwotną kolejkę.")
            state = dict(session=session,pending=state["pending"] if state else {},**fresh)
            persist(path,state)
            return view(state)
        if not state:
            return view(None)
        pending = state["pending"]
        outcomes=state.setdefault("outcomes",{})
        if action in ("queue","memo","weigh","discard","resolve"):
            data = json.loads(link)
            rid = str(data["id"])
            row = next((r for r in state["reels"] if str(r["id"])==rid),None)
            # Old sessions keyed both kinds by reel id. Keep original keys and
            # operation ids so that retries remain idempotent after an upgrade.
            entries={key:item for key,item in pending.items() if str(item["id"])==rid}
            if action in ("discard","resolve"):
                matches=[key for key,item in entries.items() if data.get("operation")==item["operation"]]
                if not data.get("operation") and len(entries)==1 and action=="discard":
                    matches=list(entries)
                if len(matches)!=1:
                    return view(state,error="Odśwież kolejkę przed zmianą.",cached=True)
                key=matches[0]
                prior=pending[key]
                if action=="discard":
                    del pending[key]
                else:
                    kind=operation_kind(prior)
                    if (not row or kind=="weigh" or not permitted(state,kind)
                            or data.get("server")!=row[kind]):
                        return view(state,error="Odśwież dane przed rozstrzygnięciem konfliktu.",cached=True)
                    pending[key]=dict(prior,before=row[kind],operation=secrets.token_hex(16))
            else:
                kind="shelf" if action=="queue" else action
                if not row or any(operation_kind(item)==kind for item in entries.values()):
                    return view(state,error="Sprawdź szpulę i kolejkę.",cached=True)
                # Older pairs cannot distinguish a physical change from metadata.
                if entries and ((kind=="weigh" and not row.get("scaleToken")) or
                                any("gross" in item and not (item.get("scaleToken") and row.get("scaleToken"))
                                    for item in entries.values())):
                    return view(state,error="Najpierw zsynchronizuj poprzednią zmianę.",cached=True)
                key=kind+":"+rid
                entry=dict(id=row["id"],operation=secrets.token_hex(16),database=state["database"])
                if action=="weigh":
                    if not state.get("weighing"):
                        return view(state,error="Brak uprawnienia do ważenia.",cached=True)
                    gross=Decimal(str(data["gross"]))
                    if (not gross.is_finite() or not 0<=gross<=20000000 or gross!=gross.quantize(Decimal(".01"))
                            or not 0<=gross-Decimal(str(row["tare"]))<=10000000):
                        return view(state,error="Sprawdź masę brutto i tarę.",cached=True)
                    if state.get("serverMs") is None:
                        return view(state,error="Odśwież dane z serwera obsługującego czas ważenia.",cached=True)
                    elapsed=clock_ms()-state["receivedMs"]
                    uptime=uptime_ms()
                    if state.get("uptimeMs") is not None and uptime is not None:
                        interval=uptime-state["uptimeMs"]
                        elapsed=interval if abs(interval-elapsed)<=5000 else -1
                    if elapsed<0:
                        return view(state,error="Zmieniono zegar. Odśwież dane i zważ ponownie.",cached=True)
                    if row.get("scaleToken"):
                        entry["scaleToken"]=row["scaleToken"]
                    pending[key]=dict(entry,version=row["version"],gross=str(gross),
                                      measuredMs=state["serverMs"]+elapsed)
                else:
                    value = data["after"].strip()
                    if not permitted(state,kind) or len(value)>(1000 if kind=="memo" else 80):
                        return view(state,error="Nie można dodać zmiany.",cached=True)
                    if kind=="memo":
                        entry["memo"]=True
                    if row[kind]!=value:
                        pending[key]=dict(entry,before=row[kind],after=value)
            outcomes.pop(key,None)
            persist(path,state)
            return view(state,cached=True)
        session = state["session"]
        summary=send_pending(path,state) if action=="sync" and pending else {}
        if summary.get("retry"):
            return view(state,summary=summary,cached=True,
                        error="Brak potwierdzenia. Sprawdź połączenie i dostęp. Ponów synchronizację bez ponownego wpisywania zmiany.")
        try:
            fresh = inventory(session)
        except NETWORK_ERRORS:
            if not summary:
                raise
            return view(state,summary=summary,cached=True,
                        error="Odebrano wyniki zmian. Nie pobrano stanu magazynu. Wybierz Odśwież.")
        if state["database"] and fresh["database"]!=state["database"]:
            raise ValueError("Inna baza")
        state["weighing"]=False
        state.update(fresh)
        persist(path,state)
        return view(state,**({"summary":summary} if summary else {}))
    except DecimalException:
        return view(state,error="Sprawdź masę brutto.",cached=True)
    except NETWORK_ERRORS:
        return view(state,error="Sprawdź połączenie, certyfikat lub ważność linku.",cached=True)

def widget(directory):
    """Read only the scoped status, leaving the phone cache and outbox untouched."""
    path=Path(directory)/"phone-session"
    try:
        if path.exists():
            state=json.loads(path.read_text(encoding="ascii"))
            if state.get("printer") is not None:
                return json.dumps(fetch(state["session"],"telemetry"))
        return "null"
    except NETWORK_ERRORS:
        return json.dumps(dict(status="offline",values={}))
