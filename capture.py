"""Restart-safe LAN observations. Only an explicit settlement changes inventory."""
from contextlib import closing
from hashlib import sha256
import re
import sqlite3
import stations
from feeders import polymer

TABLES=("runs","feed_events")
SCHEMA="""
-- Local guard only. Keep device fingerprints out of portable JSON backups.
CREATE TABLE IF NOT EXISTS lan_inflight(device TEXT PRIMARY KEY NOT NULL);
CREATE TABLE IF NOT EXISTS runs(
  id INTEGER PRIMARY KEY, identity TEXT UNIQUE NOT NULL, title TEXT NOT NULL,
  phase TEXT NOT NULL, layer INTEGER NOT NULL, layers INTEGER NOT NULL,
  percent INTEGER NOT NULL, started TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  finished TEXT, measurement INTEGER, job_id INTEGER UNIQUE REFERENCES jobs(id),
  revision INTEGER NOT NULL DEFAULT 1);
-- A user decision for one local task. Never copy consent to another installation.
CREATE TABLE IF NOT EXISTS local_skips(
  run_id INTEGER PRIMARY KEY REFERENCES runs(id) ON DELETE CASCADE);
-- Local observations for a paired phone that does not own the server inventory.
-- Deliberately excluded from backups. Missing fields never erase evidence.
CREATE TABLE IF NOT EXISTS local_trays(
  run_id INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
  slot TEXT NOT NULL, material TEXT, color TEXT, tag TEXT, conflict INTEGER NOT NULL,
  PRIMARY KEY(run_id,slot));
-- Independent plan seen on the handset, used only to veto stale PC forecasts.
CREATE TABLE IF NOT EXISTS local_cloud_checks(
  run_id INTEGER PRIMARY KEY REFERENCES runs(id) ON DELETE CASCADE,
  mass INTEGER, slot TEXT, material TEXT, conflict INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS lan_approval(
  run_id INTEGER PRIMARY KEY REFERENCES runs(id) ON DELETE CASCADE,
  reel INTEGER NOT NULL, version INTEGER NOT NULL, mass INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS run_plans(
  run_id INTEGER PRIMARY KEY REFERENCES runs(id) ON DELETE CASCADE,
  mass INTEGER NOT NULL CHECK(typeof(mass)='integer' AND mass BETWEEN 1 AND 10000000),
  plate INTEGER CHECK(plate IS NULL OR (typeof(plate)='integer' AND plate BETWEEN 1 AND 9999)),
  layers INTEGER NOT NULL CHECK(typeof(layers)='integer' AND layers BETWEEN 1 AND 1000000),
  single_tool INTEGER NOT NULL CHECK(single_tool IN (0,1)),
  skipped INTEGER NOT NULL CHECK(skipped IN (0,1)),
  conflict INTEGER NOT NULL CHECK(conflict IN (0,1)));
CREATE TABLE IF NOT EXISTS feed_events(
  id INTEGER PRIMARY KEY, run_id INTEGER NOT NULL REFERENCES runs(id),
  layer INTEGER NOT NULL, slot TEXT NOT NULL, reel_id INTEGER,
  created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE INDEX IF NOT EXISTS feed_history ON feed_events(run_id,id);
CREATE TABLE IF NOT EXISTS feed_issues(
  event INTEGER PRIMARY KEY REFERENCES feed_events(id) ON DELETE CASCADE,
  issue TEXT NOT NULL CHECK(issue IN ('ambiguous','rfid','material','color','variant')));
"""
ACTIVE=("RUNNING","PAUSE")
FINAL=("FINISH","FAILED")


def identity(device,task):
    return sha256((device+"\0"+task).encode()).hexdigest()


def resolve_mount(db,run_id,slot,report):
    """Keep ambiguous evidence out of all suggested debits, including after a restart."""
    mounted=db.execute("""SELECT r.id,r.material,r.color,v.subtype,t.digest FROM reels r
            LEFT JOIN variants v ON v.reel_id=r.id LEFT JOIN reel_tags t ON t.reel_id=r.id
            WHERE r.slot=?""",(slot,)).fetchone()
    previous=db.execute("""SELECT i.issue FROM feed_events e LEFT JOIN feed_issues i ON i.event=e.id
            WHERE e.run_id=? AND e.slot=? ORDER BY e.id DESC LIMIT 1""",(run_id,slot)).fetchone()
    prior=previous["issue"] if previous else None
    slots=report.get("slots",{})
    if slot in report.get("unverified_slots",()) or (slot=="EXT" and report.get("external",1) is None):
        return None,"ambiguous"
    tray=report.get("external") if slot=="EXT" else slots.get(slot)
    if not mounted:
        return None,prior
    if tray:
        uid=tray.get("digest")
        if uid:
            if sum(t.get("digest")==uid for t in [*slots.values(),report.get("external") or {}])>1:
                return None,"ambiguous"
            if mounted["digest"]!=uid:
                return None,"rfid"
        elif prior in ("rfid","ambiguous"):
            return None,prior
        if polymer(tray["material"])!=polymer(mounted["material"]):
            return None,"material"
        if tray.get("variant") and mounted["subtype"] and tray["variant"].casefold()!=mounted["subtype"].casefold():
            return None,"variant"
        if tray.get("color") and "#"+tray["color"].upper()!=mounted["color"].upper():
            return None,"color"
        if prior=="color" and not tray.get("color") or prior=="variant" and not tray.get("variant"):
            return None,prior
    elif prior:
        return None,prior
    return mounted["id"],None


def merge_evidence(old,fields,invalid):
    """Keep first known values, fill missing fields and latch any disagreement."""
    if old:
        if old["conflict"]:
            return
        invalid=invalid or any(a and b and a!=b for a,b in zip(old,fields))
        fields=tuple(a or b for a,b in zip(old,fields))
        if not invalid and fields==tuple(old)[:-1]:
            return
    return (*fields,invalid)


def remember_tray(db,rid,slot,report):
    """Preserve evidence of a swap even if no local reel is assigned to this feeder."""
    tray=report.get("external") if slot=="EXT" else report.get("slots",{}).get(slot)
    uncertain=slot in report.get("unverified_slots",()) or (slot=="EXT" and report.get("external",1) is None)
    if not tray and not uncertain:
        return
    tray=tray or {}
    fields=(polymer(tray["material"]) if tray.get("material") else None,
            (tray.get("color") or "").upper() or None,tray.get("digest"))
    old=db.execute("SELECT material,color,tag,conflict FROM local_trays WHERE run_id=? AND slot=?",
                   (rid,slot)).fetchone()
    if update:=merge_evidence(old,fields,uncertain):
        db.execute("INSERT OR REPLACE INTO local_trays VALUES(?,?,?,?,?,?)",(rid,slot,*update))


def cloud_evidence(plan):
    if not plan:
        return
    invalid=plan.get("reason") in ("ambiguous","conflict") or bool(plan.get("slotGrams"))
    grams=plan.get("grams")
    mass=round(grams*100) if type(grams) in (float,int) and 0<grams<=10000000 else None
    if not mass and not invalid:
        return
    fields=mass,plan.get("slot"),polymer(plan["material"]) if plan.get("material") else None
    return (*fields,invalid)


def remember_cloud(db,rid,plan):
    evidence=cloud_evidence(plan)
    if not evidence:
        return
    old=db.execute("SELECT mass,slot,material,conflict FROM local_cloud_checks WHERE run_id=?",(rid,)).fetchone()
    if update:=merge_evidence(old,evidence[:-1],evidence[-1]):
        db.execute("INSERT OR REPLACE INTO local_cloud_checks VALUES(?,?,?,?,?)",(rid,*update))


def keep_plan(db,rid,report,layers):
    # Keep the original plan as evidence. A later disagreement must never
    # silently replace a plate that has already been seen by the operator.
    plan=report.get("platePlan") or {}
    previous=db.execute("SELECT * FROM run_plans WHERE run_id=?",(rid,)).fetchone()
    if report.get("omitted") or plan.get("skipped"):
        db.execute("INSERT OR IGNORE INTO local_skips VALUES(?)",(rid,))
    omitted=bool(db.execute("SELECT 1 FROM local_skips WHERE run_id=?",(rid,)).fetchone())
    grams=plan.get("grams")
    plate=plan.get("plate")
    valid=(type(grams) in (float,int) and .005<=grams<=100000 and round(grams*100)>0
           and (plate is None or type(plate) is int and 1<=plate<=9999)
           and type(layers) is int and 0<layers<=1000000 and layers==plan.get("layers"))
    material=plan.get("material")
    mismatch=bool(material and plan.get("single") and any(polymer(r[0])!=polymer(material)
        for r in db.execute("""SELECT r.material FROM feed_events e JOIN reels r ON r.id=e.reel_id
                               WHERE e.run_id=?""",(rid,))))
    if previous:
        conflict=mismatch or plan.get("reason") in ("identity","plate","layers","ambiguous") or bool(layers and layers!=previous["layers"]) or (valid and
            (round(grams*100)!=previous["mass"] or plate!=previous["plate"]
             or bool(plan.get("single"))!=previous["single_tool"]))
        if (conflict and not previous["conflict"]) or (omitted and not previous["skipped"]):
            db.execute("UPDATE run_plans SET skipped=max(skipped,?), conflict=max(conflict,?) WHERE run_id=?",
                       (omitted,conflict,rid))
            return True
    elif valid:
        db.execute("INSERT INTO run_plans VALUES(?,?,?,?,?,?,?)",
                   (rid,round(grams*100),plate,layers,plan.get("single") is True,omitted,mismatch))
        return True
    return False


def describe_plan(row):
    return dict(grams=row["mass"]/100,plate=row["plate"],layers=row["layers"],
                skipped=bool(row["skipped"]),conflict=bool(row["conflict"]),single=bool(row["single_tool"]))


def approval_candidate(db,run):
    rows=db.execute("""SELECT e.slot,r.id,r.version,p.mass FROM feed_events e
                       JOIN run_plans p ON p.run_id=e.run_id
                       JOIN reels r ON r.id=e.reel_id AND r.slot=e.slot
                       WHERE e.run_id=? AND e.layer=1 AND p.single_tool AND p.layers=?
                       AND NOT p.skipped AND NOT p.conflict AND round(r.grams*100)>=p.mass
                       AND NOT EXISTS(SELECT 1 FROM archive WHERE reel_id=r.id)
                       AND NOT EXISTS(SELECT 1 FROM feed_issues WHERE event=e.id)
                       AND (SELECT count(*) FROM feed_events WHERE run_id=e.run_id)=1""",
                    (run["id"],run["layers"])).fetchone()
    return rows


def approve(db,data):
    from inventory import mass,number
    key=number(data,"run")
    row=db.execute("SELECT * FROM runs WHERE id=? AND revision=? AND job_id IS NULL AND finished IS NULL",
                   (key,number(data,"runRevision"))).fetchone()
    if not row or row["phase"] not in ACTIVE:
        raise ValueError("Zadanie zmieniło się. Odśwież dane LAN.")
    if data.get("withdraw") is True:
        db.execute("DELETE FROM lan_approval WHERE run_id=?",(key,))
    else:
        expected=(number(data,"id"),number(data,"version"),round(mass(data,minimum=1)*100))
        choice=approval_candidate(db,row)
        if (not choice or tuple(choice)[1:]!=expected or choice["slot"]!=data.get("slot")
                or db.execute("SELECT 1 FROM lan_approval WHERE run_id=?",(key,)).fetchone()):
            raise ValueError("Sprawdź plan, stan szpuli i przypisanie podajnika.")
        db.execute("INSERT INTO lan_approval VALUES(?,?,?,?)",(key,*expected))
    db.execute("UPDATE runs SET revision=revision+1 WHERE id=?",(key,))


def apply_approval(db,key,report):
    chosen=db.execute("SELECT reel,version,mass FROM lan_approval WHERE run_id=?",(key,)).fetchone()
    if not chosen:
        return
    run=db.execute("SELECT * FROM runs WHERE id=?",(key,)).fetchone()
    choice=approval_candidate(db,run)
    valid=choice and tuple(choice)[1:]==tuple(chosen)
    if valid:
        slot=choice["slot"]
        valid=(not report.get("active") or report["active"]==slot) and resolve_mount(db,key,slot,report)==(chosen["reel"],None)
    if valid and run["phase"] in ACTIVE:
        return
    db.execute("DELETE FROM lan_approval WHERE run_id=?",(key,))
    if not valid or run["phase"]!="FINISH" or run["layer"]!=run["layers"]:
        return
    from inventory import record_job
    station=db.execute("SELECT label FROM run_stations WHERE run_id=?",(key,)).fetchone()
    record_job(db,dict(run=key,runRevision=run["revision"],id=chosen["reel"],version=chosen["version"],
                       grams=chosen["mass"]/100,title=run["title"] or "LAN",printer=station[0] if station else "LAN",
                       note="Plan FTPS zatwierdzony przed zakończeniem. Masa według slicera."),energy_known=False)


def observe(db,device,report):
    task=report.get("task")
    phase=report.get("state")
    if not task or phase not in ACTIVE+FINAL:
        return
    from cloud import migrated_job
    key=identity(device,str(task))
    layer=report.get("layer_num",0)
    layers=report.get("total_layer_num",0)
    percent=report.get("mc_percent",0)
    title=report.get("name","").strip()[:80]
    slot=report.get("active","")
    with db:
        db.execute("BEGIN IMMEDIATE")
        station=stations.check_device(db,device)
        row=db.execute("SELECT * FROM runs WHERE identity=?",(key,)).fetchone()
        # Legacy Cloud IDs survive migration separately from device-specific IDs.
        # A replay can also match an unfinished run saved by an earlier V2 build.
        prior=migrated_job(db,task)
        if prior is not None:
            if row and row["job_id"] is None and row["phase"]!="MIGRATED":
                db.execute("UPDATE runs SET phase='MIGRATED',revision=revision+1 WHERE id=?",(row["id"],))
            return
        if row is None:
            if phase in FINAL or db.execute("SELECT 1 FROM jobs WHERE request_id=?",("lan-"+key,)).fetchone():
                return
            db.execute("""INSERT INTO runs(identity,title,phase,layer,layers,percent)
                       VALUES(?,?,?,?,?,?)""",(key,title,phase,layer,layers,percent))
            row=db.execute("SELECT * FROM runs WHERE identity=?",(key,)).fetchone()
            if station:
                db.execute("INSERT INTO run_stations VALUES(?,?)",(row["id"],station["label"]))
        if row["finished"] or row["job_id"]:
            return
        if layer and layer<row["layer"] and phase not in FINAL:
            return
        if phase in FINAL:
            # Final packets often clear tray_now and reset the layer counter.
            db.execute("""UPDATE runs SET finished=strftime('%Y-%m-%d %H:%M:%f','now'),
                       measurement=(SELECT COALESCE(MAX(id),0) FROM measurements)
                       WHERE id=?""",(row["id"],))
        changed=False
        if phase in ACTIVE and layer and re.fullmatch(r"[A-D][1-4]|EXT",slot):
            remember_tray(db,row["id"],slot,report)
            rid,issue=resolve_mount(db,row["id"],slot,report)
            previous=db.execute("""SELECT e.slot,e.reel_id,i.issue FROM feed_events e
                                LEFT JOIN feed_issues i ON i.event=e.id WHERE run_id=?
                                ORDER BY e.id DESC LIMIT 1""",(row["id"],)).fetchone()
            if previous is None or tuple(previous)!=(slot,rid,issue):
                event=db.execute("INSERT INTO feed_events(run_id,layer,slot,reel_id) VALUES(?,?,?,?)",
                                 (row["id"],layer,slot,rid)).lastrowid
                if issue:
                    db.execute("INSERT INTO feed_issues VALUES(?,?)",(event,issue))
                changed=True
        remember_cloud(db,row['id'],report.get('cloudPlan'))
        changed=keep_plan(db,row['id'],report,layers or row['layers']) or changed
        values=(row["title"] or title,phase,max(layer,row["layer"]),layers or row["layers"],
                max(percent,row["percent"]))
        if changed or values!=tuple(row[k] for k in ("title","phase","layer","layers","percent")):
            db.execute("""UPDATE runs SET title=?,phase=?,layer=?,layers=?,percent=?,
                       revision=revision+1 WHERE id=?""",(*values,row["id"]))
        apply_approval(db,row["id"],report)


def unconfirmed(db):
    if db.execute("SELECT 1 FROM lan_inflight LIMIT 1").fetchone():
        return "Brak potwierdzenia zakończenia druku LAN. Połącz ponownie tę samą drukarkę i poczekaj na jej stan."


class Recorder:
    def __init__(self,path,device):
        self.path=path
        self.device=device
        self.error=False
        self.fingerprint=sha256(device.encode()).hexdigest()
        self.last_open=None

    def forecast(self,task,device,plan,readings,*,binding=None):
        """Read-only, local display. Never infer the loaded reel from matching colors."""
        from inventory import connect
        slot=plan.get("slot")
        from_studio=plan.get("studio") is True
        if not slot or not (from_studio or plan.get("material")) or self.error or device!=bytes.fromhex(self.fingerprint):
            return
        if slot!=readings.get("active"):
            return dict(reason="slot")
        with closing(connect(self.path)) as db:
            db.execute("BEGIN")
            if from_studio and not db.execute("SELECT 1 FROM studio_inbox LIMIT 1").fetchone():
                return
            row=db.execute("""SELECT u.id,e.reel_id,e.layer,r.grams,r.material,r.color,t.digest FROM runs u
                JOIN feed_events e ON e.run_id=u.id JOIN reels r ON r.id=e.reel_id AND r.slot=e.slot
                LEFT JOIN reel_tags t ON t.reel_id=r.id
                WHERE u.identity=? AND e.slot=? AND u.job_id IS NULL AND u.finished IS NULL
                AND NOT EXISTS(SELECT 1 FROM run_plans WHERE run_id=u.id AND (skipped OR conflict))
                AND NOT EXISTS(SELECT 1 FROM local_skips WHERE run_id=u.id)
                AND NOT EXISTS(SELECT 1 FROM feed_issues WHERE event=e.id)
                AND NOT EXISTS(SELECT 1 FROM archive WHERE reel_id=r.id)
                AND NOT EXISTS(SELECT 1 FROM measurements m WHERE m.reel_id=r.id AND m.created>=u.started)
                AND (SELECT count(*) FROM feed_events WHERE run_id=u.id)=1""",
                (identity(self.device,task),slot)).fetchone()
            if not row or resolve_mount(db,row["id"],slot,readings)!=(row["reel_id"],None):
                return None if from_studio else dict(reason="verify")
            if from_studio:
                import studio
                seen=db.execute("SELECT material,conflict FROM local_trays WHERE run_id=? AND slot=?",
                                (row["id"],slot)).fetchone()
                if (row["layer"]!=1 or not seen or seen["conflict"]
                        or seen["material"]!=polymer(row["material"])):
                    return
                grams=studio.estimate(db,row["id"],row["material"],readings["total_layer_num"],plan["plate"])
                if not grams:
                    return
            else:
                grams=plan["grams"]
            if not from_studio and polymer(plan["material"])!=polymer(row["material"]):
                return dict(reason="material")
            if binding is not None:
                binding.update(material=polymer(row["material"]),color=row["color"].lstrip("#").upper(),tag=row["digest"])
            after=round(row["grams"]*100)-round(grams*100)
            forecast=dict(slot=slot,reel=row["reel_id"],before=row["grams"],after=after/100)
            if from_studio:
                forecast.update(studio=True,planned=grams)
            return forecast

    def __call__(self,report):
        phase=report.get("state")
        if phase is None and report.get("omitted") and report.get("task"):
            # An isolated event must not reopen a print or clear the restore guard.
            from inventory import connect
            try:
                with closing(connect(self.path)) as db, db:
                    db.execute("BEGIN IMMEDIATE")
                    run=db.execute("""SELECT id FROM runs WHERE identity=? AND phase IN ('RUNNING','PAUSE')
                                 AND finished IS NULL AND job_id IS NULL""",
                                   (identity(self.device,report["task"]),)).fetchone()
                    if run:
                        key=run["id"]
                        if db.execute("INSERT OR IGNORE INTO local_skips VALUES(?)",(key,)).rowcount:
                            db.execute("UPDATE run_plans SET skipped=1 WHERE run_id=?",(key,))
                            db.execute("DELETE FROM lan_approval WHERE run_id=?",(key,))
                            db.execute("UPDATE runs SET revision=revision+1 WHERE id=?",(key,))
            except (sqlite3.Error,ValueError):
                self.error=True
            return
        if phase not in ACTIVE+FINAL+("PREPARE","IDLE"):
            return
        opened=phase in ACTIVE+("PREPARE",)
        record=report.get("task") and phase in ACTIVE+FINAL
        if opened==self.last_open and not record:
            return
        from inventory import connect
        try:
            with closing(connect(self.path)) as db:
                # The guard covers prints without a stable ID as well. Write it
                # before the first event and remove only after a successful end.
                if opened and self.last_open is not True:
                    with db:
                        db.execute("INSERT OR IGNORE INTO lan_inflight VALUES(?)",(self.fingerprint,))
                if record:
                    observe(db,self.device,report)
                if not opened and self.last_open is not False:
                    with db:
                        db.execute("DELETE FROM lan_inflight WHERE device=?",(self.fingerprint,))
                self.last_open=opened
            self.error=False
        except (sqlite3.Error,ValueError):
            # Reconcile the marker on the next state, even if an event failed
            # after writing the marker but before the in-memory state changed.
            self.last_open=None
            self.error=True


def protected(db,run_id=None):
    # A phone can deliver an older observation after the final LAN packet.
    # Row order breaks ties for local updates in the same millisecond.
    result={}
    for key,rid in db.execute("""SELECT DISTINCT r.id,m.reel_id FROM runs r
                              JOIN measurements m ON m.id>r.measurement
                              AND julianday(m.created)>=julianday(r.finished)
                              WHERE r.job_id IS NULL AND r.phase!='MIGRATED' AND (? IS NULL OR r.id=?)
                              ORDER BY r.id,m.reel_id""",(run_id,run_id)):
        result.setdefault(key,[]).append(rid)
    return result


def pending(db):
    # A printer can start a job between the run and feed queries. Standalone
    # readers need the same consistent view as inventory.snapshot.
    if db.in_transaction:
        return _timeline(db)
    with db:
        db.execute("BEGIN")
        return _timeline(db)


def _timeline(db):
    runs={}
    labels=dict(db.execute("SELECT run_id,label FROM run_stations"))
    for row in db.execute("""SELECT id,title,phase,layer,layers,percent,started,finished,revision
                            FROM runs WHERE job_id IS NULL AND phase!='MIGRATED' ORDER BY id DESC"""):
        runs[row["id"]]=dict(row,events=[],protected=[])
        if row["id"] in labels:
            runs[row["id"]]["printer"]=labels[row["id"]]
    for row in db.execute("SELECT * FROM run_plans JOIN runs ON runs.id=run_plans.run_id WHERE job_id IS NULL"):
        if row["run_id"] in runs:
            runs[row["run_id"]]["platePlan"]=describe_plan(row)
    for (key,) in db.execute("SELECT run_id FROM lan_approval"):
        if key in runs:
            runs[key]["approved"]=True
    for run_id,ids in protected(db).items():
        runs[run_id]["protected"]=ids
    for row in db.execute("""SELECT e.run_id,e.layer,e.slot,e.reel_id,i.issue FROM feed_events e
                            LEFT JOIN feed_issues i ON i.event=e.id
                            JOIN runs r ON r.id=e.run_id WHERE r.job_id IS NULL AND r.phase!='MIGRATED' ORDER BY e.id"""):
        event=dict(row)
        if not event["issue"]:
            del event["issue"]
        runs[row["run_id"]]["events"].append(event)
    from studio import proposals
    proposals(db,runs)
    return list(runs.values())


def settlement(db,data):
    from inventory import number
    run=db.execute("SELECT * FROM runs WHERE id=?",(number(data,"run"),)).fetchone()
    if run and run["phase"]=="MIGRATED":
        raise ValueError("To zadanie jest już w historii z 20.0.3.")
    if not run or not run["finished"] or run["revision"]!=number(data,"runRevision"):
        raise ValueError("Odśwież zakończone wydruki LAN.")
    return run
