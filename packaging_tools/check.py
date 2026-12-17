"""Exercise a freshly installed package twice with an isolated user database."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sqlite3
from contextlib import closing
import sys
import tarfile
import tempfile
from urllib.request import build_opener, ProxyHandler, Request

OUT = Path(__file__).resolve().parents[1]/"dist"
http = build_opener(ProxyHandler({}))


def request(url,path,data=None):
    req = Request(url+path,headers={"Origin":url,"Content-Type":"application/json"},
                  data=json.dumps(data).encode() if data is not None else None)
    with http.open(req,timeout=10) as response:
        return response.read()


def exercise(command,work):
    env = dict(os.environ,SPOOL_DB=str(work/"test.sqlite"))
    env.pop("SPOOL_HOST",None)
    gcode=work/"Slicer task.gcode"
    original=b"; total layer number: 40\n; filament used [g] = 18.4\n"
    gcode.write_bytes(original)
    result=subprocess.check_output([*command,gcode],env=env,cwd=work,timeout=40)
    assert json.loads(result)["grams"]==18.4 and gcode.read_bytes()==original
    print("Verified read-only slicer handoff")
    for first in (True,False):
        with subprocess.Popen([*command,"--port","0"],cwd=work,env=env,
                              stdout=subprocess.PIPE,text=True) as process:
            try:
                line = process.stdout.readline().strip()
                assert line.startswith("SpoolPilot V2 - http://127.0.0.1:"),line
                url = line.split()[-1]
                assert b"SpoolPilot V2" in request(url,"/")
                for path in ("/app.js","/repair.js","/cloud.js","/path.js","/reconcile.js","/ledger.mjs","/maintenance.js","/recovery.js","/workshop.js","/qr.mjs","/labels.js","/pairing.js","/live.js","/slices.js","/analysis.mjs","/planner.mjs","/style.css"):
                    assert request(url,path)
                if first:
                    assert not json.loads(request(url,"/state"))["reels"]
                    request(url,"/add",dict(name="Test",material="PLA",grams=620.15,
                                            color="#138cbc",price=66,tare=180))
                    request(url,"/add",dict(name="Duplicate",material="PLA",grams=1000,
                                            color="#138cbc",price=66,tare=180))
                    pair=dict(keep=dict(id=1,version=1),duplicate=dict(id=2,version=1),gross=800.15)
                    preview=json.loads(request(url,"/combine-preview",pair))
                    request(url,"/combine-apply",dict(pair,confirmed=True,token=preview["token"]))
                reels = json.loads(request(url,"/state"))["reels"]
                assert len(reels)==1 and reels[0]["grams"]==620.15
                diagnostic=json.loads(subprocess.check_output([*command,"--diagnostics"],env=env,cwd=work,timeout=40))
                assert diagnostic["status"]=="ok" and diagnostic["activeReels"]==1
                if first:
                    target=work/"verified backup.sqlite"
                    digest=subprocess.check_output([*command,"--snapshot",target],env=env,cwd=work,text=True,timeout=40)
                    assert digest.strip()==sha256(target.read_bytes()).hexdigest()
                    with closing(sqlite3.connect(target)) as backup:
                        assert backup.execute("SELECT grams FROM reels").fetchone()[0]==620.15
            finally:
                process.terminate()
                process.wait(timeout=15)


def install(package,work):
    app = work/"SpoolPilot-V2"
    if os.name=="nt":
        subprocess.run([package,"/VERYSILENT","/SUPPRESSMSGBOXES","/NORESTART","/NOICONS",
                        f"/DIR={app}"],check=True,timeout=90)
        return [app/"SpoolPilot-V2.exe"]
    with tarfile.open(package) as archive:
        archive.extractall(work,filter="data")
    return [sys.executable,"-S",app/"server.py"]


if __name__=="__main__":
    checksum,filename = (OUT/"SHA256SUMS.txt").read_text(encoding="ascii").split()
    package = OUT/filename
    assert sha256(package.read_bytes()).hexdigest()==checksum
    with tempfile.TemporaryDirectory(prefix="V2 test ") as temp:
        work = Path(temp)
        command = install(package,work)
        try:
            exercise(command,work)
            if os.name=="nt":
                launcher=command[0].parent/"SpoolPilotDesktop.exe"
                env=dict(os.environ,SPOOL_DB=str(work/"test.sqlite"))
                env.pop("SPOOL_HOST",None)
                subprocess.run([launcher,"--verify"],env=env,cwd=work,timeout=80,check=True)
                print("Verified installed WebView2 inventory and history")
                before=sha256((work/"test.sqlite").read_bytes()).digest()
                install(package,work)
                assert before==sha256((work/"test.sqlite").read_bytes()).digest()
                subprocess.run([launcher,"--verify"],env=env,cwd=work,timeout=80,check=True)
                print("Verified Windows reinstall and retained inventory")
        finally:
            if os.name=="nt":
                uninstall = command[0].parent/"unins000.exe"
                subprocess.run([uninstall,"/VERYSILENT","/NORESTART"],check=True,timeout=90)
                assert not command[0].exists() and not launcher.exists()
                assert (work/"test.sqlite").exists()
    print("Package verified:",filename)
