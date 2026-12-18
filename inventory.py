import maintenance
import capture
import cloud
import feeders
import stations
import studio
import sqlite3
import workshop
from decimal import Decimal, DecimalException
import re


SCHEMA = studio.SCHEMA + stations.SCHEMA + cloud.SCHEMA + capture.SCHEMA + feeders.SCHEMA + maintenance.SCHEMA + workshop.SCHEMA + """
    CREATE TABLE IF NOT EXISTS cost_defaults(
        id INTEGER PRIMARY KEY CHECK(id=1),
        revision INTEGER NOT NULL CHECK(typeof(revision)='integer' AND revision>0),
        price INTEGER CHECK(price IS NULL OR (typeof(price)='integer' AND price BETWEEN 0 AND 10000000)),
        rate INTEGER CHECK(rate IS NULL OR (typeof(rate)='integer' AND rate BETWEEN 0 AND 10000000)),
        watts INTEGER CHECK(watts IS NULL OR (typeof(watts)='integer' AND watts BETWEEN 1 AND 100000)));
    CREATE TABLE IF NOT EXISTS reels(
      id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, material TEXT, color TEXT,
      shelf TEXT, slot TEXT UNIQUE, grams INTEGER CHECK(grams>=0), price INTEGER,
      tare INTEGER, version INTEGER DEFAULT 1);
    CREATE TABLE IF NOT EXISTS archive(
      reel_id INTEGER PRIMARY KEY REFERENCES reels(id) ON DELETE CASCADE);
    CREATE TABLE IF NOT EXISTS profiles(
      reel_id INTEGER PRIMARY KEY REFERENCES reels(id) ON DELETE CASCADE,
      diameter INTEGER, density INTEGER);
    CREATE TABLE IF NOT EXISTS material_details(
      reel_id INTEGER PRIMARY KEY REFERENCES reels(id) ON DELETE CASCADE,
      nominal INTEGER CHECK(nominal BETWEEN 0 AND 1000000000),
      flow INTEGER CHECK(flow BETWEEN 1 AND 10000000),
      pa INTEGER CHECK(pa BETWEEN 0 AND 10000000),
      barcode TEXT NOT NULL CHECK(length(barcode)<=80),
      memo TEXT NOT NULL CHECK(length(memo)<=1000));
    CREATE TABLE IF NOT EXISTS jobs(
      id INTEGER PRIMARY KEY AUTOINCREMENT, created TEXT DEFAULT CURRENT_TIMESTAMP,
      title TEXT, reel TEXT, grams INTEGER, material_cost INTEGER,
      power_cost INTEGER, failed INTEGER, request_id TEXT UNIQUE);
    CREATE TABLE IF NOT EXISTS imported_plans(
      job_id INTEGER PRIMARY KEY REFERENCES jobs(id),
      planned INTEGER CHECK(planned IS NULL OR (typeof(planned)='integer' AND planned BETWEEN 1 AND 1000000000)),
      file_available INTEGER CHECK(file_available IN (0,1)));
    CREATE TABLE IF NOT EXISTS energy(
      job_id INTEGER PRIMARY KEY REFERENCES jobs(id), mwh INTEGER CHECK(mwh>=0),
      seconds INTEGER CHECK(seconds>=0), tariff TEXT, offpeak INTEGER,
      rate INTEGER, reduced INTEGER, watts INTEGER,
      CHECK(offpeak BETWEEN 0 AND seconds));
    CREATE TABLE IF NOT EXISTS annotations(
      job_id INTEGER PRIMARY KEY REFERENCES jobs(id), note TEXT NOT NULL,
      printer TEXT NOT NULL, favorite INTEGER NOT NULL, revision INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS usage(
      job_id INTEGER REFERENCES jobs(id), reel_id INTEGER, label TEXT NOT NULL,
      grams INTEGER NOT NULL CHECK(grams>=0), price INTEGER NOT NULL,
      revision INTEGER DEFAULT 1, PRIMARY KEY(job_id,reel_id));
    CREATE TABLE IF NOT EXISTS usage_basis(
      job_id INTEGER NOT NULL, reel_id INTEGER NOT NULL,
      base INTEGER NOT NULL CHECK(typeof(base)='integer' AND base BETWEEN 0 AND 1000000000),
      fixed INTEGER NOT NULL CHECK(typeof(fixed)='integer' AND fixed BETWEEN 0 AND 1000000000),
      booked INTEGER NOT NULL CHECK(typeof(booked)='integer' AND booked BETWEEN 1 AND 1000000000
                               AND booked>=base+fixed AND booked<=base*1.25+fixed+2),
      PRIMARY KEY(job_id,reel_id),
      FOREIGN KEY(job_id,reel_id) REFERENCES usage(job_id,reel_id));
    CREATE TABLE IF NOT EXISTS imported_usage(
      job_id INTEGER NOT NULL, reel_id INTEGER NOT NULL,
      editable INTEGER NOT NULL CHECK(editable IN (0,1)),
      history_only INTEGER NOT NULL CHECK(history_only IN (0,1)),
      PRIMARY KEY(job_id,reel_id),
      FOREIGN KEY(job_id,reel_id) REFERENCES usage(job_id,reel_id));
    CREATE TABLE IF NOT EXISTS measurements(
      id INTEGER PRIMARY KEY, reel_id INTEGER NOT NULL, grams INTEGER NOT NULL,
      through_job INTEGER NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS depletion(
      measurement INTEGER PRIMARY KEY REFERENCES measurements(id),
      baseline INTEGER NOT NULL UNIQUE REFERENCES measurements(id),
      material TEXT NOT NULL, variant TEXT NOT NULL,
      raw INTEGER NOT NULL CHECK(typeof(raw)='integer' AND raw>=20000),
      actual INTEGER NOT NULL CHECK(typeof(actual)='integer' AND actual BETWEEN raw AND raw*1.10));
    CREATE INDEX IF NOT EXISTS reel_usage ON usage(reel_id,job_id);
    CREATE INDEX IF NOT EXISTS measurement_order ON measurements(reel_id,id);
    CREATE INDEX IF NOT EXISTS measured_reels ON measurements(reel_id,through_job);
    """


def connect(path):
    db = sqlite3.connect(path)
    try:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        # Commit schema creation as one unit. Normal opens can remain readers.
        try:
            db.executescript("BEGIN;"+SCHEMA+"COMMIT;")
        except sqlite3.OperationalError as exc:
            if getattr(exc,"sqlite_errorcode",0) & 255 != sqlite3.SQLITE_BUSY:
                raise
            # A second first-open can race an upgrade from read to write.
            db.rollback()
            db.executescript("BEGIN IMMEDIATE;"+SCHEMA+"COMMIT;")
        return db
    except BaseException:
        db.close()
        raise


def field(data, key, required=True, limit=80):
    value = data.get(key, "")
    if not isinstance(value, str) or len(value) > limit or (required and not value.strip()):
        raise ValueError(f"Sprawdź pole {key}")
    return value.strip()


def number(data, key, scale=1, minimum=0, maximum=10000000):
    try:
        n = Decimal(str(data[key])) * scale
        if n.is_finite() and minimum <= n <= maximum and n == int(n):
            return int(n)
    except (DecimalException, KeyError, OverflowError):
        pass
    raise ValueError(f"Sprawdź wartość {key}")


def mass(data, key="grams", minimum=0):
    return number(data,key,100,minimum,1000000000) / 100


# Values are stored as hundredths of a gram and millionths of a unit.
PROFILE_SCALES = {"nominal":100, "flow":1000000, "pa":1000000}


def store_details(db, rid, data):
    if not any(k in data for k in (*PROFILE_SCALES,"barcode","memo")):
        return
    row = db.execute("SELECT * FROM material_details WHERE reel_id=?", (rid,)).fetchone()
    values = []
    for key in PROFILE_SCALES:
        if key not in data:
            value = row[key] if row else None
        else:
            value = profile_value(data,key)
        values.append(value)
    for key,limit in (("barcode",80),("memo",1000)):
        values.append(row[key] if row and key not in data else field(data,key,False,limit))
    db.execute("""INSERT INTO material_details VALUES(?,?,?,?,?,?)
                  ON CONFLICT(reel_id) DO UPDATE SET nominal=excluded.nominal,
                  flow=excluded.flow,pa=excluded.pa,barcode=excluded.barcode,memo=excluded.memo""",
               (rid,*values))


COST_FIELDS={"price":(100,0,10000000),"rate":(10000,0,10000000),"watts":(1,1,100000)}


def cost_defaults(db):
    row=db.execute("SELECT * FROM cost_defaults WHERE id=1").fetchone()
    values={k:row[k]/scale if row and row[k] is not None else None
            for k,(scale,_,_) in COST_FIELDS.items()}
    return dict(values,revision=row["revision"] if row else 0)


def save_cost_defaults(db,data):
    revision=number(data,"revision")
    if cost_defaults(db)["revision"]!=revision:
        raise ValueError("Ustawienia kosztów zostały zmienione. Odśwież stronę.")
    if not COST_FIELDS.keys()<=data.keys():
        raise ValueError("Uzupełnij formularz ustawień kosztów.")
    fields=[None if data[k] in (None,"") else number(data,k,*bounds)
            for k,bounds in COST_FIELDS.items()]
    db.execute("INSERT OR REPLACE INTO cost_defaults VALUES(1,?,?,?,?)",(revision+1,*fields))


def disputed_material(job):
    return (job["request_id"] or "").startswith(("legacy-conflict-","legacy-created-conflict-"))


def snapshot(db):
    if db.in_transaction:
        return _snapshot(db)
    with db:
        db.execute("BEGIN")
        return _snapshot(db)


def _snapshot(db):
    state = {table: [dict(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY id DESC")]
            for table in ("reels", "jobs", "drying", "shopping")}


    state["defaults"]=cost_defaults(db)
    stations.describe(db,state)
    state["palette"]=feeders.palette()
    state["shopping"] = [s for s in state["shopping"] if not s["closed"]]
    workshop.supply_state(db,state)
    archived = {r[0] for r in db.execute("SELECT reel_id FROM archive")}
    profiles = {r["reel_id"]:r for r in db.execute("SELECT * FROM profiles")}
    details = {r["reel_id"]:r for r in db.execute("SELECT * FROM material_details")}
    references = {row["reel_id"]:dict(row) for row in db.execute("""
        SELECT m.reel_id, m.created, m.grams, ROUND(COALESCE(SUM(u.grams),0),2) AS used,
               COALESCE(SUM(COALESCE(b.base,round(u.grams*100))),0)/100.0 AS base,
               COALESCE(SUM(b.fixed),0)/100.0 AS fixed,
               COALESCE(MAX(b.booked!=round(u.grams*100)),0) AS changed
        FROM measurements m
        JOIN (SELECT MAX(id) AS latest FROM measurements GROUP BY reel_id) last
          ON m.id=last.latest
        LEFT JOIN usage u ON u.reel_id=m.reel_id AND u.job_id>m.through_job
          AND NOT EXISTS (SELECT 1 FROM imported_usage i WHERE i.job_id=u.job_id
                          AND i.reel_id=u.reel_id AND i.history_only=1)
        LEFT JOIN usage_basis b ON b.job_id=u.job_id AND b.reel_id=u.reel_id
        GROUP BY m.id""")}
    # Compare only the most recent pair of measurements with recorded debits.
    # History-only entries never contributed to a change in measured stock.
    drift=dict(db.execute("""
        SELECT m.reel_id, ROUND(m.grams-p.grams+SUM(u.grams),2)
        FROM measurements m
        JOIN (SELECT MAX(id) AS latest FROM measurements GROUP BY reel_id) last ON m.id=last.latest
        JOIN measurements p ON p.id=(SELECT MAX(id) FROM measurements
                                    WHERE reel_id=m.reel_id AND id<m.id)
        JOIN usage u ON u.reel_id=m.reel_id AND u.job_id>p.through_job AND u.job_id<=m.through_job
        WHERE NOT EXISTS (SELECT 1 FROM imported_usage i WHERE i.job_id=u.job_id
                          AND i.reel_id=u.reel_id AND i.history_only=1)
        GROUP BY m.id HAVING SUM(u.grams)>0"""))
    uncertain=dict(db.execute("SELECT reel_id,imported FROM weigh_guards"))
    weighed_dates=dict(db.execute("SELECT reel_id,measured FROM legacy_weighings"))
    # Corrections can invalidate a previously accepted sample. Check the
    # historical interval on read so it cannot silently affect future reels.
    calibration={(m,v):dict(samples=n,percent=round(100*(actual/raw-1),3))
                 for m,v,n,actual,raw in db.execute("""
        SELECT d.material,d.variant,count(*),sum(d.actual),sum(d.raw)
        FROM depletion d JOIN measurements a ON a.id=d.baseline
        JOIN measurements b ON b.id=d.measurement
        WHERE a.reel_id=b.reel_id AND b.grams=0 AND a.id<b.id
        AND EXISTS(
          SELECT 1 FROM usage u LEFT JOIN usage_basis x USING(job_id,reel_id)
          WHERE u.reel_id=a.reel_id AND u.job_id>a.through_job AND u.job_id<=b.through_job
          AND NOT EXISTS (SELECT 1 FROM imported_usage i WHERE i.job_id=u.job_id AND i.reel_id=u.reel_id)
          GROUP BY u.reel_id
          HAVING SUM(COALESCE(x.base,round(u.grams*100)))=d.raw
             AND round(a.grams*100)-COALESCE(SUM(x.fixed),0)=d.actual
             AND COALESCE(MAX(x.booked!=round(u.grams*100)),0)=0)
        GROUP BY d.material,d.variant""")}
    variants=dict(db.execute("SELECT reel_id,subtype FROM variants"))
    locked={row[0] for row in db.execute("SELECT reel_id FROM feed_locks")}
    tagged={row[0] for row in db.execute("SELECT reel_id FROM reel_tags")}
    for reel in state["reels"]:
        reel["subtype"]=variants.get(reel["id"],"")
        reel["colorTerms"]=feeders.color_terms(reel["material"],reel["subtype"],reel["color"])
        reel["locked"]=reel["id"] in locked
        reel["tagged"]=reel["id"] in tagged
        reel["guardUntil"]=uncertain.get(reel["id"])
        reel["legacyWeighed"]=weighed_dates.get(reel["id"])
        reel["drift"]=drift.get(reel["id"])
        reel["reference"] = references.get(reel["id"])
        reel["calibration"]=calibration.get((reel["material"].casefold(),reel["subtype"].casefold()))
        reel["archived"] = reel["id"] in archived
        detail = details.get(reel["id"])
        for key,scale in PROFILE_SCALES.items():
            reel[key] = detail[key]/scale if detail and detail[key] is not None else None
        for key in ("barcode","memo"):
            reel[key] = detail[key] if detail else ""
        profile = profiles.get(reel["id"])
        for key in ("diameter","density"):
            reel[key] = profile[key]/1000 if profile and profile[key] else None
    jobs = {j["id"]: j for j in state["jobs"]}
    for job in jobs.values():
        job.update(materialConflict=disputed_material(job),creationOnly=(job["request_id"] or "").startswith("legacy-created-"),usage=[],energy=None,note="",printer="",favorite=0,revision=0)
    for row in db.execute("SELECT p.*,r.job_id FROM run_plans p JOIN runs r ON p.run_id=r.id WHERE r.job_id IS NOT NULL"):
        job=jobs[row["job_id"]]
        plan=capture.describe_plan(row)
        plan["below"]=bool(not job["failed"] and not plan["skipped"] and not plan["conflict"]
                           and row["mass"]-round(job["grams"]*100)>2)
        job["platePlan"]=plan
    for row in db.execute("SELECT * FROM imported_plans"):
        job=jobs[row["job_id"]]
        plan=row["planned"]
        job["legacyPlan"]=dict(grams=plan/100 if plan else None, file=row["file_available"],
            below=bool(not job["failed"] and plan and plan-round(job["grams"]*100)>2))
    for row in db.execute("SELECT * FROM energy"):
        jobs[row["job_id"]]["energy"]=dict(row)
    for row in db.execute("SELECT * FROM annotations"):
        jobs[row["job_id"]].update({k:row[k] for k in ("note","printer","favorite","revision")})
    for row in db.execute("""SELECT u.*, EXISTS(
        SELECT 1 FROM measurements m WHERE m.reel_id=u.reel_id AND m.through_job>=u.job_id
        ) AS weighed, r.id IS NULL AS removed,
        COALESCE(i.editable,1) AS editable, COALESCE(i.history_only,0) AS history_only
        FROM usage u LEFT JOIN reels r ON r.id=u.reel_id LEFT JOIN imported_usage i USING(job_id,reel_id) ORDER BY u.job_id,u.reel_id"""):
        jobs[row["job_id"]]["usage"].append(dict(row))
    state["runs"]=capture.pending(db)
    state["equipment"]=maintenance.overview(db)
    return state


def get_reel(db, data):
    item = db.execute("SELECT * FROM reels WHERE id=? AND version=?",
                      (number(data, "id"), number(data, "version"))).fetchone()
    if not item:
        raise ValueError("Stan szpuli zmienił się. Odśwież stronę.")
    return item


def lines(data):
    entries = data.get("usage", [data])
    if not isinstance(entries, list) or not 1 <= len(entries) <= 100:
        raise ValueError("Wybierz od 1 do 100 szpul")
    result = {}
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("Niepoprawne dane szpuli")
        key = number(entry, "id")
        if key in result:
            raise ValueError("Powtórzona szpula")
        result[key] = entry
    return result


def material_cost(price, grams):
    return (price * round(grams * 100) + 50000) // 100000


def electricity(data):
    # Rates in ten-thousandths of PLN per kWh, energy in mWh.
    tariff=data.get("tariff","flat")
    if tariff not in ("flat","G12","G12w"):
        raise ValueError("Sprawdź taryfę")
    rate=number(data,"rate",10000,0,10000000)
    minutes=number(data,"minutes",1,0,44640) if "minutes" in data else 0
    low=0
    reduced=rate
    if tariff!="flat":
        if minutes==0:
            raise ValueError("Podaj czas wydruku")
        low=number(data,"lowMinutes",1,0,minutes)
        reduced=number(data,"reduced",10000)
    watts=None
    if data.get("estimatePower")=="on":
        if not minutes:
            raise ValueError("Podaj czas wydruku")
        watts=number(data,"watts",1,1,100000)
        mwh=(watts*minutes*1000+30)//60
    else:
        mwh=number(data,"wh",1000,0,10000000000)
    duration=minutes or 1
    divisor=duration*100000000
    total=mwh*((duration-low)*rate+low*reduced)
    cents=(total+divisor//2)//divisor
    return cents,(mwh,minutes*60,tariff,low*60,rate,reduced,watts)


def record_job(db, data, *, energy_known=True,monitor=None):
    report=cloud.parse(db,data["cloud"],monitor) if "cloud" in data else None
    if report and (report["resume"]!=data.get("confirmCloudFinish") or
                   report["resume"] is not None and type(data.get("confirmCloudFinish")) is not int):
        raise ValueError("Sprawdź ponownie zakończenie wydruku w Bambu Cloud.")
    if report and "run" in data:
        raise ValueError("Wybierz jedno źródło zadania")
    run=capture.settlement(db,data) if "run" in data else None
    if run and run["job_id"]:
        return
    token = "lan-"+run["identity"] if run else field(data, "request_id")
    if report:
        token="lan-"+report["identity"]
    elif not run and token.startswith("lan-"):
        raise ValueError("Zastrzeżony identyfikator LAN")
    if db.execute("SELECT 1 FROM jobs WHERE request_id=?", (token,)).fetchone():
        return
    usage = []
    allocations=[]
    history_only=set(report["protected"]) if report else set()
    if run:
        history_only.update(capture.protected(db,run["id"]).get(run["id"],[]))
    basis={}
    for entry in lines(data).values():
        reel = get_reel(db, entry)
        if "basis" in entry:
            parts=entry["basis"]
            if not isinstance(parts,dict) or report:
                raise ValueError("Sprawdź źródło rozliczenia.")
            base,fixed,booked=(number(parts,key,1,0,1000000000) for key in ("base","fixed","booked"))
            if not booked or not base+fixed<=booked<=base*1.25+fixed+2:
                raise ValueError("Sprawdź składniki masy z planera.")
            basis[reel["id"]]=(base,fixed,booked)
        if db.execute("SELECT 1 FROM archive WHERE reel_id=?", (reel["id"],)).fetchone():
            raise ValueError("Szpula jest w archiwum")
        grams = mass(entry, minimum=1)
        if reel["id"] not in history_only and grams > reel["grams"]:
            raise ValueError(f"Za mało filamentu na SP-{reel['id']}")
        allocations.append((reel["material"],grams))
        usage.append((reel["id"], reel["name"] + " · " + reel["material"], grams, reel["price"]))
    if report and sum(round(x[2]*100) for x in usage)!=sum(r["amount"] for r in report["rows"]):
        raise ValueError("Podział musi odpowiadać masie z raportu Cloud")
    if report:
        cloud.check_debits(report["rows"],allocations)
        cloud.check_split(report["rows"],usage,data.get("observedSplit") is True)
    cents,energy=electricity(data) if energy_known else (None,None)
    job = db.execute("""INSERT INTO jobs(title,reel,grams,material_cost,power_cost,failed,request_id)
                     VALUES(?,?,?,?,?,?,?)""",
                     (field(data, "title"), ", ".join(u[1] for u in usage),
                      round(sum(u[2] for u in usage),2), sum(material_cost(u[3],u[2]) for u in usage),
                      cents, data.get("failed") == "on", token))
    if energy:
        db.execute("INSERT INTO energy VALUES(?,?,?,?,?,?,?,?)",(job.lastrowid,*energy))
    annotate(db, job.lastrowid, data, 0)
    if run:
        db.execute("UPDATE runs SET job_id=? WHERE id=?",(job.lastrowid,run["id"]))
        db.execute("UPDATE jobs SET created=? WHERE id=?",(run["finished"],job.lastrowid))
    if report:
        db.execute("UPDATE jobs SET created=? WHERE id=?",(report["finished"],job.lastrowid))
        if report["resume"] is not None:
            db.execute("""UPDATE runs SET phase='FINISH',percent=100,finished=?,revision=revision+1,
                       measurement=(SELECT COALESCE(MAX(id),0) FROM measurements) WHERE id=?""",
                       (report["finished"],report["lan"]))
            db.execute("DELETE FROM lan_approval WHERE run_id=?",(report["lan"],))
        db.execute("UPDATE runs SET job_id=? WHERE identity=?",(job.lastrowid,report["identity"]))
    for entry in usage:
        db.execute("INSERT INTO usage(job_id,reel_id,label,grams,price) VALUES(?,?,?,?,?)",
                   (job.lastrowid, *entry))
        if entry[0] in basis:
            db.execute("INSERT INTO usage_basis VALUES(?,?,?,?,?)",(job.lastrowid,entry[0],*basis[entry[0]]))
        if entry[0] in history_only:
            db.execute("INSERT INTO imported_usage VALUES(?,?,1,1)",(job.lastrowid,entry[0]))
            continue
        db.execute("UPDATE reels SET grams=round(grams-?,2),version=version+1 WHERE id=?", (entry[2],entry[0]))


def annotate(db, job_id, data, revision):
    row = db.execute("""SELECT COALESCE(a.revision,0) FROM jobs j
                        LEFT JOIN annotations a ON j.id=a.job_id WHERE j.id=?""",
                     (job_id,)).fetchone()
    if not row or row[0] != revision:
        raise ValueError("Dane wydruku zmieniły się. Odśwież stronę.")
    db.execute("""INSERT INTO annotations(job_id,note,printer,favorite,revision)
                  VALUES(?,?,?,?,?) ON CONFLICT(job_id) DO UPDATE SET
                  note=excluded.note,printer=excluded.printer,favorite=excluded.favorite,
                  revision=excluded.revision""",
               (job_id, field(data,"note",False,1000), field(data,"printer",False),
                data.get("favorite") == "on", revision + 1))


def link_usage(db,data):
    job_id=number(data,"id",minimum=1)
    job=db.execute("SELECT * FROM jobs WHERE id=?",(job_id,)).fetchone()
    if (not job or not (job["request_id"] or "").startswith("legacy-") or
            db.execute("SELECT 1 FROM usage WHERE job_id=?",(job_id,)).fetchone()):
        raise ValueError("Sprawdź przypisania w historii i odśwież dane")
    entries=lines(data)
    if sum(round(mass(entry,minimum=1)*100) for entry in entries.values())!=round(job["grams"]*100):
        raise ValueError("Suma pozycji musi być równa masie wydruku")
    labels=[]
    cost=0
    protected=None
    for rid,entry in entries.items():
        reel=get_reel(db,entry)
        grams=mass(entry,minimum=1)
        if entry.get("mode") not in ("history","debit"):
            raise ValueError("Wybierz sposób rozliczenia")
        history=entry["mode"]=="history"
        if not history:
            if disputed_material(job):
                raise ValueError("Niezgodne materiały w kopii. Dostępne jest tylko powiązanie w historii")
            if protected is None and job["created"] and not job["request_id"].startswith("legacy-created-"):
                protected=set(cloud.protected(db,cloud.instant(job["created"],True)))
            if protected is None or rid in protected or db.execute(
                    "SELECT 1 FROM weigh_guards WHERE reel_id=?",(rid,)).fetchone():
                raise ValueError(f"SP-{rid} · po ważeniu lub bez daty dostępna jest tylko historia")
            if db.execute("SELECT 1 FROM archive WHERE reel_id=?",(rid,)).fetchone():
                raise ValueError("Szpula w archiwum. Możesz powiązać ją tylko w historii")
            prior=mass(entry,"prior")
            debit=round(grams-prior,2)
            if debit<=0 or debit>reel["grams"]:
                raise ValueError(f"Sprawdź odjętą masę i dostępny filament na SP-{rid}")
            db.execute("UPDATE reels SET grams=round(grams-?,2),version=version+1 WHERE id=?",(debit,rid))
        label=reel["name"]+" · "+reel["material"]
        labels.append(label)
        cost+=material_cost(reel["price"],grams)
        db.execute("INSERT INTO usage(job_id,reel_id,label,grams,price) VALUES(?,?,?,?,?)",
                   (job_id,rid,label,grams,reel["price"]))
        db.execute("INSERT INTO imported_usage VALUES(?,?,0,?)",(job_id,rid,history))
    if job["material_cost"]==cost:
        db.execute("UPDATE imported_usage SET editable=1 WHERE job_id=?",(job_id,))
    db.execute("UPDATE jobs SET reel=? WHERE id=?",(", ".join(labels),job_id))


def correct_job(db, data):
    job_id = number(data, "id")
    entries = lines(data)
    original = db.execute("""SELECT u.*, i.editable, i.history_only FROM usage u
                             LEFT JOIN imported_usage i USING(job_id,reel_id)
                             WHERE u.job_id=?""", (job_id,)).fetchall()
    if any(row["editable"]==0 for row in original):
        raise ValueError("Brak zgodnych danych o koszcie w eksporcie")
    if not original or {u["reel_id"] for u in original} != entries.keys():
        raise ValueError("Sprawdź listę szpul")
    total = cost = 0
    for row in original:
        rid = row["reel_id"]
        entry = entries[rid]
        if number(entry, "revision") != row["revision"]:
            raise ValueError("Rozliczenie zmieniło się. Odśwież stronę.")
        grams = mass(entry)
        total += grams
        cost += material_cost(row["price"], grams)
        delta = round(row["grams"] - grams,2)
        measured = db.execute("SELECT 1 FROM measurements WHERE reel_id=? AND through_job>=?",
                              (rid, job_id)).fetchone()
        if delta and not measured and not row["history_only"]:
            updated = db.execute("""UPDATE reels SET grams=round(grams+?,2),version=version+1
                                 WHERE id=? AND round(grams+?,2) BETWEEN 0 AND 10000000""",
                                 (delta,rid,delta))
            if not updated.rowcount and db.execute("SELECT 1 FROM reels WHERE id=?", (rid,)).fetchone():
                raise ValueError(f"Sprawdź dostępny filament na SP-{rid}")
        db.execute("UPDATE usage SET grams=?,revision=revision+1 WHERE job_id=? AND reel_id=?",
                   (grams,job_id,rid))
    db.execute("UPDATE jobs SET grams=?,material_cost=? WHERE id=?", (round(total,2),cost,job_id))


def mark_measurement(db, reel_id, grams, measured=None):
    # Job IDs order manual jobs and weighings even in the same second.
    db.execute("""INSERT INTO measurements(reel_id,grams,through_job,created)
               SELECT ?,?,COALESCE(MAX(id),0),COALESCE(?,strftime('%Y-%m-%d %H:%M:%f','now')) FROM jobs""",
               (reel_id,grams,measured))


def depleted(db,item,data):
    rid=item["id"]
    stations.check_slot(db,None,rid)
    if item["slot"] or db.execute("""SELECT 1 FROM feed_events f JOIN runs r ON r.id=f.run_id
                                WHERE f.reel_id=? AND r.job_id IS NULL""",(rid,)).fetchone():
        raise ValueError("Najpierw rozlicz wydruk i odłącz szpulę od podajnika.")
    if item["grams"]<=0:
        raise ValueError("Szpula jest już pusta.")
    sample=None
    if data.get("learn") is True:
        ref=db.execute("SELECT * FROM measurements WHERE reel_id=? ORDER BY id DESC LIMIT 1",(rid,)).fetchone()
        if not ref:
            raise ValueError("Brak ważenia początkowego. Zapisz zero bez uczenia.")
        rows=db.execute("""SELECT u.grams,u.label,j.failed,j.request_id,i.history_only,x.base,x.fixed,x.booked
            FROM usage u JOIN jobs j ON j.id=u.job_id
            LEFT JOIN usage_basis x ON x.job_id=u.job_id AND x.reel_id=u.reel_id
            LEFT JOIN imported_usage i ON i.job_id=u.job_id AND i.reel_id=u.reel_id
            WHERE u.reel_id=? AND u.job_id>?""",(rid,ref["through_job"])).fetchall()
        measured=round(ref["grams"]*100)
        charged=sum(round(u["grams"]*100) for u in rows)
        actual=measured-sum(u["fixed"] or 0 for u in rows)
        raw=sum(u["base"] if u["base"] is not None else round(u["grams"]*100) for u in rows)
        if (raw<20000 or actual<raw or actual*10>raw*11 or measured!=charged+round(item["grams"]*100)
            or any(u["booked"] is not None and u["booked"]!=round(u["grams"]*100) for u in rows)
            or any(u["failed"] or u["history_only"] is not None or disputed_material(u)
                   or not u["label"].endswith(" · "+item["material"]) for u in rows)):
            raise ValueError("Brak spójnej próbki co najmniej 200 g z odchyleniem do 10%. Zapisz zero bez uczenia.")
        variant=db.execute("SELECT subtype FROM variants WHERE reel_id=?",(rid,)).fetchone()
        sample=(ref["id"],item["material"].casefold(),variant[0].casefold() if variant else "",raw,actual)
    weigh(db,item,{"gross":item["tare"]})
    if sample:
        db.execute("INSERT INTO depletion VALUES(last_insert_rowid(),?,?,?,?,?)",sample)


def weigh(db, item, data, measured=None):
    rid = item["id"]
    if db.execute("SELECT 1 FROM archive WHERE reel_id=?", (rid,)).fetchone():
        raise ValueError("Najpierw przywróć szpulę")
    if db.execute("SELECT 1 FROM drying WHERE reel_id=? AND status='running'", (rid,)).fetchone():
        raise ValueError("Trwa suszenie. Pomiń tę szpulę.")
    gross = number(data,"gross",100,0,2000000000)
    net = gross - round(item["tare"] * 100)
    if not 0 <= net <= 1000000000:
        raise ValueError("Sprawdź masę brutto i tarę szpuli")
    db.execute("UPDATE reels SET grams=?, version=version+1 WHERE id=?", (net/100,rid))
    mark_measurement(db,rid,net/100,measured)


class EditConflict(ValueError):
    """The same field was modified by a different client."""


def profile_value(data, key):
    """Compare form inputs in the same integer units as their SQLite columns."""
    if key == "price":
        return number(data,key,100)
    if key in PROFILE_SCALES or key in ("diameter","density"):
        if data.get(key) in ("",None):
            return None
        if key in ("diameter","density"):
            return number(data,key,1000,1,30000)
        return number(data,key,PROFILE_SCALES[key],int(key=="flow"),
                      1000000000 if key=="nominal" else 10000000)
    value = field(data,key,key in ("name","material","color"),{"memo":1000,"subtype":64}.get(key,80))
    if key=="color":
        if not re.fullmatch(r"#[a-fA-F0-9]{6}",value):
            raise ValueError("Nieprawidłowy kolor")
        value=value.lower()
    return value


def store_profile(db,rid,data):
    store_details(db,rid,data)
    if "subtype" in data:
        subtype=profile_value(data,"subtype")
        db.execute("DELETE FROM variants WHERE reel_id=?",(rid,))
        if subtype:
            db.execute("INSERT INTO variants VALUES(?,?)",(rid,subtype))
    if "diameter" in data or "density" in data:
        previous=db.execute("SELECT * FROM profiles WHERE reel_id=?",(rid,)).fetchone()
        values=[profile_value(data,k) if k in data else (previous[k] if previous else None)
                for k in ("diameter","density")]
        db.execute("""INSERT INTO profiles(reel_id,diameter,density) VALUES(?,?,?)
                      ON CONFLICT(reel_id) DO UPDATE SET
                      diameter=excluded.diameter,density=excluded.density""",(rid,*values))


def update_profile_fields(db, data):
    """Compare only edited fields under the same lock as the write."""
    changes = data["patch"]
    allowed = {"name","shelf","memo","barcode","color","material","subtype",
               "price","diameter","density",*PROFILE_SCALES}
    if not isinstance(changes, dict) or not changes or changes.keys() - allowed:
        raise ValueError("Niepoprawna lista zmian szpuli")
    rid = number(data, "id")
    item = db.execute("""SELECT r.name,r.shelf,r.price,r.material,lower(r.color) AS color,
                         coalesce(d.memo,'') AS memo,coalesce(d.barcode,'') AS barcode,
                         coalesce(v.subtype,'') AS subtype,p.diameter,p.density,d.nominal,d.flow,d.pa
                         FROM reels r LEFT JOIN material_details d ON d.reel_id=r.id
                         LEFT JOIN variants v ON v.reel_id=r.id LEFT JOIN profiles p ON p.reel_id=r.id
                         WHERE r.id=? AND NOT EXISTS (SELECT 1 FROM archive WHERE reel_id=r.id)""",
                      (rid,)).fetchone()
    if not item:
        raise ValueError("Brak aktywnej szpuli")
    updates = {}
    for key, pair in changes.items():
        if not isinstance(pair,dict) or set(pair)!={"before","after"}:
            raise ValueError("Niepełna zmiana szpuli")
        before=profile_value({key:pair["before"]},key)
        value=profile_value({key:pair["after"]},key)
        if item[key] == value:
            continue
        if item[key] != before:
            raise EditConflict("Konflikt edycji szpuli")
        updates[key] = value
    if updates:
        store_profile(db,rid,{k:changes[k]["after"] for k in updates})
        # The scale guard observes identity, material and price updates, not metadata.
        columns = [k for k in ("name","material","color","price","shelf") if k in updates]
        assignments = "".join(f"{key}=?," for key in columns)
        db.execute(f"UPDATE reels SET {assignments}version=version+1 WHERE id=?",
                   [updates[key] for key in columns]+[rid])


def change(db, action, data, *, monitor=None):
    with db:
        db.execute("BEGIN IMMEDIATE")
        if action=="cost-defaults":
            return save_cost_defaults(db,data)
        if action in maintenance.ACTIONS:
            return maintenance.record(db,action,data)
        if action in workshop.ACTIONS:
            return workshop.change_workshop(db,action,data)
        if action == "approve-run":
            return capture.approve(db,data)
        if action == "job":
            return record_job(db, data,monitor=monitor)
        if action == "annotate":
            return annotate(db, number(data,"id"), data, number(data,"revision"))
        if action == "link-usage":
            return link_usage(db,data)
        if action == "correct":
            return correct_job(db, data)
        if action == "edit" and "patch" in data:
            return update_profile_fields(db, data)
        if action != "add":
            item = get_reel(db, data)
        if action == "depleted":
            return depleted(db,item,data)
        if action == "weigh":
            return weigh(db,item,data)
        if action in ("archive","delete"):
            stations.check_slot(db,None,item["id"])
        if action in ("archive","delete") and db.execute(
                "SELECT 1 FROM drying WHERE reel_id=? AND status='running'",(item["id"],)).fetchone():
            raise ValueError("Najpierw zakończ lub anuluj suszenie")
        if action in ("archive","restore"):
            if action == "archive":
                db.execute("INSERT OR IGNORE INTO archive VALUES(?)",(item["id"],))
            else:
                db.execute("DELETE FROM archive WHERE reel_id=?",(item["id"],))
            db.execute("DELETE FROM feed_locks WHERE reel_id=?",(item["id"],))
            db.execute("UPDATE reels SET version=version+1,slot=NULL WHERE id=?",(item["id"],))
            return
        if action in ("add", "edit"):
            if action == "edit" and db.execute("SELECT 1 FROM archive WHERE reel_id=?", (item["id"],)).fetchone():
                raise ValueError("Najpierw przywróć szpulę")
            slot = field(data, "slot", False) or None
            color = field(data, "color")
            if slot and not re.fullmatch(r"[A-D][1-4]|EXT", slot):
                raise ValueError("Nieznany slot")
            if slot:
                stations.check_slot(db,slot,item["id"] if action=="edit" else None)
            if not re.fullmatch(r"#[a-fA-F0-9]{6}", color):
                raise ValueError("Nieprawidłowy kolor")
            fields = (field(data, "name"), field(data, "material"), color,
                      field(data, "shelf", False), slot, mass(data),
                      number(data, "price", 100), mass(data, "tare"))
            try:
                if action == "add":
                    added = db.execute("INSERT INTO reels(name,material,color,shelf,slot,grams,price,tare) VALUES(?,?,?,?,?,?,?,?)", fields)
                else:
                    db.execute("""UPDATE reels SET name=?,material=?,color=?,shelf=?,slot=?,
                               grams=?,price=?,tare=?,version=version+1 WHERE id=?""", (*fields, item["id"]))
                reel_id = added.lastrowid if action == "add" else item["id"]
                if data.get("weighed") is True or (action=="edit" and fields[5]!=item["grams"]):
                    mark_measurement(db,reel_id,fields[5])
                store_profile(db,reel_id,data)
                if not slot or data.get("locked") is False:
                    db.execute("DELETE FROM feed_locks WHERE reel_id=?",(reel_id,))
                elif data.get("locked") is True:
                    db.execute("INSERT OR IGNORE INTO feed_locks VALUES(?)",(reel_id,))
                if data.get("forgetTag") is True:
                    db.execute("DELETE FROM reel_tags WHERE reel_id=?",(reel_id,))
            except sqlite3.IntegrityError:
                raise ValueError("Slot jest zajęty. Zwolnij go na poprzedniej szpuli.")
        elif action == "delete":
            db.execute("DELETE FROM reels WHERE id=?", (item["id"],))
        else:
            raise ValueError("Nieznane działanie")
