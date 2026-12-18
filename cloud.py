"""Read an individual Bambu task without credentials or network access."""
from datetime import datetime, timezone
from hashlib import sha256
import re
from capture import identity
from feeders import polymer
from collections import Counter


TABLES=("legacy_weighings","legacy_cloud")
SCHEMA="""
CREATE TABLE IF NOT EXISTS weigh_guards(
    reel_id INTEGER PRIMARY KEY REFERENCES reels(id) ON DELETE CASCADE,
    imported TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS legacy_weighings(
    reel_id INTEGER PRIMARY KEY REFERENCES reels(id) ON DELETE CASCADE,
    measured TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS legacy_cloud(
    job_id INTEGER PRIMARY KEY REFERENCES jobs(id), digest TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS legacy_task ON legacy_cloud(digest);
"""


def task_digest(value):
    if type(value) not in (str,int) or not re.fullmatch("[1-9][0-9]{0,30}",str(value)):
        return None
    return sha256(("cloud-task:"+str(value)).encode()).hexdigest()


def migrated_job(db,task_id):
    digest=task_digest(task_id)
    if not digest:
        return None
    match=db.execute("SELECT job_id FROM legacy_cloud WHERE digest=? ORDER BY job_id LIMIT 1",
                     (digest,)).fetchone()
    return match[0] if match else None


def slot_key(item):
    def index(key):
        n=item.get(key)
        if type(n) is int or (isinstance(n,str) and re.fullmatch("[0-9]{1,4}",n)):
            return int(n)
        return -1
    bank,slot,flat=map(index,("amsId","slotId","ams"))
    if 0<=bank<=255 and 0<=slot<=3 and (bank or slot or flat<0):
        return bank,slot
    if flat in (253,254,255):
        return min(flat+1,255),0
    if 128<=flat<=135:
        return flat,0
    if 0<=flat<128 or 512<=flat<=543:
        return divmod(flat,4)
    return -1,-1


def instant(value,local_db=False):
    if not isinstance(value,str) or len(value)>64:
        raise ValueError("Brak czasu zakończenia zadania")
    try:
        dt=datetime.fromisoformat(value.replace("Z","+00:00"))
        if dt.tzinfo is None:
            if not local_db:
                raise ValueError()
            dt=dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except (ValueError,OverflowError):
        raise ValueError("Sprawdź datę i strefę czasową raportu") from None


def protected(db,end):
    return [rid for rid,stamp in db.execute("""SELECT reel_id,created FROM measurements
            UNION ALL SELECT reel_id,measured FROM legacy_weighings
            UNION ALL SELECT reel_id,imported FROM weigh_guards""")
            if instant(stamp,True)>end]


def parse(db,task,monitor=None):
    from inventory import field,number
    if not isinstance(task,dict) or task.get("status")!=2:
        raise ValueError("Wybierz pojedyncze zakończone zadanie Cloud")
    device=field(task,"deviceId")
    key=task.get("id")
    if (not task_digest(key)
            or not re.fullmatch("[A-Za-z0-9_-]+",device)):
        raise ValueError("Brak identyfikatora drukarki lub zadania")
    if migrated_job(db,key) is not None:
        raise ValueError("Ten identyfikator zadania Cloud występuje w historii z 20.0.3")
    digest=identity(device,str(key))
    if db.execute("SELECT 1 FROM jobs WHERE request_id=?",("lan-"+digest,)).fetchone():
        raise ValueError("To zadanie LAN lub Cloud jest już w historii")
    run=db.execute("SELECT * FROM runs WHERE identity=?",(digest,)).fetchone()
    end=instant(task.get("endTime"))
    resume=None
    if run and run["phase"]!="FINISH":
        import bambu
        if run["phase"] not in ("RUNNING","PAUSE") or run["finished"] or run["job_id"]:
            raise ValueError("Sprzeczny wynik zadania w dzienniku drukarki")
        if not bambu.account.confirmed(task):
            raise ValueError("Brakuje końca wydruku. Pobierz świeży raport z konta Bambu Cloud.")
        if end<instant(run["started"],True) or end>datetime.now(timezone.utc):
            raise ValueError("Data zakończenia nie pasuje do przebiegu wydruku.")
        if monitor is None or monitor.matching_job(device,key).get("state") in ("RUNNING","PREPARE","PAUSE","FAILED"):
            raise ValueError("Bieżący stan drukarki nie potwierdza zakończenia zadania.")
        resume=run["revision"]
    if task.get("startTime") and instant(task["startTime"])>end:
        raise ValueError("Niepoprawna kolejność dat zadania")
    rows=materials(task)
    if run and not resume and end>=instant(run["started"],True):
        attach_reels(db,run,rows)
    seconds=number(task,"costTime",1,0,2678400) if task.get("costTime") is not None else None
    return dict(title=field(task,"title"),finished=end.replace(tzinfo=None).isoformat(" "),
                seconds=seconds,rows=rows,protected=sorted(set(protected(db,end))),
                identity=digest,lan=run["id"] if run else None,resume=resume)


def materials(task):
    from inventory import field,number
    total=number(task,"weight",100,1,1000000000)
    parts=task.get("amsDetailMapping")
    if parts is None or parts==[]:
        parts=[{"weight":total/100}]
    if not isinstance(parts,list) or len(parts)>100:
        raise ValueError("Sprawdź dane AMS")
    rows=[]
    for part in parts:
        if not isinstance(part,dict):
            raise ValueError("Sprawdź dane podajnika")
        bank,tray=slot_key(part)
        slot="ABCD"[bank]+str(tray+1) if 0<=bank<4 else ""
        amount=number(part,"weight",100,0,1000000000)
        if amount:
            profiles=[field(part,key) for key in ("filamentType","targetFilamentType") if part.get(key)]
            if len({polymer(name) for name in profiles})>1:
                raise ValueError(f"Sprzeczne materiały w raporcie Cloud ({profiles[0]} i {profiles[1]}). Sprawdź podajnik i rozlicz ręcznie.")
            rows.append(dict(slot=slot,key=f"{bank}:{tray}",amount=amount,
                             material=profiles[-1] if profiles else ""))
    if sum(r["amount"] for r in rows)!=total:
        raise ValueError("Suma mas podajników różni się od masy wydruku")
    return rows


def attach_reels(db,run,rows):
    """Suggest an entire split only when independent AMS observations agree."""
    if (run["phase"]!="FINISH" or not run["layers"] or run["layer"]!=run["layers"]
            or not rows or any(not r["slot"] or not r["material"] for r in rows)):
        return
    key=run["id"]
    if db.execute("""SELECT 1 FROM local_skips WHERE run_id=? UNION ALL
                     SELECT 1 FROM run_plans WHERE run_id=? AND (conflict OR skipped OR mass!=?)""",
                  (key,key,sum(r["amount"] for r in rows))).fetchone():
        return
    evidence=db.execute("""SELECT e.layer,e.slot,e.reel_id,r.material,r.color,t.material AS observed,
                        t.color AS observed_color,t.tag,g.digest,t.conflict,i.issue,a.reel_id AS archived,
                        EXISTS(SELECT 1 FROM measurements m WHERE m.reel_id=e.reel_id
                            AND julianday(m.created)>=julianday(?)) AS weighed
                        FROM feed_events e
                        LEFT JOIN reels r ON r.id=e.reel_id
                        LEFT JOIN local_trays t ON t.run_id=e.run_id AND t.slot=e.slot
                        LEFT JOIN reel_tags g ON g.reel_id=e.reel_id
                        LEFT JOIN feed_issues i ON i.event=e.id
                        LEFT JOIN archive a ON a.reel_id=e.reel_id
                        WHERE e.run_id=? ORDER BY e.id""",(run["started"],key))
    verified={}
    for e in evidence:
        slot=e["slot"]
        if ((not verified and e["layer"]!=1) or not e["reel_id"] or not e["observed"]
                or e["conflict"] or e["issue"] or e["archived"] or e["weighed"]
                or not e["material"] or e["observed"]!=polymer(e["material"])
                or e["observed_color"] and "#"+e["observed_color"]!=e["color"].upper()
                or e["tag"] and e["tag"]!=e["digest"]
                or slot in verified and verified[slot][0]!=e["reel_id"]):
            return
        verified[slot]=(e["reel_id"],e["observed"])
    if (set(verified)!={r["slot"] for r in rows}
            or len({v[0] for v in verified.values()})!=len(verified)
            or any(verified[r["slot"]][1]!=polymer(r["material"]) for r in rows)):
        return
    for row in rows:
        row["observedReel"]=verified[row["slot"]][0]


def check_split(rows,usage,required):
    expected=Counter()
    for row in rows:
        if "observedReel" not in row:
            if required:
                raise ValueError("Powiązanie AMS się zmieniło. Odśwież podgląd zadania.")
            return
        expected[row["observedReel"]]+=row["amount"]
    if expected!={reel:round(amount*100) for reel,_,amount,_ in usage}:
        raise ValueError("Masy szpul różnią się od podziału potwierdzonego przez AMS. Sprawdź podajniki.")


def check_debits(rows,allocations):
    # A user may split one feeder between multiple matching reels. Unknown
    # materials can account for the remainder but cannot offset a known deficit.
    available=Counter()
    for material,grams in allocations:
        available[polymer(material)]+=round(grams*100)
    for row in rows:
        name=row["material"]
        if name:
            available[polymer(name)]-=row["amount"]
            if available[polymer(name)]<0:
                raise ValueError(f"Sprawdź szpule i masę dla {name}. Podział nie odpowiada raportowi Cloud.")


def preview(db,task,monitor=None):
    """Running jobs allow projections only. All commits still require parse()."""
    if isinstance(task,dict) and type(task.get("status")) is int and task["status"] in (1,4):
        from inventory import field
        report=dict(running=True,title=field(task,"title"),rows=materials(task),protected=[])
        if monitor is not None and task_digest(task.get("id")):
            current=monitor.matching_job(task.get("deviceId"),task["id"])
            if current.get("state") in ("RUNNING","PAUSE") and "mc_percent" in current:
                report["progress"]=current["mc_percent"]
    else:
        report=parse(db,task,monitor)
    labels=[r[0] for r in db.execute("SELECT DISTINCT material FROM reels")]
    for row in report["rows"]:
        if row["material"]:
            row["compatible"]=[x for x in labels if polymer(x)==polymer(row["material"])]
    return report
