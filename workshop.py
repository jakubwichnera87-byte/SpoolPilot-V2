"""Supply orders and user-recorded dryer sessions. No hardware commands."""
import hashlib
import json
import time
import re

TABLES=("order_details","refill_reels","reserves")
SCHEMA = """
CREATE TABLE IF NOT EXISTS shopping(
    id INTEGER PRIMARY KEY AUTOINCREMENT, source INTEGER, name TEXT, material TEXT,
    color TEXT, price INTEGER, tare REAL, grams REAL, quantity INTEGER CHECK(quantity>=0),
    refill INTEGER, version INTEGER DEFAULT 1, closed INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS order_details(
    order_id INTEGER PRIMARY KEY REFERENCES shopping(id), refills INTEGER NOT NULL CHECK(refills BETWEEN 0 AND 1000),
    note TEXT NOT NULL CHECK(length(note)<=500));
CREATE TABLE IF NOT EXISTS refill_reels(
    reel_id INTEGER PRIMARY KEY REFERENCES reels(id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS reserves(
    scope TEXT NOT NULL CHECK(scope IN ('reel','default','material')), material TEXT NOT NULL,
    amount INTEGER NOT NULL CHECK(amount BETWEEN 0 AND 1000000000), revision INTEGER NOT NULL,
    PRIMARY KEY(scope,material), CHECK((scope='material')=(material<>'')));
CREATE TABLE IF NOT EXISTS receipts(
    reel_id INTEGER PRIMARY KEY, order_id INTEGER REFERENCES shopping(id), refill INTEGER,
    created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS dry_intervals(
    category TEXT PRIMARY KEY NOT NULL CHECK(category IN ('pa_tpu','petg_abs','pla')),
    days INTEGER NOT NULL CHECK(days BETWEEN 0 AND 3650 AND typeof(days)='integer'),
    revision INTEGER NOT NULL CHECK(revision>0));
CREATE TABLE IF NOT EXISTS drying(
    id INTEGER PRIMARY KEY AUTOINCREMENT, reel_id INTEGER, label TEXT, started INTEGER,
    minutes INTEGER, temperature REAL, status TEXT, ended INTEGER);
CREATE UNIQUE INDEX IF NOT EXISTS one_timer ON drying(reel_id) WHERE status='running';
CREATE TABLE IF NOT EXISTS workshop_events(
    request_id TEXT PRIMARY KEY, digest TEXT NOT NULL);
"""
ACTIONS = {"dry_interval","reserve","order","receive","cancel_order","dry","finish_dry","cancel_dry"}


INTERVALS={"pa_tpu":3,"petg_abs":7,"pla":30}


def dry_profile(material):
    # Reference values only. Avoid interpreting PAPER as PA or PET-G as PET.
    key=re.sub(r"[ _-]","",(material or "").upper())
    if key.startswith(("PPACF","PPSCF")):
        return "pa_tpu",100,12
    if key.startswith("PETCF"):
        return "pa_tpu",80,10
    if re.match(r"^(NYLON|PA(?:[0-9]|HT|CF|GF|$))",key):
        return "pa_tpu",80,12
    if key.startswith(("TPU","BVOH")):
        return "pa_tpu",70,8
    if key.startswith("TPE"):
        return "pa_tpu",65,8
    if key.startswith("PVA"):
        return "pa_tpu",75,10
    if key.startswith(("PETG","PCTG")):
        return "petg_abs",65,8
    if key.startswith(("ABS","ASA")):
        return "petg_abs",75,8
    if key in ("PC","PCCF","POLYCARBONATE"):
        return "petg_abs",80,10
    if key.startswith("PLA"):
        return "pla",50,6
    return "pla",55,6


def save_interval(db,data):
    from inventory import field,number
    category=field(data,"category")
    if category not in INTERVALS:
        raise ValueError("Nieznana grupa materiałów")
    current=db.execute("SELECT revision FROM dry_intervals WHERE category=?",(category,)).fetchone()
    version=number(data,"version")
    if version!=(current[0] if current else 0):
        raise ValueError("Zmieniono odstęp. Odśwież widok.")
    days=number(data,"days",1,0,3650)
    db.execute("INSERT OR REPLACE INTO dry_intervals VALUES(?,?,?)",(category,days,version+1))


def cycle_minutes(target,elapsed):
    logged=max(0,min(target,int(elapsed//60)))
    return logged,target-logged


def drying_state(db,state):
    intervals={key:dict(days=days,version=0) for key,days in INTERVALS.items()}
    for category,days,version in db.execute("SELECT category,days,revision FROM dry_intervals"):
        intervals[category]=dict(days=days,version=version)
    state["intervals"]=intervals
    last={}
    for cycle in state["drying"]:
        if cycle["status"]=="running" or None in (cycle["started"],cycle["ended"],cycle["minutes"]):
            continue
        elapsed=cycle["ended"]-cycle["started"] if cycle["status"]=="finished" else 0
        cycle["logged"],cycle["remaining"]=cycle_minutes(cycle["minutes"],elapsed)
        if cycle["logged"]>0 and cycle["remaining"]==0:
            rid=cycle["reel_id"]
            # A late acknowledgement cannot extend the planned drying time.
            completed=cycle["started"]+cycle["minutes"]*60
            last[rid]=max(last.get(rid,completed),completed)
    for reel in state["reels"]:
        category,temp,hours=dry_profile(reel["material"])
        completed=last.get(reel["id"])
        days=intervals[category]["days"]
        reel["drying"]=dict(temp=temp,hours=hours,days=days,last=completed,
                            generic=(category,temp,hours)==("pla",55,6),
                            due=completed+days*86400 if completed is not None and days else None)


def supply_state(db,state):
    drying_state(db,state)
    details={r["order_id"]:r for r in db.execute("SELECT * FROM order_details")}
    for order in state["shopping"]:
        extra=details.get(order["id"])
        order["refills"]=extra["refills"] if extra else (order["quantity"] if order["refill"] else 0)
        order["note"]=extra["note"] if extra else ""
    refills={row[0] for row in db.execute("""SELECT reel_id FROM receipts WHERE refill=1
                                             UNION SELECT reel_id FROM refill_reels""")}
    for reel in state["reels"]:
        reel["refill"]=reel["id"] in refills
    state["reserves"]=[dict(scope=r["scope"],material=r["material"],grams=r["amount"]/100,
                            version=r["revision"]) for r in db.execute("SELECT * FROM reserves ORDER BY scope,material")]


def save_reserve(db,data):
    from inventory import field,number
    scope=field(data,"scope")
    if scope not in ("material","default","reel"):
        raise ValueError("Nieznany rodzaj progu")
    material=field(data,"material").upper() if scope=="material" else ""
    current=db.execute("SELECT revision FROM reserves WHERE scope=? AND material=?",(scope,material)).fetchone()
    version=number(data,"version")
    if version!=(current[0] if current else 0):
        raise ValueError("Próg zmienił się. Odśwież widok.")
    amount=number(data,"grams",100,0,1000000000)
    db.execute("INSERT OR REPLACE INTO reserves VALUES(?,?,?,?)",(scope,material,amount,version+1))


def order_details(db,oid,quantity,refills,note):
    if not 0<=refills<=quantity:
        raise ValueError("Sprawdź liczbę wkładów.")
    if refills or note:
        db.execute("INSERT INTO order_details VALUES(?,?,?)",(oid,refills,note))


def change_workshop(db, action, data):
    from inventory import field, get_reel, mass, number
    token = field(data,"request_id")
    digest = hashlib.sha256(json.dumps([action,data],sort_keys=True).encode()).hexdigest()
    prior = db.execute("SELECT digest FROM workshop_events WHERE request_id=?",(token,)).fetchone()
    if prior:
        if prior[0]!=digest:
            raise ValueError("Identyfikator użyty dla innej operacji")
        return
    now = int(time.time())
    if action=="dry_interval":
        save_interval(db,data)
    elif action=="reserve":
        save_reserve(db,data)
    elif action in ("order","dry"):
        reel = get_reel(db,data)
        if action=="order":
            quantity=number(data,"quantity",1,1,1000)
            refills=number(data,"refills",1,0,quantity) if "refills" in data else (quantity if data.get("refill")=="on" else 0)
            order=db.execute("""INSERT INTO shopping(source,name,material,color,price,tare,grams,quantity,refill)
                       VALUES(?,?,?,?,?,?,?,?,?)""",
                       (reel["id"],reel["name"],reel["material"],reel["color"],reel["price"],
                        reel["tare"],mass(data,minimum=1),quantity,refills==quantity))
            order_details(db,order.lastrowid,quantity,refills,field(data,"note",False,500))
        else:
            if db.execute("SELECT 1 FROM archive WHERE reel_id=?",(reel["id"],)).fetchone():
                raise ValueError("Szpula jest w archiwum")
            if db.execute("SELECT 1 FROM drying WHERE reel_id=? AND status='running'",
                          (reel["id"],)).fetchone():
                raise ValueError("Minutnik tej szpuli już działa")
            db.execute("""INSERT INTO drying(reel_id,label,started,minutes,temperature,status)
                       VALUES(?,?,?,?,?,'running')""",
                       (reel["id"],reel["name"]+" · "+reel["material"],now,
                        number(data,"minutes",1,1,10080),number(data,"temperature",10,1,3000)/10))
    elif action in ("finish_dry","cancel_dry"):
        status = "finished" if action=="finish_dry" else "cancelled"
        changed = db.execute("UPDATE drying SET status=?,ended=? WHERE id=? AND status='running'",
                             (status,now,number(data,"id")))
        if not changed.rowcount:
            raise ValueError("Ten minutnik już zakończono")
    elif action in ("receive","cancel_order"):
        row = db.execute("SELECT * FROM shopping WHERE id=? AND version=? AND closed=0",
                         (number(data,"id"),number(data,"version"))).fetchone()
        if not row:
            raise ValueError("Lista zakupów zmieniła się. Odśwież widok.")
        if action=="cancel_order":
            db.execute("UPDATE shopping SET closed=1,version=version+1 WHERE id=?",(row["id"],))
        else:
            amount = number(data,"quantity",1,1,min(row["quantity"],100))
            extra=db.execute("SELECT refills FROM order_details WHERE order_id=?",(row["id"],)).fetchone()
            pending=extra[0] if extra else (row["quantity"] if row["refill"] else 0)
            minimum=max(0,amount-(row["quantity"]-pending))
            maximum=min(amount,pending)
            if "refills" not in data and minimum!=maximum:
                raise ValueError("Podaj liczbę odebranych wkładów.")
            count=number(data,"refills",1,minimum,maximum) if "refills" in data else minimum
            tare=mass(data,"tare") if count<amount or "refill_tare" not in data else None
            core=mass(data,"refill_tare") if count and "refill_tare" in data else tare
            grams = mass(data,minimum=1)
            price = number(data,"price",100)
            shelf = field(data,"shelf",False)
            for index in range(amount):
                is_refill=index<count
                added = db.execute("""INSERT INTO reels(name,material,color,shelf,grams,price,tare)
                                   VALUES(?,?,?,?,?,?,?)""",
                                   (row["name"],row["material"],row["color"],shelf,grams,price,core if is_refill else tare))
                db.execute("INSERT INTO receipts(reel_id,order_id,refill) VALUES(?,?,?)",
                           (added.lastrowid,row["id"],is_refill))
                db.execute("INSERT INTO variants SELECT ?,subtype FROM variants WHERE reel_id=?",
                           (added.lastrowid,row["source"]))
                db.execute("""INSERT INTO profiles(reel_id,diameter,density)
                           SELECT ?,diameter,density FROM profiles WHERE reel_id=?""",
                           (added.lastrowid,row["source"]))
                db.execute("""INSERT INTO material_details
                           SELECT ?,?,p.flow,p.pa,'',''
                           FROM (SELECT 1) LEFT JOIN material_details p ON p.reel_id=?""",
                           (added.lastrowid,round(grams*100),row["source"]))
            left=row["quantity"]-amount
            remaining=pending-count
            db.execute("""UPDATE shopping SET quantity=?,refill=?,closed=?,version=version+1
                       WHERE id=?""",(left,remaining==left and left>0,left==0,row["id"]))
            db.execute("UPDATE order_details SET refills=? WHERE order_id=?",(remaining,row["id"]))
    else:
        raise ValueError("Nieznane działanie")
    db.execute("INSERT INTO workshop_events VALUES(?,?)",(token,digest))
