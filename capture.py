"""Restart-safe LAN observations. Only an explicit settlement changes inventory."""
from contextlib import closing
from hashlib import sha256
import re
import sqlite3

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
CREATE TABLE IF NOT EXISTS feed_events(
  id INTEGER PRIMARY KEY, run_id INTEGER NOT NULL REFERENCES runs(id),
  layer INTEGER NOT NULL, slot TEXT NOT NULL, reel_id INTEGER,
  created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE INDEX IF NOT EXISTS feed_history ON feed_events(run_id,id);
"""
ACTIVE=("RUNNING","PAUSE")
FINAL=("FINISH","FAILED")


def identity(device,task):
    return sha256((device+"\0"+task).encode()).hexdigest()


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
            mounted=db.execute("SELECT id FROM reels WHERE slot=?",(slot,)).fetchone()
            rid=mounted[0] if mounted else None
            previous=db.execute("""SELECT slot,reel_id FROM feed_events WHERE run_id=?
                                ORDER BY id DESC LIMIT 1""",(row["id"],)).fetchone()
            if previous is None or tuple(previous)!=(slot,rid):
                db.execute("INSERT INTO feed_events(run_id,layer,slot,reel_id) VALUES(?,?,?,?)",
                           (row["id"],layer,slot,rid))
                changed=True
        values=(row["title"] or title,phase,max(layer,row["layer"]),layers or row["layers"],
                max(percent,row["percent"]))
        if changed or values!=tuple(row[k] for k in ("title","phase","layer","layers","percent")):
            db.execute("""UPDATE runs SET title=?,phase=?,layer=?,layers=?,percent=?,
                       revision=revision+1 WHERE id=?""",(*values,row["id"]))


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

    def __call__(self,report):
        phase=report.get("state")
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
        except (sqlite3.Error,UnicodeError):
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
    runs={}
    for row in db.execute("""SELECT id,title,phase,layer,layers,percent,started,finished,revision
                            FROM runs WHERE job_id IS NULL AND phase!='MIGRATED' ORDER BY id DESC"""):
        runs[row["id"]]=dict(row,events=[],protected=[])
    for run_id,ids in protected(db).items():
        runs[run_id]["protected"]=ids
    for row in db.execute("""SELECT e.run_id,e.layer,e.slot,e.reel_id FROM feed_events e
                            JOIN runs r ON r.id=e.run_id WHERE r.job_id IS NULL AND r.phase!='MIGRATED' ORDER BY e.id"""):
        runs[row["run_id"]]["events"].append(dict(row))
    return list(runs.values())


def settlement(db,data):
    from inventory import number
    run=db.execute("SELECT * FROM runs WHERE id=?",(number(data,"run"),)).fetchone()
    if run and run["phase"]=="MIGRATED":
        raise ValueError("To zadanie jest już w historii z 20.0.3.")
    if not run or not run["finished"] or run["revision"]!=number(data,"runRevision"):
        raise ValueError("Odśwież zakończone wydruki LAN.")
    return run
