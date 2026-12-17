"""Supply orders and user-recorded dryer sessions. No hardware commands."""
import hashlib
import json
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS shopping(
    id INTEGER PRIMARY KEY AUTOINCREMENT, source INTEGER, name TEXT, material TEXT,
    color TEXT, price INTEGER, tare REAL, grams REAL, quantity INTEGER CHECK(quantity>=0),
    refill INTEGER, version INTEGER DEFAULT 1, closed INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS receipts(
    reel_id INTEGER PRIMARY KEY, order_id INTEGER REFERENCES shopping(id), refill INTEGER,
    created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS drying(
    id INTEGER PRIMARY KEY AUTOINCREMENT, reel_id INTEGER, label TEXT, started INTEGER,
    minutes INTEGER, temperature REAL, status TEXT, ended INTEGER);
CREATE UNIQUE INDEX IF NOT EXISTS one_timer ON drying(reel_id) WHERE status='running';
CREATE TABLE IF NOT EXISTS workshop_events(
    request_id TEXT PRIMARY KEY, digest TEXT NOT NULL);
"""
ACTIONS = {"order","receive","cancel_order","dry","finish_dry","cancel_dry"}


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
    if action in ("order","dry"):
        reel = get_reel(db,data)
        if action=="order":
            db.execute("""INSERT INTO shopping(source,name,material,color,price,tare,grams,quantity,refill)
                       VALUES(?,?,?,?,?,?,?,?,?)""",
                       (reel["id"],reel["name"],reel["material"],reel["color"],reel["price"],
                        reel["tare"],mass(data,minimum=1),number(data,"quantity",1,1,1000),
                        data.get("refill")=="on"))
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
            tare = mass(data,"tare")
            grams = mass(data,minimum=1)
            price = number(data,"price",100)
            shelf = field(data,"shelf",False)
            for _ in range(amount):
                added = db.execute("""INSERT INTO reels(name,material,color,shelf,grams,price,tare)
                                   VALUES(?,?,?,?,?,?,?)""",
                                   (row["name"],row["material"],row["color"],shelf,grams,price,tare))
                db.execute("INSERT INTO receipts(reel_id,order_id,refill) VALUES(?,?,?)",
                           (added.lastrowid,row["id"],row["refill"]))
                db.execute("INSERT INTO variants SELECT ?,subtype FROM variants WHERE reel_id=?",
                           (added.lastrowid,row["source"]))
                db.execute("""INSERT INTO profiles(reel_id,diameter,density)
                           SELECT ?,diameter,density FROM profiles WHERE reel_id=?""",
                           (added.lastrowid,row["source"]))
                db.execute("""INSERT INTO material_details
                           SELECT ?,?,p.flow,p.pa,'',''
                           FROM (SELECT 1) LEFT JOIN material_details p ON p.reel_id=?""",
                           (added.lastrowid,round(grams*100),row["source"]))
            db.execute("""UPDATE shopping SET quantity=quantity-?,closed=(quantity=?),version=version+1
                       WHERE id=?""",(amount,amount,row["id"]))
    else:
        raise ValueError("Nieznane działanie")
    db.execute("INSERT INTO workshop_events VALUES(?,?)",(token,digest))
