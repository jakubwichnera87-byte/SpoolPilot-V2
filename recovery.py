"""Portable V2 inventory backup. No SQL or connection data in the interchange."""
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import json
import math
import sqlite3
import maintenance
import feeders
import capture
import cloud
import repair

from inventory import connect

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
)
FORMATS = tuple(f"SpoolPilot-V2/{n+1}" for n in range(len(GENERATIONS)))
FORMAT = FORMATS[-1]
TABLES = tuple(name for group in GENERATIONS for name in group)
SEQUENCES = ("reels","jobs","shopping","drying")


def encode(value):
    return json.dumps(value,ensure_ascii=True,allow_nan=False,separators=(",",":"))


def export(db):
    with db:
        db.execute("BEGIN")
        tables = {name:[list(row) for row in db.execute(f"SELECT * FROM {name} ORDER BY rowid")]
                  for name in TABLES}
        seq = {key:value for key,value in db.execute("SELECT name,seq FROM sqlite_sequence")
               if key in SEQUENCES}
        content = encode(dict(created=datetime.now(timezone.utc).isoformat(),
                              tables=tables,sequence=seq))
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
    if db.execute("PRAGMA foreign_key_check").fetchone() or db.execute("PRAGMA integrity_check").fetchone()[0]!="ok":
        raise ValueError("Błąd spójności danych")


def recover(db, document, apply=False):
    data = decode(document)
    try:
        with closing(connect(":memory:")) as test:
            with test:
                populate(test,data)
                backup=repair.fingerprint(test)
        with db:
            db.execute("BEGIN IMMEDIATE" if apply else "BEGIN")
            ready = empty(db)
            if apply:
                if not ready:
                    raise ValueError("Odtwarzanie wymaga nowej, pustej bazy V2")
                populate(db,data)
        tables = data["tables"]
        return dict(backup=backup,created=data["created"],empty=ready,restored=apply,
                    counts={k:len(tables[k]) for k in ("reels","archive","jobs","drying","shopping",*maintenance.TABLES,*capture.TABLES)})
    except (sqlite3.Error,OverflowError,UnicodeError) as exc:
        raise ValueError("Nie można odtworzyć danych V2") from exc


def preview_legacy(db, body):
    # Stage only supported fields. The original export can contain credentials.
    from decimal import Decimal
    from migrate import build
    try:
        if len(body.encode("utf-8"))>LIMIT:
            raise ValueError("Limit eksportu to 16 MiB.")
        data=json.loads(body.lstrip("\ufeff"),parse_float=Decimal)
        with closing(connect(":memory:")) as staged:
            report=build(staged,data)
            if not (report["active"] or report["archived"] or report["prints"] or report["service_tasks"] or report["service_logs"]):
                raise ValueError("Brak szpul, wydruków i danych serwisowych.")
            document=export(staged)
        ready=recover(db,document)["empty"]
        return dict(report=report,document=document if ready else None)
    except (sqlite3.Error,OverflowError,UnicodeError,TypeError,RecursionError,OSError) as exc:
        raise ValueError("Niepoprawne dane w eksporcie 20.0.3") from exc


def handle(db, action, body):
    if action in ("/repair-preview","/repair-apply"):
        return repair.review(db,json.loads(body),action=="/repair-apply")
    if action=="/legacy-preview":
        return preview_legacy(db,body)
    if action=="/backup":
        return {"document":export(db)}
    if action in ("/preview","/recover"):
        return recover(db,body,action=="/recover")
    raise ValueError("Nieznana operacja")
