"""Private in-process API. The WebView never receives the database path."""
from contextlib import closing
import json
from pathlib import Path
from capture import identity
if __package__:
    from . import phone
else:
    import phone
import sqlite3
import stations
import feeders
import lan
import printer_files
from telemetry import Monitor
from threading import Lock
import recovery
import cloud
from workshop import ACTIONS
import maintenance

from inventory import connect, change, snapshot


_local_lock=Lock()


_monitor=Monitor()
_files=None
_disconnect=None
_recorder=None


class Outcomes:
    """In-memory transitions only. Never export printer or job identifiers."""
    def __init__(self):
        from collections import deque
        self.lock=Lock()
        self.finished=deque(maxlen=128)
        self.clear()

    def clear(self):
        with self.lock:
            self.enabled=False
            self.pending=("",None)
            self.active=None
            self.finished.clear()

    def enable(self,value):
        with self.lock:
            self.enabled=bool(value)
            self.pending=("",None)

    def __call__(self,report):
        state,task=report.get("state"),report.get("task")
        with self.lock:
            if state in ("PREPARE","IDLE"):
                self.active=None
            elif state in ("RUNNING","PAUSE"):
                self.active=task
            elif state in ("FINISH","FAILED"):
                if self.enabled and task and self.active==task and task not in self.finished:
                    self.finished.append(task)
                    self.pending=(state,task)
                self.active=None

    def take(self):
        return self.take_event()[0]

    def take_event(self):
        with self.lock:
            result=self.pending
            self.pending=("",None)
            return result


_outcomes=Outcomes()


def configure_alerts(enabled):
    _outcomes.enable(enabled)


def _paired_estimate(recorder,task):
    if recorder and task:
        return phone.finished_projection(Path(recorder.path).parent,identity(recorder.device,task))


def notification():
    # FINISH can be followed by IDLE before Android's ten-second polling tick.
    with _local_lock:
        state,task=_outcomes.take_event()
        estimate=_paired_estimate(_recorder,task) if state=="FINISH" else None
        return json.dumps(dict(state=state,forecast=estimate))


def printer(path, body):
    """One local session per Android process, optional device-protected LAN profile."""
    global _disconnect, _recorder, _files
    with _local_lock:
        if not body:
            if _disconnect:
                _disconnect()
                if _files: _files.close()
                _files=None
                _disconnect=_recorder=None
                _outcomes.clear()
            return ""
        if _disconnect:
            return "Najpierw rozłącz bieżącą sesję."
        try:
            if len(body)>16384:
                raise ValueError()
            data=json.loads(body)
            with closing(connect(path)) as db:
                if not isinstance(data,dict) or data.get("epoch","")!=recovery.epoch(db):
                    return "Odśwież ustawienia drukarki."
                settings=lan.settings(path,db,data)
                if settings is not None:
                    return json.dumps(settings)
                _disconnect,_recorder,_files=lan.session(_monitor,path,db,data,_outcomes)
            return ""
        except (ValueError,TypeError,KeyError,AttributeError,OSError,RecursionError,sqlite3.Error):
            return "Sprawdź aktywny profil, dane drukarki i połączenie z siecią."



def files(body):
    return printer_files.request(_files,body)


def live_report(background=False):
    current=_recorder
    report=lan.local_readings(_monitor,current)
    values=report["values"]
    phase=values.get("state")
    if current and phase in ("RUNNING","PAUSE","FINISH"):
        sample=_monitor.read(private=True)
        task=sample["values"].get("task")
        if task and sample["time"]==report["time"] and sample["values"].get("state")==phase:
            folder=Path(current.path).parent
            expected=identity(current.device,task)
            if phase=="FINISH":
                forecast=phone.finished_projection(folder,expected)
                if forecast:
                    values["forecast"]=dict(forecast,cached=True)
            elif not sample["values"].get("omitted"):
                if background:
                    phone.request_plan(folder,expected)
                elif cached:=phone.saved_plan(folder,expected,values.get("active"),sample["values"].get("cloudPlan")):
                    values["pairedPlan"]=cached
    return report


def readings(path=None):
    import printer_profile
    return json.dumps(dict(live_report(),captureError=bool(_recorder and _recorder.error),
                       saved=bool(path and printer_profile.location(path).is_file()),saveError=getattr(_monitor,"save_error",False)))


def widget():
    report=live_report(background=True)
    values=report["values"]
    values.pop("name",None)
    return json.dumps(dict(status=report["status"],values=values,time=report["time"],
                           etaMs=report["etaMs"],lan=report["source"]=="lan",cloud=report["source"]=="cloud"))


def request(path, action, body, epoch="",ticket=None):
    try:
        with _local_lock, closing(connect(path)) as db:
            if action!="/state" and epoch!=recovery.epoch(db):
                raise ValueError("Baza została zastąpiona. Odśwież stronę.")
            if action in ("/backup","/preview","/recover","/legacy-preview","/replace"):
                if len(body)>2*recovery.LIMIT+1024:
                    raise ValueError("Za duże zapytanie")
                if action=="/replace":
                    data=json.loads(body)
                    ticket=data.get("ticket") if isinstance(data,dict) else None
                return json.dumps(recovery.handle(db,action,body,_monitor,ticket))
            if len(body)>16384:
                raise ValueError("Za duże zapytanie")
            if action in ("/combine-preview","/combine-apply","/repair-preview","/repair-apply"):
                return json.dumps(recovery.handle(db,action,body,_monitor))
            if action=="/state":
                db.execute("BEGIN")
                return json.dumps(dict(snapshot(db),epoch=recovery.epoch(db)))
            if action in ("/ams-preview","/ams-apply"):
                data=json.loads(body)
                if not isinstance(data,dict):
                    raise ValueError("Niepoprawne dane")
                return json.dumps(feeders.sync(db,_monitor,data if action=="/ams-apply" else None))
            if action=="/station":
                return json.dumps(stations.configure(db,json.loads(body),_monitor))
            if action=="/cloud-preview":
                return json.dumps(cloud.preview(db,json.loads(body),_monitor))
            if action[1:] not in (ACTIONS | maintenance.ACTIONS) and action not in ("/cost-defaults","/add","/edit","/archive","/restore","/delete",
                              "/depleted","/weigh","/approve-run","/job","/correct","/annotate","/link-usage"):
                raise ValueError("Nieznane działanie")
            data = json.loads(body)
            if not isinstance(data, dict):
                raise ValueError("Niepoprawne dane")
            change(db,action[1:],data,monitor=_monitor)
            return '{"ok":true}'
    except (ValueError,RecursionError) as error:
        return json.dumps({"error":str(error)})
    except sqlite3.Error:
        return json.dumps({"error":"Nie udało się otworzyć lub zapisać bazy."})


def read_model(path, plate,target=1):
    """Only native code supplies the private cache file path."""
    from slices import inspect_stream
    try:
        with open(path,"rb") as stream:
            data=inspect_stream(stream,None if plate<0 else plate,target)
        return json.dumps(data,separators=(",",":"))
    except (OSError,ValueError,OverflowError,RecursionError) as error:
        return json.dumps(dict(error=str(error) if isinstance(error,ValueError)
                               else "Nie udało się odczytać pliku."))
