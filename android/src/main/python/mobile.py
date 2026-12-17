"""Private in-process API. The WebView never receives the database path."""
from contextlib import closing
import json
import sqlite3
import recovery
import cloud
from workshop import ACTIONS
import maintenance

from inventory import connect, change, snapshot


def request(path, action, body):
    try:
        if action in ("/backup","/preview","/recover","/legacy-preview"):
            with closing(connect(path)) as db:
                return json.dumps(recovery.handle(db,action,body))
        if len(body)>16384:
            raise ValueError("Za duże zapytanie")
        with closing(connect(path)) as db:
            if action in ("/repair-preview","/repair-apply"):
                return json.dumps(recovery.handle(db,action,body))
            if action=="/state":
                db.execute("BEGIN")
                return json.dumps(snapshot(db))
            if action=="/cloud-preview":
                return json.dumps(cloud.parse(db,json.loads(body)))
            if action[1:] not in (ACTIONS | maintenance.ACTIONS) and action not in ("/add","/edit","/archive","/restore","/delete",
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
