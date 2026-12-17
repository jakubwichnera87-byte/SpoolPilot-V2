"""Consolidate two local entries for a single physical reel."""
import sqlite3
import capture

from inventory import get_reel, number, snapshot, store_details, weigh


def review(db, data, apply, monitor=None):
    from recovery import fingerprint, proof, encode
    if not isinstance(data,dict) or not all(isinstance(data.get(k),dict) for k in ("keep","duplicate")):
        raise ValueError("Wybierz dwa wpisy tej samej szpuli.")
    try:
        with db:
            db.execute("BEGIN IMMEDIATE" if apply else "BEGIN")
            keep,other=(get_reel(db,data[k]) for k in ("keep","duplicate"))
            ids=keep["id"],other["id"]
            if ids[0]==ids[1]:
                raise ValueError("Wybierz dwa różne wpisy.")
            gross=number(data,"gross",100,0,2000000000)
            net=gross-round(keep["tare"]*100)
            if not 0<=net<=1000000000:
                raise ValueError("Sprawdź masę brutto oraz tarę zachowywanej szpuli.")
            reels={r["id"]:r for r in snapshot(db)["reels"]}
            a,b=(reels[i] for i in ids)
            validate(db,a,b)
            memo="\n".join(dict.fromkeys(x for x in (a["memo"],b["memo"]) if x))
            if len(memo)>1000:
                raise ValueError("Skróć notatki do 1000 znaków łącznie.")
            token=proof(encode(["combine",fingerprint(db),ids,gross]))
            report=dict(token=token,net=net/100,slot=a["slot"] or b["slot"],
                        tagged=a["tagged"] or b["tagged"],locked=a["locked"] or b["locked"],
                        jobs=db.execute("SELECT COUNT(*) FROM usage WHERE reel_id=?",ids[1:]).fetchone()[0],
                        applied=apply)
            if apply:
                if data.get("token")!=token or data.get("confirmed") is not True:
                    raise ValueError("Brak potwierdzenia lub zmiana danych. Powtórz podgląd.")
                transfer(db,a,b,memo)
                weigh(db,keep,data)
                if db.execute("PRAGMA foreign_key_check").fetchone():
                    raise ValueError("Nie udało się zachować powiązań szpuli.")
            if monitor is not None:
                with monitor.restore_window(token) as state:
                    if state["blocked"]:
                        raise ValueError(state["blocked"])
                    if apply:
                        db.commit()
            return report
    except sqlite3.IntegrityError as exc:
        raise ValueError("Konflikt danych. Wpisy pozostały oddzielne.") from exc


def validate(db,a,b):
    pending=capture.unconfirmed(db)
    if pending:
        raise ValueError(pending)
    ids=(a["id"],b["id"])
    if a.get("parked") or b.get("parked"):
        raise ValueError("Przed scaleniem zwolnij podajnik w drugiej drukarce.")
    if a["archived"] or b["archived"]:
        raise ValueError("Najpierw przywróć wpisy z archiwum.")
    if db.execute("SELECT 1 FROM runs WHERE finished IS NULL AND phase!='MIGRATED'").fetchone():
        raise ValueError("Poczekaj na zakończenie druku LAN.")
    if db.execute("SELECT 1 FROM drying WHERE reel_id IN (?,?) AND status='running'",ids).fetchone():
        raise ValueError("Najpierw zakończ suszenie szpuli.")
    for key,label in (("material","materiał"),("color","kolor"),("subtype","wariant"),
                      ("barcode","kod kreskowy"),("slot","podajnik")):
        if a[key] and b[key] and a[key].casefold()!=b[key].casefold():
            raise ValueError("Różne dane obu wpisów. Sprawdź "+label+".")
    if a["tagged"] and b["tagged"]:
        raise ValueError("Różne znaczniki RFID. Sprawdź fizyczne szpule.")
    if db.execute("SELECT count(*) FROM receipts WHERE reel_id IN (?,?)",ids).fetchone()[0]>1:
        raise ValueError("Wpisy mają osobne przyjęcia dostawy.")
    if db.execute("""SELECT 1 FROM usage WHERE reel_id IN (?,?)
                     GROUP BY job_id HAVING COUNT(*)>1""",ids).fetchone():
        raise ValueError("Obie szpule rozliczono w tym samym wydruku. Sprawdź historię.")


def transfer(db,a,b,memo):
    pair=a["id"],b["id"]
    # Move the usage key and its dependent imported accounting flags together.
    db.execute("PRAGMA defer_foreign_keys=ON")
    db.execute("UPDATE usage SET reel_id=?,revision=revision+1 WHERE reel_id=?",pair)
    for table in ("imported_usage","usage_basis","measurements","feed_events","drying","receipts","reel_tags"):
        db.execute(f"UPDATE {table} SET reel_id=? WHERE reel_id=?",pair)
    db.execute("UPDATE shopping SET source=?,version=version+1 WHERE source=?",pair)
    if b["locked"]:
        db.execute("INSERT OR IGNORE INTO feed_locks VALUES(?)",pair[:1])
    if not a["subtype"] and b["subtype"]:
        db.execute("UPDATE variants SET reel_id=? WHERE reel_id=?",pair)
    if b["guardUntil"]:
        from cloud import instant
        if not a["guardUntil"] or instant(b["guardUntil"],True)>instant(a["guardUntil"],True):
            db.execute("INSERT OR REPLACE INTO weigh_guards VALUES(?,?)",(pair[0],b["guardUntil"]))
    if b["legacyWeighed"]:
        from cloud import instant
        if not a["legacyWeighed"] or instant(b["legacyWeighed"],True)>instant(a["legacyWeighed"],True):
            db.execute("INSERT OR REPLACE INTO legacy_weighings VALUES(?,?)",(pair[0],b["legacyWeighed"]))
    store_details(db,pair[0],dict(memo=memo,barcode=a["barcode"] or b["barcode"]))
    if b["refill"]:
        db.execute("INSERT OR IGNORE INTO refill_reels VALUES(?)",pair[:1])
    db.execute("DELETE FROM reels WHERE id=?",pair[1:])
    db.execute("UPDATE reels SET slot=?,shelf=? WHERE id=?",
               (a["slot"] or b["slot"],a["shelf"] or b["shelf"],pair[0]))
