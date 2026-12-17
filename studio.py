"""A local, short-lived proposal from a slicer. Never modify a slicer's input."""
from contextlib import closing
from hashlib import sha256
from pathlib import Path
import re
import unicodedata

from slices import inspect_stream


SCHEMA="""
CREATE TABLE IF NOT EXISTS studio_inbox(
  name_hash TEXT NOT NULL, content_hash TEXT NOT NULL, layers INTEGER NOT NULL,
  mass INTEGER NOT NULL, plate INTEGER NOT NULL, queued INTEGER NOT NULL,
  PRIMARY KEY(name_hash,content_hash,plate));
CREATE INDEX IF NOT EXISTS studio_recent ON studio_inbox(queued);
"""


def key(title):
    if not isinstance(title,str) or not title or not title.isprintable() or any(c in title for c in '\\/'):
        return None
    stem=re.sub(r'(?i)(?:\.gcode\.3mf|\.gcode|\.3mf)$','',title.strip()).strip()
    if not stem or len(stem)>=80 or re.fullmatch(r'(?i)(?:plate_?\d+|temp|untitled|output|print)',stem):
        return None
    return sha256(unicodedata.normalize("NFC",stem).casefold().encode()).hexdigest()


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
    with closing(connect(database)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM studio_inbox WHERE queued<CAST(strftime('%s','now') AS INTEGER)-21600 OR queued>CAST(strftime('%s','now') AS INTEGER)")
        db.execute("""INSERT OR REPLACE INTO studio_inbox VALUES(?,?,?,?,?,CAST(strftime('%s','now') AS INTEGER))""",
                   (name,summary["digest"],layers,round(grams*100),plate))
        db.execute("""DELETE FROM studio_inbox WHERE rowid IN
            (SELECT rowid FROM studio_inbox ORDER BY queued DESC,rowid DESC LIMIT -1 OFFSET 128)""")
    return dict(grams=round(grams*100)/100,layers=layers,plate=plate or None)


def proposals(db,runs):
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
        if len(ids)!=1 or ids[0] not in runs:
            continue
        run=runs[ids[0]]
        if "platePlan" in run or run["phase"]=="FAILED" or run["protected"]:
            continue
        events=run["events"]
        if len(events)!=1 or not events[0]["reel_id"] or events[0]["layer"]!=1 or events[0].get("issue"):
            continue
        item=items[index][0]
        run["proposal"]=dict(grams=item["mass"]/100,plate=item["plate"] or None,layers=item["layers"])
