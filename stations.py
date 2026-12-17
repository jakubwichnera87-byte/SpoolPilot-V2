"""One selected printer, with independent mounts for every printer in inventory."""
import ipaddress
import re
import sqlite3

TABLES=("stations","parked_feeds","run_stations")
SCHEMA="""
CREATE TABLE IF NOT EXISTS stations(
    id INTEGER PRIMARY KEY,
    label TEXT NOT NULL UNIQUE COLLATE NOCASE CHECK(length(label) BETWEEN 1 AND 48),
    model TEXT NOT NULL CHECK(length(model) BETWEEN 1 AND 48),
    feeder TEXT NOT NULL CHECK(feeder IN ('AMS','AMS Lite','EXT')),
    units INTEGER NOT NULL CHECK(typeof(units)='integer' AND
        ((feeder='EXT' AND units=0) OR (feeder='AMS Lite' AND units=1) OR
        (feeder='AMS' AND units BETWEEN 1 AND 4))),
    selected INTEGER NOT NULL CHECK(selected IN (0,1)));
CREATE UNIQUE INDEX IF NOT EXISTS one_selection ON stations(selected) WHERE selected=1;
CREATE TABLE IF NOT EXISTS parked_feeds(
    reel_id INTEGER PRIMARY KEY REFERENCES reels(id),
    station INTEGER NOT NULL REFERENCES stations(id),
    slot TEXT NOT NULL, locked INTEGER NOT NULL CHECK(locked IN (0,1)),
    UNIQUE(station,slot));
CREATE TABLE IF NOT EXISTS run_stations(
    run_id INTEGER PRIMARY KEY REFERENCES runs(id) ON DELETE CASCADE,
    label TEXT NOT NULL CHECK(length(label) BETWEEN 1 AND 48));
-- Local only. Never include these addresses or serials in a portable backup.
CREATE TABLE IF NOT EXISTS station_devices(
    station INTEGER PRIMARY KEY REFERENCES stations(id) ON DELETE CASCADE,
    host TEXT NOT NULL, serial TEXT NOT NULL UNIQUE);
"""


def address(host):
    try:
        addr=ipaddress.IPv4Address(str(host))
        if any(addr in ipaddress.IPv4Network(net) for net in
               ("192.168.0.0/16","10.0.0.0/8","172.16.0.0/12","127.0.0.0/8")):
            return str(addr)
    except ValueError:
        pass
    raise ValueError("Podaj prywatny adres IPv4 drukarki.")


def current(db):
    return db.execute("""SELECT s.*,d.host,d.serial FROM stations s
                         LEFT JOIN station_devices d ON s.id=d.station WHERE s.selected=1""").fetchone()


def check_device(db,serial,host=None):
    row=current(db)
    if row and (row["serial"]!=serial or host is not None and row["host"]!=host):
        raise ValueError("Sprawdź aktywny profil drukarki, adres i numer seryjny w ustawieniach.")
    return row


def allowed(printer,slot):
    if not slot or not printer or slot=="EXT":
        return True
    return bool(re.fullmatch(r"[A-D][1-4]",slot) and ord(slot[0])-65<printer["units"])


def check_slot(db,slot,rid=None):
    if rid and db.execute("SELECT 1 FROM parked_feeds WHERE reel_id=?",(rid,)).fetchone():
        raise ValueError("Szpula jest w innej drukarce. Aktywuj jej profil i zwolnij podajnik.")
    if not allowed(current(db),slot):
        raise ValueError("Podajnik poza zakresem aktywnej drukarki.")


def validate(db):
    printers={p["id"]:p for p in db.execute("SELECT * FROM stations")}
    if not printers:
        return
    selected=current(db)
    labels=set()
    for p in printers.values():
        for key in ("label","model"):
            value=p[key]
            if not value.isprintable() or not value.strip() or value!=value.strip():
                raise ValueError("Sprawdź nazwę i model drukarki.")
        labels.add(p["label"].casefold())
    if not selected or len(labels)!=len(printers):
        raise ValueError("Wymagana jedna aktywna drukarka i różne nazwy profili.")
    for row in db.execute("SELECT slot FROM reels WHERE slot IS NOT NULL"):
        if not allowed(selected,row[0]):
            raise ValueError("Zwolnij podajniki poza zakresem tego profilu.")
    for row in db.execute("""SELECT p.*,r.slot mounted,l.reel_id pinned,a.reel_id archived
                             FROM parked_feeds p JOIN reels r ON r.id=p.reel_id
                             LEFT JOIN feed_locks l ON l.reel_id=p.reel_id
                             LEFT JOIN archive a ON a.reel_id=p.reel_id"""):
        machine=printers.get(row["station"])
        if (not machine or machine["selected"] or row["mounted"] is not None
                or row["pinned"] or row["archived"] or not row["slot"] or not allowed(machine,row["slot"])):
            raise ValueError("Niezgodne przypisania podajników drukarek.")


def describe(db,state):
    state["stations"]=[dict(row) for row in db.execute("""SELECT s.*,d.host,d.serial,
        CASE WHEN s.selected THEN (SELECT count(*) FROM reels WHERE slot IS NOT NULL)
             ELSE (SELECT count(*) FROM parked_feeds p WHERE p.station=s.id) END mounted
        FROM stations s LEFT JOIN station_devices d ON s.id=d.station ORDER BY s.id""")]
    parked={r["reel_id"]:dict(r) for r in db.execute("""SELECT reel_id,label,slot,locked
                FROM parked_feeds p JOIN stations s ON s.id=p.station""")}
    for reel in state["reels"]:
        if reel["id"] in parked:
            reel["parked"]=parked[reel["id"]]


def activate(db,previous,target):
    # Work in the same transaction as the selection and stale-client guard.
    db.execute("""INSERT INTO parked_feeds SELECT r.id,?,r.slot,l.reel_id IS NOT NULL
                  FROM reels r LEFT JOIN feed_locks l ON l.reel_id=r.id
                  WHERE r.slot IS NOT NULL""",(previous,))
    db.execute("DELETE FROM feed_locks")
    db.execute("UPDATE reels SET slot=NULL,version=version+1 WHERE slot IS NOT NULL")
    db.execute("UPDATE stations SET selected=0 WHERE selected=1")
    db.execute("UPDATE stations SET selected=1 WHERE id=?",(target,))
    for row in db.execute("SELECT * FROM parked_feeds WHERE station=?",(target,)):
        db.execute("UPDATE reels SET slot=?,version=version+1 WHERE id=?",(row["slot"],row["reel_id"]))
        if row["locked"]:
            db.execute("INSERT INTO feed_locks VALUES(?)",(row["reel_id"],))
    db.execute("DELETE FROM parked_feeds WHERE station=?",(target,))


def configure(db,data,monitor):
    import capture
    from inventory import field,number
    from recovery import rotate_epoch
    if not isinstance(data,dict):
        raise ValueError("Sprawdź profil drukarki.")
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")
            if monitor.read()["status"]!="disabled":
                raise ValueError("Rozłącz drukarkę przed zmianą profilu.")
            pending=capture.unconfirmed(db)
            action=data.get("action")
            rid=number(data,"id",minimum=1,maximum=2**53-1) if "id" in data else None
            previous=current(db)
            if pending:
                # A DHCP lease can change while a job is still open. Keep the
                # same device, profile and feed graph until its final status.
                same=(previous and action=="save" and rid==previous["id"] and
                      previous["units"]==number(data,"units",maximum=4) and
                      all(previous[k]==data.get(k) for k in ("label","model","serial","feeder")))
                if not same:
                    raise ValueError(pending)
            if rid is not None and not db.execute("SELECT 1 FROM stations WHERE id=?",(rid,)).fetchone():
                raise ValueError("Profil nie istnieje. Odśwież dane.")
            if action=="save":
                fields=tuple(field(data,key,limit=48) for key in ("label","model","feeder"))+(
                    number(data,"units",maximum=4),)
                host=address(data.get("host"))
                serial=field(data,"serial",limit=40)
                if not re.fullmatch(r"[a-zA-Z0-9]{5,40}",serial):
                    raise ValueError("Sprawdź numer seryjny drukarki.")
                if rid is None:
                    if not previous and db.execute("SELECT 1 FROM reels WHERE slot IS NOT NULL").fetchone():
                        if data.get("adopt") is not True:
                            raise ValueError("Potwierdź przypisanie obecnych podajników do pierwszej drukarki.")
                    rid=db.execute("INSERT INTO stations(label,model,feeder,units,selected) VALUES(?,?,?,?,?)",
                                   (*fields,int(not previous))).lastrowid
                else:
                    old=db.execute("SELECT serial FROM station_devices WHERE station=?",(rid,)).fetchone()
                    if old and old[0]!=serial:
                        raise ValueError("Inny numer seryjny wymaga nowego profilu drukarki.")
                    db.execute("UPDATE stations SET label=?,model=?,feeder=?,units=? WHERE id=?",(*fields,rid))
                db.execute("DELETE FROM station_devices WHERE station=?",(rid,))
                db.execute("INSERT INTO station_devices VALUES(?,?,?)",(rid,host,serial))
            elif action=="select" and rid:
                if previous["id"]!=rid:
                    activate(db,previous["id"],rid)
            elif action=="remove" and rid:
                if previous["id"]==rid and db.execute("SELECT count(*) FROM stations").fetchone()[0]>1:
                    raise ValueError("Najpierw aktywuj inną drukarkę.")
                if db.execute("SELECT 1 FROM parked_feeds WHERE station=?",(rid,)).fetchone():
                    raise ValueError("Najpierw zwolnij podajniki tej drukarki.")
                db.execute("DELETE FROM stations WHERE id=?",(rid,))
            else:
                raise ValueError("Wybierz działanie dla profilu drukarki.")
            validate(db)
            rotate_epoch(db)
        return dict(ok=True)
    except sqlite3.IntegrityError as exc:
        raise ValueError("Sprawdź unikalność nazwy i numeru seryjnego oraz liczbę modułów AMS.") from exc
