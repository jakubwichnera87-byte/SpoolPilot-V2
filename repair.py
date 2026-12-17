"""Review and reduce excess debits for one spool in a single transaction."""
from hashlib import sha256
import json

from inventory import correct_job, get_reel, number

# Only these tables affect the proposed corrections. Live telemetry and
# unrelated workshop timers can keep updating while the user checks a backup.
TABLES=("reels","archive","jobs","usage","measurements","imported_usage","legacy_weighings")


def fingerprint(db):
    digest=sha256()
    for table in TABLES:
        digest.update(table.encode())
        for row in db.execute(f"SELECT * FROM {table} ORDER BY rowid"):
            digest.update(json.dumps(list(row),allow_nan=False).encode())
    return digest.hexdigest()


def proposed(entry):
    base=number(entry,"base",100,1,1000000000)
    waste=number(entry,"waste",100,0,2500)
    extra=number(entry,"extra",100,0,5000)
    # Half-even rounding at ledger precision after adding the allowance.
    whole,rest=divmod(base*(10000+waste)+extra*10000,10000)
    return whole+int(rest>5000 or (rest==5000 and whole%2))


def review(db,data,apply=False):
    if not isinstance(data,dict):
        raise ValueError("Sprawdź dane naprawy")
    entries=data.get("entries")
    if not isinstance(entries,list) or not 1<=len(entries)<=100:
        raise ValueError("Wybierz od 1 do 100 wydruków")
    with db:
        db.execute("BEGIN IMMEDIATE")
        reel=get_reel(db,data)
        rid=reel["id"]
        if db.execute("SELECT 1 FROM archive WHERE reel_id=?",(rid,)).fetchone():
            raise ValueError("Przywróć szpulę z archiwum")
        if apply and data.get("backup")!=fingerprint(db):
            raise ValueError("Sprawdź aktualną kopię JSON V2 przed naprawą")
        measured=db.execute("SELECT created FROM measurements WHERE reel_id=? ORDER BY id DESC LIMIT 1",(rid,)).fetchone()
        if not measured:
            measured=db.execute("SELECT measured FROM legacy_weighings WHERE reel_id=?",(rid,)).fetchone()
        rows=[]
        seen=set()
        before=after=0
        stock=reel["grams"]
        db.execute("SAVEPOINT simulation")
        for entry in entries:
            if not isinstance(entry,dict):
                raise ValueError("Sprawdź wiersz naprawy")
            jid=number(entry,"job",minimum=1)
            if jid in seen:
                raise ValueError("Powtórzony wydruk")
            seen.add(jid)
            job=db.execute("SELECT * FROM jobs WHERE id=?",(jid,)).fetchone()
            original=db.execute("SELECT * FROM usage WHERE job_id=? ORDER BY reel_id",(jid,)).fetchall()
            target=next((r for r in original if r["reel_id"]==rid),None)
            if not job or not target or target["revision"]!=number(entry,"revision"):
                raise ValueError("Odśwież historię wydruków")
            old=round(target["grams"]*100)
            new=proposed(entry)
            if new>=old:
                raise ValueError(f"Wydruk #{jid} · naprawa wymaga masy mniejszej od zapisanej")
            usage=[dict(id=r["reel_id"],revision=r["revision"],grams=new/100 if r["reel_id"]==rid else r["grams"])
                   for r in original]
            correct_job(db,dict(id=jid,usage=usage))
            current=db.execute("SELECT grams FROM reels WHERE id=?",(rid,)).fetchone()[0]
            updated=db.execute("SELECT material_cost FROM jobs WHERE id=?",(jid,)).fetchone()[0]
            rows.append(dict(job=jid,title=job["title"],old=old/100,new=new/100,
                             restored=round(current-stock,2),costBefore=job["material_cost"],costAfter=updated))
            before+=old
            after+=new
            stock=current
        result=dict(rows=rows,measured=measured[0] if measured else None,
                    before=before/100,after=after/100,stockBefore=reel["grams"],stockAfter=stock)
        token=sha256(json.dumps([rid,reel["version"],entries,result],sort_keys=True).encode()).hexdigest()
        if apply:
            if data.get("preview")!=token:
                raise ValueError("Podgląd zmienił się. Sprawdź ponownie wartości")
        else:
            db.execute("ROLLBACK TO simulation")
        db.execute("RELEASE simulation")
        return dict(result,preview=token,applied=apply)
