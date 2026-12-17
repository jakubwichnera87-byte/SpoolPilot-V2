"""Local service schedules. All counters and intervals use thousandths of an hour."""
import sqlite3

ACTIONS = {"equipment", "meter", "schedule", "service_done", "reschedule"}
TABLES = ("equipment", "schedules", "service_log")
SCHEMA = """
CREATE TABLE IF NOT EXISTS equipment(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE,
  meter INTEGER CHECK(meter BETWEEN 0 AND 1000000000),
  revision INTEGER NOT NULL DEFAULT 1 CHECK(revision>0));
CREATE TABLE IF NOT EXISTS schedules(
  id INTEGER PRIMARY KEY, machine INTEGER NOT NULL REFERENCES equipment(id),
  title TEXT NOT NULL, description TEXT NOT NULL,
  period INTEGER NOT NULL CHECK(period BETWEEN 1 AND 1000000000),
  baseline INTEGER NOT NULL CHECK(baseline BETWEEN 0 AND 1000000000),
  UNIQUE(machine,id));
CREATE TABLE IF NOT EXISTS service_log(
  id INTEGER PRIMARY KEY, machine INTEGER NOT NULL REFERENCES equipment(id),
  task INTEGER, title TEXT NOT NULL, performed TEXT DEFAULT CURRENT_TIMESTAMP,
  reading INTEGER NOT NULL CHECK(reading BETWEEN 0 AND 1000000000), notes TEXT NOT NULL,
  FOREIGN KEY(machine,task) REFERENCES schedules(machine,id));
"""


def hours(data, key, minimum=0):
    from inventory import number
    return number(data,key,1000,minimum,1000000000)


def status(meter, baseline, period):
    if meter is None or meter<baseline:
        return None, "unknown"
    elapsed=meter-baseline
    left=period-elapsed
    return left/1000, "due" if left<=0 else "soon" if elapsed*5>=period*4 else "ok"


def overview(db):
    machines={}
    for row in db.execute("SELECT * FROM equipment ORDER BY id"):
        machines[row["id"]]=dict(row,tasks=[],logs=[])
    for row in db.execute("SELECT * FROM schedules ORDER BY id"):
        machine=machines[row["machine"]]
        remaining,level=status(machine["meter"],row["baseline"],row["period"])
        machine["tasks"].append(dict(row,remaining=remaining,status=level,
                                     baseline=row["baseline"]/1000,period=row["period"]/1000))
    for row in db.execute("SELECT * FROM service_log ORDER BY julianday(performed) DESC,id DESC"):
        machines[row["machine"]]["logs"].append(dict(row,reading=row["reading"]/1000))
    for machine in machines.values():
        if machine["meter"] is not None:
            machine["meter"]/=1000
    return list(machines.values())


def record(db,action,data):
    from inventory import field, number
    if action=="equipment":
        try:
            db.execute("INSERT INTO equipment(name,meter) VALUES(?,?)",
                       (field(data,"name"),hours(data,"meter")))
        except sqlite3.IntegrityError:
            raise ValueError("Podaj inną nazwę drukarki.")
        return
    machine=number(data,"machine")
    row=db.execute("SELECT * FROM equipment WHERE id=? AND revision=?",
                   (machine,number(data,"revision"))).fetchone()
    if not row:
        raise ValueError("Dane serwisowe zmieniły się. Odśwież widok.")
    meter=row["meter"]
    if action=="meter":
        reading=hours(data,"meter")
        last=db.execute("""SELECT MAX(h) FROM (
            SELECT baseline h FROM schedules WHERE machine=?
            UNION ALL SELECT reading FROM service_log WHERE machine=?)""",(machine,machine)).fetchone()[0]
        if reading<max(meter or 0,last or 0):
            raise ValueError("Licznik jest niższy od poprzedniego odczytu lub wpisu serwisowego.")
        meter=reading
    elif action=="schedule":
        if meter is None:
            raise ValueError("Najpierw podaj odczyt licznika.")
        baseline=hours(data,"baseline")
        if baseline>meter:
            raise ValueError("Ostatni serwis przekracza bieżący odczyt.")
        db.execute("""INSERT INTO schedules(machine,title,description,period,baseline)
                   VALUES(?,?,?,?,?)""",(machine,field(data,"title"),field(data,"description",False,500),
                                        hours(data,"period",1),baseline))
    else:
        task=db.execute("SELECT * FROM schedules WHERE id=? AND machine=?",
                        (number(data,"task"),machine)).fetchone()
        if not task:
            raise ValueError("Sprawdź drukarkę i zadanie.")
        if action=="reschedule":
            db.execute("UPDATE schedules SET period=? WHERE id=?",
                       (hours(data,"period",1),task["id"]))
        elif action=="service_done":
            if meter is None or meter<task["baseline"]:
                raise ValueError("Sprawdź licznik drukarki.")
            db.execute("""INSERT INTO service_log(machine,task,title,reading,notes)
                       VALUES(?,?,?,?,?)""",(machine,task["id"],task["title"],meter,field(data,"notes",False,1000)))
            db.execute("UPDATE schedules SET baseline=? WHERE id=?",(meter,task["id"]))
        else:
            raise ValueError("Nieznana czynność.")
    db.execute("UPDATE equipment SET meter=?,revision=revision+1 WHERE id=?",(meter,machine))


def import_records(db,data):
    from migrate import rows,identity,date
    from inventory import field
    items=rows(data,"maintenance_items")
    logs=rows(data,"maintenance_logs")
    sources={p["id"]:p for p in rows(data,"printers_list") if type(p.get("id")) is int}
    config=data.get("printer_config")
    if isinstance(config,dict) and type(config.get("id")) is int:
        sources[config["id"]]={**sources.get(config["id"],{}),**config}
    devices={}
    tasks={}
    readings={}
    for item in items+logs:
        key=identity(item.get("printer_id"))
        if key not in devices:
            source=sources.get(key,{})
            name=field(source,"name",False) or f"Drukarka {key}"
            if db.execute("SELECT 1 FROM equipment WHERE name=?",(name,)).fetchone():
                name=f"{name} · {key}"
            meter=hours(source,"total_print_hours") if source.get("total_print_hours") is not None else None
            devices[key]=db.execute("INSERT INTO equipment(name,meter) VALUES(?,?)",(name,meter)).lastrowid
        if item.get("current_hours") is not None:
            readings.setdefault(key,set()).add(hours(item,"current_hours"))
    for key,values in readings.items():
        if len(values)==1:
            db.execute("UPDATE equipment SET meter=? WHERE id=? AND meter IS NULL",
                       (next(iter(values)),devices[key]))
    for item in items:
        machine=devices[item["printer_id"]]
        key=(machine,identity(item.get("id")))
        if key in tasks:
            raise ValueError("Powtórzone zadanie serwisowe")
        task=db.execute("""INSERT INTO schedules(machine,title,description,period,baseline)
                           VALUES(?,?,?,?,?)""",(machine,field(item,"name"),
                           field(item,"description",False,500) if item.get("description") else "",
                           hours(item,"interval_hours",1),hours(item,"last_performed_hours")))
        tasks[key]=task.lastrowid
    detached=0
    for log in logs:
        machine=devices[log["printer_id"]]
        task=tasks.get((machine,log.get("maintenance_item_id")))
        detached+=int(task is None)
        db.execute("""INSERT INTO service_log(machine,task,title,performed,reading,notes)
                   VALUES(?,?,?,?,?,?)""",(machine,task,field(log,"item_name"),date(log.get("performed_at")),
                   hours(log,"hours_at_maintenance"),field(log,"notes",False,1000) if log.get("notes") else ""))
    return dict(service_tasks=len(items),service_logs=len(logs),detached_logs=detached,
                unknown_meters=db.execute("SELECT COUNT(*) FROM equipment WHERE meter IS NULL").fetchone()[0])
