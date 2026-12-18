"""A local, short-lived proposal from a slicer. Never modify a slicer's input."""
from contextlib import closing
from hashlib import sha256
from pathlib import Path
import re
import unicodedata

from slices import inspect_stream
from feeders import polymer


SCHEMA="""
CREATE TABLE IF NOT EXISTS studio_inbox(
  name_hash TEXT NOT NULL, content_hash TEXT NOT NULL, layers INTEGER NOT NULL,
  mass INTEGER NOT NULL, plate INTEGER NOT NULL, queued INTEGER NOT NULL,
  PRIMARY KEY(name_hash,content_hash,plate));
CREATE INDEX IF NOT EXISTS studio_recent ON studio_inbox(queued);
CREATE TABLE IF NOT EXISTS studio_materials(
  name_hash TEXT NOT NULL, content_hash TEXT NOT NULL, plate INTEGER NOT NULL,
  profile TEXT NOT NULL, PRIMARY KEY(name_hash,content_hash,plate),
  FOREIGN KEY(name_hash,content_hash,plate) REFERENCES studio_inbox ON DELETE CASCADE);
"""


def key(title):
    if not isinstance(title,str) or not title or not title.isprintable() or any(c in title for c in '\\/'):
        return None
    stem=re.sub(r'(?i)(?:\.gcode\.3mf|\.gcode|\.3mf)$','',title.strip()).strip()
    if not stem or len(stem)>=80 or re.fullmatch(r'(?i)(?:plate_?\d+|temp|untitled|output|print)',stem):
        return None
    return sha256(unicodedata.normalize("NFC",stem).casefold().encode()).hexdigest()


def profile(material):
    return sha256(polymer(material).encode()).hexdigest()


def submit(database,path,output=None,plate=None):
    from inventory import connect
    path=Path(path)
    if not path.is_file() or path.is_symlink():
        raise ValueError("Wybierz zwykły plik po cięciu.")
    name=key(re.split(r"[\\/]",output)[-1] if output else path.name)
    if not name:
        raise ValueError("Ustaw jednoznaczną nazwę zadania do 79 znaków.")
    with path.open("rb") as stream:
        summary=inspect_stream(stream,plate)
    if "plates" in summary:
        raise ValueError("Wskaż numer płyty za pomocą --plate.")
    layers=summary.get("layers")
    plate=summary.get("plate",0)
    grams=summary.get("grams")
    if (not layers or not 0<layers<=100000 or not grams or not .01<=grams<=100000
            or not 0<=plate<=9999):
        raise ValueError("Brak wiarygodnej masy, liczby warstw lub numeru płyty.")
    if sum(g>0 for g in summary["tools"])!=1 or summary["count"]:
        raise ValueError("Wczytaj plik w planerze i sprawdź podział na narzędzia.")
    tool=next(i for i,g in enumerate(summary["tools"]) if g>0)
    names=summary.get("materials",[])
    material=names[tool] if tool<len(names) else None
    with closing(connect(database)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM studio_inbox WHERE queued<CAST(strftime('%s','now') AS INTEGER)-21600 OR queued>CAST(strftime('%s','now') AS INTEGER)")
        db.execute("""INSERT OR REPLACE INTO studio_inbox VALUES(?,?,?,?,?,CAST(strftime('%s','now') AS INTEGER))""",
                   (name,summary["digest"],layers,round(grams*100),plate))
        if material:
            db.execute("INSERT OR REPLACE INTO studio_materials VALUES(?,?,?,?)",
                       (name,summary["digest"],plate,profile(material)))
        db.execute("""DELETE FROM studio_inbox WHERE rowid IN
            (SELECT rowid FROM studio_inbox ORDER BY queued DESC,rowid DESC LIMIT -1 OFFSET 128)""")
    return dict(grams=round(grams*100)/100,layers=layers,plate=plate or None)


def matches(db):
    # Hash only the final name. Never store the original path or the G-code.
    items={}
    for row in db.execute("SELECT * FROM studio_inbox WHERE queued BETWEEN CAST(strftime('%s','now') AS INTEGER)-21600 AND CAST(strftime('%s','now') AS INTEGER)"):
        items.setdefault((row["name_hash"],row["layers"]),[]).append(row)
    if not items:
        return
    # Disqualify repeated jobs, including an already settled print, if they
    # could use the same proposal. A re-slice may differ only in its toolpath.
    matched={}
    for row in db.execute("""SELECT id,title,layers,CAST(strftime('%s',started) AS INTEGER) AS start FROM runs
                          WHERE CAST(strftime('%s',started) AS INTEGER) BETWEEN CAST(strftime('%s','now') AS INTEGER)-21600 AND CAST(strftime('%s','now') AS INTEGER)"""):
        index=(key(row["title"]),row["layers"])
        choices=items.get(index,[])
        if len(choices)!=1 or choices[0]["queued"]>row["start"]:
            continue
        matched.setdefault(index,[]).append(row["id"])
    for index,ids in matched.items():
        if len(ids)==1:
            yield ids[0],items[index][0]


def tool_profile(db,item):
    row=db.execute("""SELECT profile FROM studio_materials WHERE name_hash=? AND content_hash=? AND plate=?""",
                   (item["name_hash"],item["content_hash"],item["plate"])).fetchone()
    return row[0] if row else None


def estimate(db,rid,material,layers,plate):
    """A forecast from a unique prior slice, without authority to debit stock."""
    item=next((entry for run,entry in matches(db) if run==rid),None)
    if not item or item["layers"]!=layers or tool_profile(db,item)!=profile(material):
        return
    if item["plate"] and item["plate"]!=plate:
        return
    if db.execute("SELECT 1 FROM run_plans WHERE run_id=?",(rid,)).fetchone():
        return
    previous=db.execute("SELECT mass,slot,material,conflict FROM local_cloud_checks WHERE run_id=?",(rid,)).fetchone()
    if previous:
        slot=db.execute("SELECT slot FROM feed_events WHERE run_id=? LIMIT 1",(rid,)).fetchone()
        if (previous["conflict"] or previous["mass"]!=item["mass"]
                or previous["material"] and previous["material"]!=polymer(material)
                or previous["slot"] and (not slot or previous["slot"]!=slot[0])):
            return
    return item["mass"]/100


def proposals(db,runs):
    for rid,item in matches(db):
        if rid not in runs:
            continue
        run=runs[rid]
        if "platePlan" in run or run["phase"]=="FAILED" or run["protected"]:
            continue
        events=run["events"]
        if len(events)!=1 or not events[0]["reel_id"] or events[0]["layer"]!=1 or events[0].get("issue"):
            continue
        if db.execute("SELECT 1 FROM local_skips WHERE run_id=?",(rid,)).fetchone():
            continue
        expected=tool_profile(db,item)
        if expected:
            reel=db.execute("SELECT material FROM reels WHERE id=?",(events[0]["reel_id"],)).fetchone()
            if not reel or profile(reel[0])!=expected:
                continue
        run["proposal"]=dict(grams=item["mass"]/100,plate=item["plate"] or None,layers=item["layers"])
