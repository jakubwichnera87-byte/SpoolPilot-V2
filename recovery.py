"""Portable V2 inventory backup. No SQL or connection data in the interchange."""
from contextlib import closing, nullcontext
from datetime import datetime, timezone
from hashlib import sha256
import json
import math
import hmac
import secrets
import sqlite3
import maintenance
import workshop
import feeders
import capture
import cloud
import repair
import stations

from inventory import connect, cost_defaults

LIMIT = 16 * 1024 * 1024
# Each backup version adds a group of tables. Their order also satisfies
# foreign keys. Uploaded names never enter SQL.
GENERATIONS = (
    ("reels","archive","profiles","jobs","annotations","usage",
     "measurements","shopping","receipts","drying","workshop_events"),
    ("material_details",),
    ("imported_usage",),
    maintenance.TABLES,
    ("energy",),
    feeders.TABLES,
    ("variants",),
    capture.TABLES,
    cloud.TABLES,
    workshop.TABLES,
    ("dry_intervals",),
    ("cost_defaults",),
    ("weigh_guards",),
    (*stations.TABLES,"feed_issues"),
    ("imported_plans",),
    ("depletion",),
    ("run_plans",),
    ("usage_basis",),
)
FORMATS = tuple(f"SpoolPilot-V2/{n+1}" for n in range(len(GENERATIONS)))
FORMAT = FORMATS[-1]
TABLES = tuple(name for group in GENERATIONS for name in group)
SEQUENCES = ("reels","jobs","shopping","drying")


def encode(value):
    return json.dumps(value,ensure_ascii=True,allow_nan=False,separators=(",",":"))


_proof_key = secrets.token_bytes(32)


def contents(db):
    tables = {name:[list(row) for row in db.execute(f"SELECT * FROM {name} ORDER BY rowid")]
              for name in TABLES}
    seq = {key:value for key,value in db.execute("SELECT name,seq FROM sqlite_sequence ORDER BY name")
           if key in SEQUENCES and value}
    return dict(tables=tables,sequence=seq)


def fingerprint(db):
    return sha256(encode(contents(db)).encode()).hexdigest()


def epoch(db):
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='restore_epoch'").fetchone():
        return db.execute("SELECT token FROM restore_epoch").fetchone()[0]
    return ""


def proof(digest):
    return hmac.digest(_proof_key,digest.encode(),"sha256").hex()


def export(db):
    with db:
        db.execute("BEGIN")
        content = encode(dict(created=datetime.now(timezone.utc).isoformat(),**contents(db)))
    document = encode(dict(format=FORMAT,sha256=sha256(content.encode()).hexdigest(),content=content))
    if len(document)>LIMIT:
        raise ValueError("Kopia przekracza 16 MiB. Zachowaj plik SQLite po zamknięciu serwera.")
    return document


def decode(document):
    if not isinstance(document,str) or len(document)>LIMIT:
        raise ValueError("Kopia przekracza limit 16 MiB")
    try:
        envelope = json.loads(document)
        version=FORMATS.index(envelope["format"])+1
        payload = envelope["content"]
        if not isinstance(payload,str) or sha256(payload.encode()).hexdigest()!=envelope["sha256"]:
            raise ValueError()
        content = json.loads(payload)
        for group in GENERATIONS[version:]:
            for name in group:
                if not isinstance(content["tables"],dict) or name in content["tables"]:
                    raise ValueError()
                content["tables"][name]=[]
        if (not isinstance(content["tables"],dict) or set(content["tables"])!=set(TABLES)
                or not isinstance(content["sequence"],dict)
                or not set(content["sequence"]).issubset(SEQUENCES)):
            raise ValueError()
        datetime.fromisoformat(content["created"])
        return content
    except (ValueError,TypeError,KeyError,RecursionError,OverflowError) as exc:
        raise ValueError("Niepoprawna kopia V2 lub suma kontrolna") from exc


def empty(db):
    return (not any(db.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone() for table in TABLES)
            and not db.execute("SELECT 1 FROM sqlite_sequence WHERE seq>0").fetchone())


def populate(db, data):
    for table in TABLES:
        rows = data["tables"][table]
        columns = list(db.execute(f"PRAGMA table_info({table})"))
        if not isinstance(rows,list):
            raise ValueError("Niepoprawna tabela")
        for row in rows:
            if not isinstance(row,list) or len(row)!=len(columns):
                raise ValueError("Niezgodny układ danych")
            for column,value in zip(columns,row):
                if value is None and not column["notnull"] and not column["pk"]:
                    continue
                if column["type"]=="TEXT":
                    valid = isinstance(value,str) and "\x00" not in value
                else:
                    valid = type(value) in (int,float) and abs(value)<2**53 and math.isfinite(value)
                    if column["pk"]:
                        valid = valid and type(value) is int and value>0
                if not valid:
                    raise ValueError("Niewłaściwy typ danych")
        placeholders = ",".join("?" for _ in columns)
        db.executemany(f"INSERT INTO {table} VALUES({placeholders})",rows)
    for table in SEQUENCES:
        saved = data["sequence"].get(table,0)
        highest = db.execute(f"SELECT COALESCE(MAX(id),0) FROM {table}").fetchone()[0]
        if type(saved) is not int or not highest<=saved<2**53:
            raise ValueError("Niepoprawna numeracja")
        db.execute("DELETE FROM sqlite_sequence WHERE name=?",(table,))
        if saved:
            db.execute("INSERT INTO sqlite_sequence(name,seq) VALUES(?,?)",(table,saved))
    if db.execute("""SELECT 1 FROM order_details d JOIN shopping s ON s.id=d.order_id
                     WHERE d.refills>s.quantity OR typeof(d.refills)!='integer'""").fetchone():
        raise ValueError("Nieprawidłowa liczba wkładów")
    for row in db.execute("SELECT imported FROM weigh_guards"):
        cloud.instant(row[0])
    stations.validate(db)
    if db.execute("PRAGMA foreign_key_check").fetchone() or db.execute("PRAGMA integrity_check").fetchone()[0]!="ok":
        raise ValueError("Błąd spójności danych")


def summary(db):
    active,grams=db.execute("""SELECT count(*),coalesce(sum(round(grams*100)),0)
                               FROM reels WHERE id NOT IN (SELECT reel_id FROM archive)""").fetchone()
    costs=cost_defaults(db)
    profiles=db.execute("SELECT count(*) FROM stations").fetchone()[0]
    return dict(**(dict(stations=profiles) if profiles else {}),
                **(dict(defaults=costs) if costs["revision"] else {}),active=active,grams=round(grams/100,2),
                favorites=db.execute("SELECT count(*) FROM annotations WHERE favorite=1").fetchone()[0],
                openOrders=db.execute("SELECT count(*) FROM shopping WHERE closed=0").fetchone()[0],
                unfinished=db.execute("SELECT count(*) FROM runs WHERE finished IS NULL AND phase!='MIGRATED'").fetchone()[0])


def obstacle(db):
    if db.execute("SELECT 1 FROM runs WHERE finished IS NULL AND phase!='MIGRATED'").fetchone():
        return "Poczekaj na zapis zakończenia druku LAN."
    if db.execute("SELECT 1 FROM drying WHERE status='running'").fetchone():
        return "Zakończ aktywne suszenie przed zastąpieniem danych."


def rotate_epoch(db):
    db.execute("CREATE TABLE IF NOT EXISTS restore_epoch(token TEXT NOT NULL)")
    db.execute("DELETE FROM restore_epoch")
    db.execute("INSERT INTO restore_epoch VALUES(lower(hex(randomblob(16))))")


def replace_contents(db,data):
    for table in reversed(TABLES):
        db.execute(f"DELETE FROM {table}")
    populate(db,data)
    rotate_epoch(db)
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='share_identity'").fetchone():
        db.execute("UPDATE share_identity SET uuid=lower(hex(randomblob(16)))")
        db.execute("DELETE FROM mobile_operations")


def recover(db, document, apply=False,monitor=None,ticket=None,replacement=None):
    data = decode(document)
    try:
        with closing(connect(":memory:")) as test:
            with test:
                populate(test,data)
                backup=repair.fingerprint(test)
                details=summary(test)
                source=fingerprint(test)
                blank=empty(test)
        window=monitor.restore_window(document,ticket,apply) if monitor else nullcontext({})
        with db:
            db.execute("BEGIN IMMEDIATE" if apply else "BEGIN")
            ready = empty(db)
            target=fingerprint(db)
            current=summary(db)
            pending=capture.unconfirmed(db)
            if (details.get("stations") or current.get("stations")) and monitor and monitor.read()["status"]!="disabled":
                pending="Rozłącz drukarkę przed odtworzeniem profili."
            if pending and apply:
                raise ValueError(pending)
            reason=obstacle(db)
            if blank or source==target:
                reason="Pusta lub identyczna kopia. Dostępny tylko podgląd."
            if apply and replacement is not None:
                if ready or reason:
                    raise ValueError(reason or "Baza jest pusta")
                if replacement.get("confirm")!="ZASTĄP" or replacement.get("target")!=target:
                    raise ValueError("Brak potwierdzenia lub zmiana danych. Ponów podgląd.")
                if replacement.get("proof")!=proof(target):
                    raise ValueError("Sprawdź zapisaną kopię obecnej bazy.")
                replace_contents(db,data)
            elif apply:
                if not ready:
                    raise ValueError("Odtwarzanie wymaga nowej, pustej bazy V2")
                populate(db,data)
                if details.get("stations"):
                    rotate_epoch(db)
            if apply:
                db.execute("DELETE FROM studio_inbox")
            if apply and fingerprint(db)!=source:
                raise ValueError("Zapisane dane różnią się od sprawdzonej kopii. Wycofano zmiany.")
            # If telemetry changed during validation or insertion, roll back.
            with window as guard:
                if apply:
                    db.commit()
        if pending:
            guard=dict(guard,blocked=pending,ticket=None)
        tables = data["tables"]
        return dict(**guard,target=target,source=source,proof=proof(source),current=current,
                    obstacle=reason,details=details,backup=backup,created=data["created"],empty=ready,restored=apply,
                    counts={k:len(tables[k]) for k in ("reels","archive","jobs","drying","shopping",*maintenance.TABLES,*capture.TABLES)})
    except (sqlite3.Error,OverflowError,UnicodeError) as exc:
        raise ValueError("Nie można odtworzyć danych V2") from exc


def preview_legacy(db, body,monitor=None):
    # Stage only supported fields. The original export can contain credentials.
    from decimal import Decimal
    from migrate import build
    try:
        if len(body.encode("utf-8"))>LIMIT:
            raise ValueError("Limit eksportu to 16 MiB.")
        data=json.loads(body.lstrip("\ufeff"),parse_float=Decimal)
        with closing(connect(":memory:")) as staged:
            report=build(staged,data)
            if not (report["active"] or report["archived"] or report["prints"] or report["service_tasks"] or report["service_logs"] or report["shopping"]):
                raise ValueError("Brak szpul, wydruków, zakupów i danych serwisowych.")
            document=export(staged)
        preview=recover(db,document,monitor=monitor)
        ready=preview["empty"] and not preview.get("blocked")
        return dict(report=report,details=preview["details"],ticket=preview.get("ticket"),
                    blocked=preview.get("blocked"),document=document if ready else None)
    except (sqlite3.Error,OverflowError,UnicodeError,TypeError,RecursionError,OSError) as exc:
        raise ValueError("Niepoprawne dane w eksporcie 20.0.3") from exc


def handle(db, action, body,monitor=None,ticket=None):
    if action in ("/combine-preview","/combine-apply"):
        import combine
        return combine.review(db,json.loads(body),action=="/combine-apply",monitor)
    if action in ("/repair-preview","/repair-apply"):
        return repair.review(db,json.loads(body),action=="/repair-apply")
    if action=="/legacy-preview":
        return preview_legacy(db,body,monitor)
    if action=="/backup":
        return {"document":export(db)}
    if action=="/replace":
        request=json.loads(body)
        if not isinstance(request,dict):
            raise ValueError("Brak danych odtwarzania")
        document=request.get("document")
        if monitor is None and (not isinstance(document,str) or
                request.get("ticket")!=proof("local:"+document)):
            raise ValueError("Ponów podgląd wybranej kopii.")
        return recover(db,document,True,monitor,ticket,request)
    if action in ("/preview","/recover"):
        result=recover(db,body,action=="/recover",monitor,ticket)
        if monitor is None and action=="/preview" and not result.get("blocked"):
            result["ticket"]=proof("local:"+body)
        return result
    raise ValueError("Nieznana operacja")


def sqlite_snapshot(source,destination):
    """Produce a standalone, verified file, including committed WAL pages."""
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from time import monotonic
    import os
    source=Path(source).resolve(strict=True)
    target=Path(destination).absolute()
    if target.suffix.lower() not in (".sqlite",".sqlite3",".db"):
        raise ValueError("Użyj rozszerzenia .sqlite, .sqlite3 lub .db")
    if any(os.path.lexists(str(target)+suffix) for suffix in ("","-wal","-shm","-journal")):
        raise FileExistsError("Wybierz nową nazwę kopii")
    with TemporaryDirectory(dir=target.parent,prefix=".spoolpilot-") as directory:
        staged=Path(directory)/"snapshot.sqlite"
        with closing(sqlite3.connect(source.as_uri()+"?mode=ro",uri=True)) as live:
            deadline=monotonic()+120
            def check_progress(status,remaining,total):
                if remaining and monotonic()>deadline:
                    raise ValueError("Baza jest zajęta. Ponów po zakończeniu zapisu.")
            with closing(sqlite3.connect(staged)) as copy:
                live.backup(copy,pages=512,progress=check_progress,sleep=.1)
                copy.execute("PRAGMA journal_mode=DELETE")
        with closing(sqlite3.connect(staged.as_uri()+"?mode=ro&immutable=1",uri=True)) as check:
            tables={r[0] for r in check.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not {"reels","jobs","usage","measurements"}.issubset(tables):
                raise ValueError("Nie rozpoznano bazy SpoolPilot V2")
            if check.execute("PRAGMA integrity_check").fetchall()!=[("ok",)] or check.execute("PRAGMA foreign_key_check").fetchone():
                raise ValueError("Niespójna kopia SQLite")
        def digest(path):
            h=sha256()
            with path.open("rb") as stream:
                for chunk in iter(lambda:stream.read(1024*1024),b""):
                    h.update(chunk)
            return h.hexdigest()
        expected=digest(staged)
        # Publish only a complete file. os.rename on Windows and link on
        # POSIX both fail if another writer claimed the destination.
        if os.name=="nt":
            os.rename(staged,target)
        else:
            staged.chmod(0o600)
            os.link(staged,target)
        if digest(target)!=expected:
            raise ValueError("Błąd weryfikacji zapisanej kopii")
        return expected
