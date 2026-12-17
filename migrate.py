"""Offline import of supported 20.0.3 export fields into a new V2 database."""
import argparse
import cloud
import maintenance
import workshop
from feeders import fingerprint, polymer
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
from decimal import Decimal
import json
import os
from pathlib import Path
import re
import sqlite3

from inventory import COST_FIELDS, save_cost_defaults, field, material_cost, annotate, change, connect, mass, number


def rows(data, key):
    records = data.get(key, [])
    if not isinstance(records, list) or not all(isinstance(r, dict) for r in records):
        raise ValueError(f"Niepoprawna sekcja {key}")
    return records


def identity(value):
    if type(value) is not int:
        raise ValueError("Identyfikator musi być liczbą całkowitą")
    return value


def reference(record, key):
    value = record.get(key)
    return None if value is None else identity(value)


def printer_profiles(data):
    profiles = {}
    for profile in rows(data, "printers_list"):
        key = identity(profile.get("id"))
        if key in profiles:
            raise ValueError("Powtórzony identyfikator drukarki")
        profiles[key] = profile
    current = data.get("printer_config")
    if isinstance(current, dict) and type(current.get("id")) is int:
        key = current["id"]
        profiles[key] = {**profiles.get(key, {}), **current}
    return profiles


def date(value):
    if not value:
        return None
    if not isinstance(value, str):
        raise ValueError("Niepoprawna data wydruku")
    try:
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
    except (ValueError, OverflowError):
        return None


SUCCESS=("completed","finished","success")
INCOMPLETE=("failed","cancelled","canceled","stopped","unfinished")


def breakdown(job,report):
    parts=rows(job,"slot_breakdown") if job.get("slot_breakdown") is not None else []
    if not parts and (job.get("spool_id") is not None or job.get("history_spool_id") is not None):
        report["single_spool"]+=1
        parts=[dict(job,grams=job.get("filament_grams"))]
    for part in parts:
        key=part.get("spool_id")
        historical=key is None
        if historical:
            key=part.get("history_spool_id")
        yield part,identity(key) if key is not None else None,historical


def conflicting_parts(job,parts,originals):
    """Check individual feeds. The first material of a multicolour job is not a recipe."""
    for part,key,_ in parts:
        if key not in originals:
            continue
        profiles=[part.get("filament_type")]
        if len(parts)==1:
            profiles.append(job.get("filament_type"))
        for profile in profiles:
            if profile in (None,""):
                continue
            if not isinstance(profile,str):
                return True
            if profile.strip() and polymer(profile)!=polymer(originals[key]["material"]):
                return True
    return False


def import_usage(db, job_id, job, parts, originals, reel_ids, labels, report):
    # The export already contains net inventory. Only record the breakdown.
    if not parts:
        report["summary_only"] += 1
        return
    amounts = {}
    prices = {}
    trusted = True
    protected=set()
    for part,key,historical in parts:
        if historical:
            protected.add(key)
        if key not in reel_ids or part.get("grams") is None:
            report["summary_only"] += 1
            return
        amounts[key] = amounts.get(key,0) + number(part,"grams",100,0,1000000000)
        source = part if part.get("cost_per_kg") is not None else originals[key]
        price = None if source.get("cost_per_kg") is None else number(source,"cost_per_kg",100)
        if price is None or (key in prices and prices[key]!=price):
            trusted = False
        prices[key] = price or 0
    if sum(amounts.values())!=number(job,"filament_grams",100,0,1000000000) or len(amounts)>100:
        report["summary_only"] += 1
        return
    cost = sum(material_cost(prices[k],amount/100) for k,amount in amounts.items())
    trusted = trusted and job.get("cost_pln") is not None and cost==number(job,"cost_pln",100)
    report["editable_jobs" if trusted else "readonly_jobs"] += 1
    finished = date(job.get("completed_at"))
    for key,amount in amounts.items():
        weighed = originals[key].get("last_weighed_at")
        measured = date(weighed)
        history_only = key in protected or not finished or (weighed not in ("",None) and
            (not measured or datetime.fromisoformat(measured)>=datetime.fromisoformat(finished)))
        rid = reel_ids[key]
        db.execute("INSERT INTO usage(job_id,reel_id,label,grams,price) VALUES(?,?,?,?,?)",
                   (job_id,rid,labels[key].split(" · ",1)[1],amount/100,prices[key]))
        db.execute("INSERT INTO imported_usage VALUES(?,?,?,?)",(job_id,rid,trusted,history_only))
        report["history_only_lines"] += int(history_only)


def reconcile(db,data,reel_ids):
    """Check individual amounts, so offsetting mistakes cannot cancel out."""
    source={r["id"]:r for section in ("spools","archived_spools") for r in rows(data,section)}
    archived={r["id"] for r in rows(data,"archived_spools")}
    actual={rid:(grams,price,inactive) for rid,grams,price,inactive in db.execute(
        """SELECT id,grams,price,EXISTS(SELECT 1 FROM archive WHERE reel_id=reels.id) FROM reels""")}
    if set(source)!=set(reel_ids) or set(actual)!=set(reel_ids.values()) or len(source)!=len(actual):
        raise ValueError("Niezgodna liczba szpul po imporcie.")
    totals=dict(active_g=0,archived_g=0,printed_g=0,material_pln=0,energy_pln=0,
                missing_material=0,missing_energy=0)
    for key,reel in source.items():
        grams,price,inactive=actual[reel_ids[key]]
        expected=reel.get("remaining_g")
        if expected is None:
            expected=Decimal(str(reel["label_weight"]))-Decimal(str(reel["weight_used"]))
        cost=reel.get("cost_per_kg")
        if (Decimal(str(grams))!=Decimal(str(expected))
                or price!=Decimal(str(cost if cost is not None else 0))*100
                or inactive!=bool(key in archived or reel.get("archived"))):
            raise ValueError(f"Niezgodna masa, cena lub archiwum szpuli {key}.")
        totals["archived_g" if inactive else "active_g"]+=round(grams*100)
    jobs={token:(grams,material,energy,failed) for token,grams,material,energy,failed in db.execute(
        "SELECT request_id,grams,material_cost,power_cost,failed FROM jobs")}
    for job in rows(data,"prints"):
        key=job["id"]
        result=None
        for prefix in ("legacy-", "legacy-created-", "legacy-conflict-", "legacy-created-conflict-"):
            result=jobs.pop(f"{prefix}{key}",None)
            if result is not None:
                break
        if result is None:
            raise ValueError(f"Brak wydruku {key} po imporcie.")
        grams,material,energy,failed=result
        if Decimal(str(grams))!=Decimal(str(job["filament_grams"])) or failed!=(job["status"] in INCOMPLETE):
            raise ValueError(f"Niezgodna masa lub wynik wydruku {key}.")
        totals["printed_g"]+=round(grams*100)
        power=job.get("energy_cost_pln")
        if power is None:
            power=job.get("energy_pln")
        for name,value,stored in (("material",job.get("cost_pln"),material),("energy",power,energy)):
            if (value is None)!=(stored is None) or (value is not None and Decimal(str(value))*100!=stored):
                raise ValueError(f"Niezgodny koszt wydruku {key}.")
            if stored is None:
                totals["missing_"+name]+=1
            else:
                totals[name+"_pln"]+=stored
    if jobs:
        raise ValueError("Nadmiarowe wydruki po imporcie.")
    return {k:v if k.startswith("missing_") else v/100 for k,v in totals.items()}


def build(db, data):
    sections = {"spools", "archived_spools", "prints", "maintenance_items", "maintenance_logs", "shopping_items"}
    if not isinstance(data, dict) or sections.isdisjoint(data):
        raise ValueError("Brak sekcji szpul, historii, zakupów lub serwisu")
    report = dict(with_plan=0,file_without_plan=0,below_plan=0,invalid_plan=0,
                  material_conflicts=0,creation_dates=0,dry_intervals=0,refills=0,reserves=0,skipped_settings=0,single_spool=0,summary_only=0,readonly_jobs=0,editable_jobs=0,history_only_lines=0,
                  derived_mass=0,drying=0,shopping=0,skipped_supply=0,active=0, archived=0, prints=0, slots=0, missing_price=0,
                  missing_cost=0, undated=0, missing_links=0, unknown_color=0,
                  unsupported_sections=len(set(data)-{"spools","archived_spools","prints","settings",
                      "maintenance_items","maintenance_logs","slots","printers_list","shopping_items","drying_logs","app_name","version","exported_at"}))
    slots = {}
    locked=set()
    for slot in rows(data, "slots"):
        if slot.get("spool_id") is None:
            continue
        key = identity(slot["spool_id"])
        title = slot.get("title","")
        if not isinstance(title,str) or not re.fullmatch(r"[A-D][1-4]|EXT",title):
            report["missing_links"] += 1
            continue
        if key in slots:
            raise ValueError("Szpula przypisana do wielu podajników")
        slots[key] = title
        if slot.get("manual_lock") in (True,1):
            locked.add(key)
    labels = {}
    originals = {}
    reel_ids = {}
    for section in ("spools", "archived_spools"):
        for reel in rows(data,section):
            key = identity(reel.get("id"))
            if key in labels:
                if section == "archived_spools" and originals[key] == reel and reel.get("archived"):
                    continue
                raise ValueError("Powtórzony identyfikator szpuli")
            originals[key] = reel
            inactive = section=="archived_spools" or bool(reel.get("archived"))
            color = str(reel.get("rgba","")).lstrip("#")
            if not re.fullmatch(r"[a-fA-F0-9]{6}([a-fA-F0-9]{2})?",color):
                color = "808080"
                report["unknown_color"] += 1
            brand = reel.get("brand") or f"Szpula {key}"
            parts = [brand, reel.get("subtype"), reel.get("color_name")]
            if any(part and not isinstance(part,str) for part in parts):
                raise ValueError("Nieprawidłowa nazwa szpuli")
            name = " · ".join(part for part in parts if part)
            price = reel.get("cost_per_kg")
            if price is None:
                report["missing_price"] += 1
            feed = None if inactive else slots.pop(key,None)
            payload = dict(name=name, material=reel.get("material"), color="#"+color[:6],
                           shelf=reel.get("storage_location") or "", slot=feed or "",
                           grams=reel.get("remaining_g"), price=0 if price is None else price,
                           tare=reel.get("core_weight",0))
            if payload["grams"] is None:
                label_mass = number(reel,"label_weight",100,0,1000000000)
                used = number(reel,"weight_used",100,0,label_mass)
                payload["grams"] = (label_mass-used)/100
                report["derived_mass"] += 1
            payload.update(subtype=reel.get("subtype") or "",nominal=reel.get("label_weight"),barcode=reel.get("ean_barcode") or "",
                           memo=reel.get("notes") or "",diameter=reel.get("diameter_mm"),
                           density=reel.get("density_g_cm3"),flow=reel.get("flow_ratio"),
                           pa=reel.get("pa_k"))
            payload["locked"]=bool(feed and key in locked)
            change(db,"add",payload)
            rid = db.execute("SELECT MAX(id) FROM reels").fetchone()[0]
            reel_ids[key] = rid
            labels[key] = f"SP-{rid} · {name} · {payload['material']}"
            if inactive:
                change(db,"archive",dict(id=rid,version=1))
            report["archived" if inactive else "active"] += 1
            report["slots"] += int(bool(feed))
    # String keys preserve offline IDs outside JavaScript's safe integer range.
    report["spool_ids"] = {str(old): new for old, new in reel_ids.items()}
    report["renumbered"] = sum(old != new for old, new in reel_ids.items())
    report["missing_links"] += len(slots)
    fingerprints={k:fingerprint(r.get("tag_uid")) for k,r in originals.items() if r.get("tag_uid")}
    counts=Counter(fingerprints.values())
    report.update(locked_slots=db.execute("SELECT COUNT(*) FROM feed_locks").fetchone()[0],
                  linked_tags=0,skipped_tags=0)
    report.update(weigh_dates=0,invalid_weigh_dates=0,cloud_ids=0,invalid_cloud_ids=0,repeated_cloud_ids=0)
    with db:
        settings=data.get("settings",{})
        if not isinstance(settings,dict):
            settings={}
            report["skipped_settings"]+=1
        dry_keys={"dry_days_"+key:key for key in workshop.INTERVALS}
        costs={"default_cost_per_kg":"price","energy_cost_per_kwh":"rate","printer_avg_watts":"watts"}
        report["skipped_settings"]+=len(set(settings)-{"material_reserves_g","low_spool_threshold_g"}-set(dry_keys)-set(costs))
        defaults=dict.fromkeys(COST_FIELDS)
        report["cost_defaults"]=0
        for key,dest in costs.items():
            if key not in settings:
                continue
            try:
                number(settings,key,*COST_FIELDS[dest])
                defaults[dest]=settings[key]
                report["cost_defaults"]+=1
            except ValueError:
                report["skipped_settings"]+=1
        if report["cost_defaults"]:
            save_cost_defaults(db,dict(defaults,revision=0))
        for key,category in dry_keys.items():
            if key in settings:
                try:
                    workshop.save_interval(db,dict(category=category,days=settings[key],version=0))
                    report["dry_intervals"]+=1
                except ValueError:
                    report["skipped_settings"]+=1
        reserves=settings.get("material_reserves_g",{})
        if not isinstance(reserves,dict):
            report["skipped_settings"]+=1
            reserves={}
        limits=[("material",name,grams) for name,grams in reserves.items()]
        if "low_spool_threshold_g" in settings:
            limits.append(("reel","",settings["low_spool_threshold_g"]))
        for scope,name,grams in limits:
            try:
                workshop.save_reserve(db,dict(scope=scope,material=name,grams=grams,version=0))
                report["reserves"]+=1
            except ValueError:
                report["skipped_settings"]+=1
        for key,r in originals.items():
            if r.get("is_refill") in (True,1):
                db.execute("INSERT INTO refill_reels VALUES(?)",(reel_ids[key],))
                report["refills"]+=1
            value=r.get("last_weighed_at")
            if value in ("",None):
                continue
            measured=date(value) if isinstance(value,str) else None
            if measured:
                db.execute("INSERT INTO legacy_weighings VALUES(?,?)",(reel_ids[key],measured))
                report["weigh_dates"]+=1
            else:
                # Import time is a conservative upper bound, not a measured date.
                db.execute("INSERT INTO weigh_guards VALUES(?,?)",
                           (reel_ids[key],datetime.now(timezone.utc).isoformat()))
                report["invalid_weigh_dates"]+=1
        for key,digest in fingerprints.items():
            if not digest or counts[digest]>1:
                report["skipped_tags"]+=1
                continue
            db.execute("INSERT INTO reel_tags VALUES(?,?)",(reel_ids[key],digest))
            report["linked_tags"]+=1
    printers = printer_profiles(data)
    seen = set()
    with db:
        for log in rows(data,"drying_logs"):
            key = reference(log, "spool_id")
            end = date(log.get("dried_at"))
            if key not in reel_ids or not end:
                report["skipped_supply"] += 1
                continue
            minutes = number(log,"duration_hours",60,1,10080)
            temp = number(log,"temp_c",10,1,3000)/10
            ended = int(datetime.fromisoformat(end).timestamp())
            db.execute("""INSERT INTO drying(reel_id,label,started,minutes,temperature,status,ended)
                       VALUES(?,?,?,?,?,'finished',?)""",
                       (reel_ids[key],labels[key].split(" · ",1)[1],ended-minutes*60,minutes,temp,ended))
            report["drying"] += 1
        for order in rows(data,"shopping_items"):
            source = reel_ids.get(reference(order, "source_spool_id"))
            if not source and (order.get("source_spool_id") is not None or not order.get("material")):
                report["skipped_supply"] += 1
                continue
            qty = number(order,"qty",1,1,1000)
            if "refill_qty" in order:
                refills=number(order,"refill_qty",1,0,qty)
            elif "spool_qty" in order:
                refills=qty-number(order,"spool_qty",1,0,qty)
            else:
                refills=qty if order.get("refill") is True else 0
            if "spool_qty" in order and number(order,"spool_qty",1,0,qty)+refills!=qty:
                raise ValueError("Liczba opakowań nie odpowiada sumie szpul i wkładów.")
            grams=mass(order,"label_weight",1) if order.get("label_weight") is not None else None
            if source:
                item=db.execute("SELECT name,material,color,price,tare FROM reels WHERE id=?",(source,)).fetchone()
            else:
                material=field(order,"material")
                name=field(order,"color_name",False) or material
                color=field(order,"rgba",False).lstrip("#")
                if not re.fullmatch(r"[a-fA-F0-9]{6}([a-fA-F0-9]{2})?",color):
                    color="808080"
                    report["unknown_color"]+=1
                item=(name,material,"#"+color[:6],None,None)
            added=db.execute("""INSERT INTO shopping(source,name,material,color,price,tare,grams,quantity,refill)
                              VALUES(?,?,?,?,?,?,?,?,?)""",(source,*item,grams,qty,refills==qty))
            workshop.order_details(db,added.lastrowid,qty,refills,field(order,"note",False,500))
            report["shopping"] += 1
        for job in rows(data,"prints"):
            key = identity(job.get("id"))
            if key in seen:
                raise ValueError("Powtórzony identyfikator wydruku")
            seen.add(key)
            status = job.get("status")
            if status not in SUCCESS+INCOMPLETE:
                raise ValueError("Nierozpoznany wynik wydruku")
            title = job.get("title")
            if not isinstance(title,str) or not title.strip():
                raise ValueError("Brak tytułu wydruku")
            created = date(job.get("completed_at"))
            token=f"legacy-{key}"
            if not created and isinstance(job.get("created_at"),str):
                created=date(job["created_at"])
                if created:
                    # Preserve provenance in the existing import namespace.
                    token=f"legacy-created-{key}"
                    report["creation_dates"]+=1
            report["undated"] += int(created is None)
            costs = []
            for value in (job.get("cost_pln"),job.get("energy_pln") if job.get("energy_cost_pln") is None else job["energy_cost_pln"]):
                costs.append(None if value is None else number({"cost":value},"cost",100))
            report["missing_cost"] += int(None in costs)
            references = []
            parts=list(breakdown(job,report))
            for _,source_id,_ in parts:
                label = labels.get(source_id)
                if not label:
                    report["missing_links"] += 1
                references.append(label or "Nieznana szpula")
            if conflicting_parts(job,parts,originals):
                # Net inventory already includes any original debits. A mismatched
                # feed makes the whole breakdown unsafe to replay or correct.
                report["material_conflicts"]+=1
                token=("legacy-created-conflict-" if token.startswith("legacy-created-") else "legacy-conflict-")+str(key)
                references=["Niezgodne materiały · sprawdź szpule"]
                parts=[]
            result = db.execute("""INSERT INTO jobs(created,title,reel,grams,material_cost,
                                power_cost,failed,request_id) VALUES(?,?,?,?,?,?,?,?)""",
                                (created,title,", ".join(dict.fromkeys(references)) or "Brak przypisania",
                                 mass(job,"filament_grams"),*costs,status not in SUCCESS,token))
            # A historical plan does not prove what a reel supplied. Preserve
            # evidence separately, never rebalance stock to match a projection.
            planned=None
            if job.get("planned_grams") not in (None,""):
                try:
                    planned=number(job,"planned_grams",100,0,1000000000) or None
                except ValueError:
                    report["invalid_plan"]+=1
            available=job.get("has_3mf")
            available=int(available) if type(available) is bool else None
            if planned or available is not None:
                db.execute("INSERT INTO imported_plans VALUES(?,?,?)",(result.lastrowid,planned,available))
            if planned:
                report["with_plan"]+=1
                if status in SUCCESS and planned-number(job,"filament_grams",100,0,1000000000)>2:
                    report["below_plan"]+=1
            elif available:
                report["file_without_plan"]+=1
            task_id=job.get("cloud_task_id")
            if task_id not in (None,""):
                digest=cloud.task_digest(task_id)
                if digest:
                    if cloud.migrated_job(db,task_id) is not None:
                        report["repeated_cloud_ids"]+=1
                    db.execute("INSERT INTO legacy_cloud VALUES(?,?)",(result.lastrowid,digest))
                    report["cloud_ids"]+=1
                else:
                    report["invalid_cloud_ids"]+=1
            mwh = None if job.get("energy_kwh") is None else number(job,"energy_kwh",1000000,0,10000000000)
            seconds = None if job.get("duration_seconds") is None else number(job,"duration_seconds")
            if mwh is not None or seconds is not None:
                db.execute("INSERT INTO energy(job_id,mwh,seconds) VALUES(?,?,?)",
                           (result.lastrowid,mwh,seconds))
            import_usage(db,result.lastrowid,job,parts,originals,reel_ids,labels,report)
            printer_id = reference(job, "printer_id")
            printer = printers.get(printer_id, {}).get("name")
            if printer_id is not None and not printer:
                report["missing_links"] += 1
            annotate(db,result.lastrowid,dict(note=job.get("notes") or "",
                     printer=printer or "",
                     favorite="on" if job.get("is_favorite") else ""),0)
            report["prints"] += 1
        report.update(maintenance.import_records(db,data,printers))
        report["verified"]=reconcile(db,data,reel_ids)
    return report


def migrate(source, target=None):
    data = json.loads(source.read_text(encoding="utf-8-sig"),parse_float=Decimal)
    with closing(connect(":memory:")) as db:
        report = build(db,data)
        if target is not None:
            fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(fd)
            try:
                with closing(sqlite3.connect(target)) as output:
                    db.backup(output)
                    from recovery import fingerprint
                    if fingerprint(output)!=fingerprint(db):
                        raise ValueError("Zapisana baza różni się od sprawdzonego importu.")
                    if output.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                        raise ValueError("Błąd integralności bazy")
            except BaseException:
                target.unlink(missing_ok=True)
                raise
        return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source",type=Path)
    parser.add_argument("--new-db",type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(migrate(args.source,args.new_db),indent=2))
    except FileExistsError:
        parser.error("Plik docelowy już istnieje")
    except (OSError,ValueError,TypeError,sqlite3.Error,RecursionError) as error:
        parser.error(str(error))
