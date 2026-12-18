"""Simulate interrupted FTPS, late plate data, MQTT replay and server restarts."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from time import monotonic, sleep

from capture import Recorder, pending
from check_ftps import Transfer, serve
from inventory import change, connect, snapshot
from lan import printer_tls
from printer_files import PrinterFiles
from recovery import export, recover
from telemetry import Monitor
from test_slices import project


def transfer(view,content,short=False):
    with socket.create_server(("127.0.0.1",0)) as listener, ThreadPoolExecutor(1) as pool:
        listener.settimeout(7)
        commands=[]
        tls=Transfer.cert[0]
        future=pool.submit(serve,listener,tls,tls,content,len(content)+int(short),commands)
        with closing(PrinterFiles("127.0.0.1","test-code",printer_tls(Transfer.root/"device.pem"),
                                  listener.getsockname()[1])) as source:
            view.track_file(source)
            future.result(timeout=10)
            deadline=monotonic()+6
            while view.plan_busy and monotonic()<deadline:
                sleep(.01)
            assert not view.plan_busy and commands[-1]=="RETR part.3mf"
            return view.read()["values"]["platePlan"]


def exercise(path,cycles,interval):
    device="sim-plate"
    clock=monotonic()
    def session():
        monitor=Monitor(clock=(monotonic if interval else lambda:clock))
        monitor.connection("waiting",device)
        return monitor,Recorder(path,device)

    def emit(state,layer,**extra):
        packet=dict(gcode_state=state,subtask_id=f"trial-{n}",subtask_name="part",
                    gcode_file="Metadata/plate_2.gcode",layer_num=layer,total_layer_num=30,
                    mc_percent=int(layer/30*100),ams={"tray_now":str(n%2)},**extra)
        assert view.update({"print":packet})
        record(view.read(private=True)["values"])
        assert not record.error

    with closing(connect(path)) as db:
        for slot,material in (("A1","PLA"),("A2","PETG")):
            change(db,"add",dict(name=slot,slot=slot,material=material,price=60,tare=180,
                                 grams=2000,color="#123456"))
        balance=[200000,200000]
        start=monotonic()
        for n in range(cycles):
            view,record=session()
            amount=1600+n
            mode=n%4
            plate=f"; total layer number: 30\n; filament used [g] = {amount/100:.2f}\n"
            payload=project({"Metadata/plate_1.gcode":"; total layer number: 30\n; filament used [g] = 99.99",
                             "Metadata/plate_2.gcode":plate})
            for layer in range(1,31):
                if layer==18:
                    view.connection("offline")
                    view,record=session()
                if layer==23:
                    emit("PAUSE",layer)
                emit("RUNNING",layer)
                if layer==1:
                    assert transfer(view,payload,True)["reason"]=="transfer"
                if layer==2:
                    view.track_file(None)
                    assert view.read()["values"]["platePlan"]["reason"]=="transfer"
                if layer==9:
                    plan=transfer(view,payload)
                    assert plan==dict(grams=amount/100,plate=2,layers=30)
                if mode==1 and layer==21:
                    assert view.update({"print":{"command":"push_status","s_obj":[1]}})
                    record(view.read(private=True,capture=True)["values"])
                    assert not record.error
                    view.connection("offline")
                    view,record=session()
                if mode==2 and layer==20:
                    other=project({"Metadata/plate_2.gcode":plate.replace(f"{amount/100:.2f}","24.07")})
                    assert transfer(view,other)["grams"]==24.07
                emit("RUNNING",layer)
                run,=pending(db)
                if layer<9:
                    assert "platePlan" not in run
                else:
                    assert run["platePlan"]["grams"]==amount/100
                if layer==10:
                    reel=next(r for r in snapshot(db)["reels"] if r["id"]==1+n%2)
                    change(db,"approve-run",dict(run=run["id"],runRevision=run["revision"],slot=reel["slot"],
                                                 id=reel["id"],version=reel["version"],grams=amount/100))
                if layer==30:
                    emit("RUNNING",layer,nozzle_temper=104,bed_temper=50,nozzle_target_temper=0,bed_target_temper=0)
                    assert view.read()["values"]["cooling"] and len(snapshot(db)["jobs"])==n
                    assert bool(run.get("approved"))==(mode in (0,3))
                if interval:
                    sleep(max(0,start+(n*30+layer)*interval-monotonic()))
                else:
                    clock+=15
            phase="FAILED" if mode==3 else "FINISH"
            emit(phase,30)
            if mode:
                run,=pending(db)
                assert "approved" not in run
            else:
                assert not pending(db)
            plan=run["platePlan"]
            assert plan["skipped"]==(mode==1) and plan["conflict"]==(mode==2)
            assert len(run["events"])==1 and run["events"][0]["reel_id"]==1+n%2
            reel=next(r for r in snapshot(db)["reels"] if r["id"]==1+n%2)
            actual=amount if mode==0 else amount-120
            action=dict(run=run["id"],runRevision=run["revision"],title="Part",rate=1,wh=10,
                        failed="on" if phase=="FAILED" else "",id=reel["id"],
                        version=reel["version"],grams=actual/100)
            for _ in range(2):
                if mode:
                    change(db,"job",action)
                emit(phase,30)
            balance[n%2]-=actual
            with closing(connect(":memory:")) as fresh:
                recover(fresh,export(db),True)
                result=snapshot(fresh)
                assert [round(r["grams"]*100) for r in reversed(result["reels"])]==balance
                assert len(result["jobs"])==n+1 and not result["runs"]
                assert result["jobs"][0]["platePlan"]==dict(plan,below=False)
                assert fresh.execute("PRAGMA integrity_check").fetchone()[0]=="ok"
            print(f"FTPS and replay {n+1}/{cycles} verified in {monotonic()-start:.1f}s",flush=True)


if __name__=="__main__":
    parser=ArgumentParser()
    parser.add_argument("--cycles",type=int,default=4)
    parser.add_argument("--interval",type=float,default=0)
    args=parser.parse_args()
    if not 1<=args.cycles<=120 or args.interval and not 13<=args.interval<=20:
        parser.error("Check repetition count and layer interval")
    Transfer.setUpClass()
    try:
        with TemporaryDirectory() as temp:
            exercise(Path(temp)/"test.sqlite",args.cycles,args.interval)
    finally:
        Transfer.doClassCleanups()
