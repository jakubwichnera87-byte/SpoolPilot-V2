"""Private in-process API. The WebView never receives the database path."""
from contextlib import closing
import json
import sqlite3
import ipaddress
import re
import feeders
import lan
import printer_files
from capture import Recorder
from telemetry import Monitor
from threading import Lock
import recovery
import cloud
from workshop import ACTIONS
import maintenance

from inventory import connect, change, snapshot


_local_lock=Lock()


_printer_lock=Lock()
_monitor=Monitor()
_files=None
_disconnect=None
_recorder=None


def printer(path, body):
    """One local session per Android process. Never persist LAN credentials."""
    global _disconnect, _recorder, _files
    with _printer_lock:
        if not body:
            if _disconnect:
                _disconnect()
                _files.close()
                _files=None
                _disconnect=_recorder=None
            return ""
        if _disconnect:
            return "Najpierw rozłącz bieżącą sesję."
        try:
            if len(body)>16384:
                raise ValueError()
            data=json.loads(body)
            addr=ipaddress.IPv4Address(str(data["host"]))
            if not any(addr in ipaddress.IPv4Network(net) for net in
                       ("192.168.0.0/16","10.0.0.0/8","172.16.0.0/12","127.0.0.0/8")):
                raise ValueError()
            code,serial,pem=(data[k] for k in ("code","serial","pem"))
            if not re.fullmatch(r"[!-~]{4,64}",code) or not re.fullmatch(r"[a-zA-Z0-9]{5,40}",serial):
                raise ValueError()
            tls=lan.pem_tls(pem.strip())
            record=Recorder(path,serial)
            _disconnect=lan.start(_monitor,str(addr),serial,code,tls,on_report=record)
            _recorder=record
            _files=printer_files.PrinterFiles(str(addr),code,tls)
            return ""
        except (ValueError,TypeError,KeyError,AttributeError,OSError,RecursionError):
            return "Sprawdź lokalny adres IPv4, numer seryjny, kod i certyfikat PEM."


def files(body):
    return printer_files.request(_files,body)


def readings():
    return json.dumps(dict(_monitor.read(),captureError=bool(_recorder and _recorder.error)))


def widget():
    import time
    report=_monitor.read()
    values=report["values"]
    values.pop("name",None)
    timestamp=0 if report["age"] is None else int((time.time()-report["age"])*1000)
    return json.dumps(dict(status=report["status"],values=values,time=timestamp,lan=True))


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
            if action=="/cloud-preview":
                return json.dumps(cloud.preview(db,json.loads(body)))
            if action[1:] not in (ACTIONS | maintenance.ACTIONS) and action not in ("/cost-defaults","/add","/edit","/archive","/restore","/delete",
                              "/weigh","/job","/correct","/annotate","/link-usage"):
                raise ValueError("Nieznane działanie")
            data = json.loads(body)
            if not isinstance(data, dict):
                raise ValueError("Niepoprawne dane")
            change(db,action[1:],data)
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
