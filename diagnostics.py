"""A single local stdio tool. Report counts only, never raw database rows."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
import time

VERSIONS=("2025-11-25","2025-06-18","2025-03-26","2024-11-05")
LIMIT=64*1024
TOOL={
    "name":"spoolpilot_diagnostics",
    "description":"Inspect aggregate SpoolPilot V2 inventory and print accounting issues on this computer.",
    "inputSchema":{"type":"object","properties":{},"additionalProperties":False},
    "annotations":{"readOnlyHint":True,"destructiveHint":False,"idempotentHint":True,"openWorldHint":False},
}


def report(database):
    """The database is configured by the host. A tool request cannot change it."""
    try:
        path=Path(database).resolve(strict=True)
        if not path.is_file():
            return {"status":"unavailable"}
        # Do not call inventory.connect here. It can upgrade the schema.
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=.5)) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            deadline=time.monotonic()+2
            db.set_progress_handler(lambda:time.monotonic()>deadline,10000)
            db.execute("BEGIN")
            def count(query):
                return db.execute("SELECT COUNT(*) FROM "+query).fetchone()[0]
            return dict(status="ok",schema=1,
                activeReels=count("reels WHERE id NOT IN (SELECT reel_id FROM archive)"),
                prints=count("jobs"),
                failed=count("jobs WHERE failed=1"),
                missingUsage=count("jobs j WHERE j.grams>0 AND NOT EXISTS(SELECT 1 FROM usage u WHERE u.job_id=j.id)"),
                massMismatch=count("""jobs j JOIN (SELECT job_id,sum(round(grams*100)) AS total FROM usage GROUP BY job_id) u
                                      ON j.id=u.job_id WHERE round(j.grams*100)!=u.total"""),
                openRuns=count("runs WHERE finished IS NULL AND phase!='MIGRATED'"),
                pendingReview=count("runs WHERE finished IS NOT NULL AND job_id IS NULL AND phase!='MIGRATED'"),
                unconfirmedPrinters=count("lan_inflight"),
                savedPlatePlans=count("run_plans"),
                planConflicts=count("run_plans WHERE conflict=1"),
                skippedPlans=count("run_plans WHERE skipped=1"),
                feederConflicts=count("feed_issues"),
                materialConflicts=count("feed_issues WHERE issue='material'"),
                unassignedFeedEvents=count("feed_events WHERE reel_id IS NULL"))
    except (OSError,ValueError,RuntimeError,sqlite3.Error):
        return {"status":"unavailable"}


def serve(database,source=None,sink=None):
    """One bounded JSON-RPC message per line. No HTTP, files API or execution tools."""
    source=source or sys.stdin.buffer
    sink=sink or sys.stdout.buffer
    started=ready=False

    def send(key,result=None,code=None,message=None):
        value={"jsonrpc":"2.0","id":key}
        if code is None:
            value["result"]=result
        else:
            value["error"]=dict(code=code,message=message)
        sink.write((json.dumps(value,separators=(",",":"))+"\n").encode())
        sink.flush()

    while line:=source.readline(LIMIT+1):
        if len(line)>LIMIT:
            while line and not line.endswith(b"\n"):
                line=source.readline(LIMIT+1)
            send(None,code=-32600,message="Request too large")
            continue
        try:
            request=json.loads(line.decode("utf-8"))
        except (ValueError,RecursionError):
            send(None,code=-32700,message="Parse error")
            continue
        if not isinstance(request,dict) or request.get("jsonrpc")!="2.0" or not isinstance(request.get("method"),str):
            send(None,code=-32600,message="Invalid request")
            continue
        method=request["method"]
        if "id" not in request:
            if started and method=="notifications/initialized":
                ready=True
            continue
        key=request["id"]
        params=request.get("params",{})
        if type(key) not in (int,str):
            send(None,code=-32600,message="Invalid request id")
        elif not isinstance(params,dict):
            send(key,code=-32602,message="Invalid parameters")
        elif method=="ping":
            send(key,{})
        elif method=="initialize" and not started:
            version=params.get("protocolVersion")
            if not isinstance(version,str):
                send(key,code=-32602,message="Missing protocol version")
                continue
            started=True
            send(key,dict(protocolVersion=version if version in VERSIONS else VERSIONS[0],
                          capabilities=dict(tools={}),serverInfo=dict(name="spoolpilot-v2",version="0.1.0")))
        elif not ready:
            send(key,code=-32600,message="Initialize first")
        elif method=="tools/list":
            send(key,dict(tools=[TOOL]))
        elif method=="tools/call":
            if params.get("name")!=TOOL["name"] or params.get("arguments",{})!={} or set(params)-{"name","arguments","_meta"}:
                send(key,code=-32602,message="Expected the diagnostic tool with no arguments")
                continue
            data=report(database)
            send(key,dict(content=[dict(type="text",text=json.dumps(data))],isError=data["status"]!="ok"))
        else:
            send(key,code=-32601,message="Method not found")
