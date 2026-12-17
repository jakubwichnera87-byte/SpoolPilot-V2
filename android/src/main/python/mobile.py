"""Private in-process API. The WebView never receives the database path."""
from contextlib import closing
import json
import sqlite3
import recovery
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
            if action=="/state":
                db.execute("BEGIN")
                return json.dumps(snapshot(db))
            if action[1:] not in (ACTIONS | maintenance.ACTIONS) and action not in ("/add","/edit","/archive","/restore","/delete",
                              "/weigh","/job","/correct","/annotate"):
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
