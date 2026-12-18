"""Replay identical black reels on A2/A3, independent of network and printer."""
from argparse import ArgumentParser
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep

from capture import Recorder, pending
from cloud import preview
from inventory import change, connect, snapshot
from recovery import export, recover
from telemetry import Monitor


def run(path, count, interval):
    serial="SIMAMSLITE"

    def reconnect():
        monitor=Monitor()
        monitor.connection("waiting",serial)
        return monitor,Recorder(path,serial)

    device,record=reconnect()
    with closing(connect(path)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        balances={1:92400,2:99900}
        for rid in balances:
            change(db,"add",dict(name="Black",material="PLA" if rid==1 else "PETG",
                                 slot=f"A{rid+1}",grams=balances[rid]/100,price=60,tare=180,color="#000000"))
        start=monotonic()
        for index in range(count):
            task=str(9400+index)
            amounts={1:15015 if index==0 else 513,2:4572 if index==0 else 1168}
            for layer in range(1,226):
                if layer in (4,113,224):
                    device.connection("offline")
                    assert not device.read()["values"]
                    device,record=reconnect()
                active=2 if 80<=layer<145 else 1
                trays=[dict(id="0"),dict(id="1",tray_type="PLA",tray_color="000000FF",remain=100),
                       dict(id="2",tray_type="PETG",tray_color="000000FF",remain=0),dict(id="3")]
                frame=dict(gcode_state="RUNNING",subtask_id=task,layer_num=layer,total_layer_num=225,
                           mc_percent=min(layer*100//225,95),subtask_name="Repeated part",
                           ams=dict(tray_now=str(active),ams=[dict(id="0",tray=trays)]))
                if layer==225:
                    frame.update(nozzle_temper=87,bed_temper=52,nozzle_target_temper=0,bed_target_temper=0)
                if layer==113:
                    assert device.update(dict(print=dict(frame,gcode_state="PAUSE")))
                    record(device.read(private=True,capture=True)["values"])
                for _ in range(2):
                    assert device.update(dict(print=frame))
                    sample=device.read(private=True,capture=True)["values"]
                    assert sample["active"]==f"A{active+1}" and sample["layer_num"]==layer
                    assert bool(sample.get("cooling"))==(layer==225)
                    record(sample)
                    assert not record.error
                entry,=pending(db)
                assert entry["layer"]==layer
                assert entry["phase"]=="RUNNING"
                assert [e["reel_id"] for e in entry["events"]]==([1] if layer<80 else [1,2] if layer<145 else [1,2,1])
                assert {r[0]:round(100*r[1]) for r in db.execute("SELECT id,grams FROM reels")}==balances
                if layer in (4,80,113,145,225):
                    print(f"Task {index+1}, layer {layer}, slot A{active+1}, before debit",flush=True)
                if interval:
                    sleep(max(0,start+interval*(225*index+layer)-monotonic()))
            for _ in range(3):
                assert device.update(dict(print=dict(subtask_id=task,gcode_state="FINISH")))
                record(device.read(private=True,capture=True)["values"])
                assert not record.error
            # Return tool rows in the opposite order to the first observed tray.
            report=dict(id=task,status=2,title="Repeated part",deviceId=serial,
                        endTime=datetime.now(timezone.utc).isoformat(),weight=sum(amounts.values())/100,
                        amsDetailMapping=[dict(ams=2,filamentType="PETG",weight=amounts[2]/100),
                                          dict(ams=1,filamentType="PLA",weight=amounts[1]/100)])
            proposal=preview(db,report)
            assert [r["observedReel"] for r in proposal["rows"]]==[2,1]
            versions=dict(db.execute("SELECT id,version FROM reels"))
            action=dict(cloud=report,title="Repeated part",request_id="demo",observedSplit=True,rate=1,wh=70)
            def allocation(swapped):
                return [dict(id=rid,version=versions[rid],grams=amounts[3-rid if swapped else rid]/100)
                        for rid in balances]
            for swap in (True,False,False):
                try:
                    change(db,"job",dict(action,usage=allocation(swap)))
                except ValueError as error:
                    assert ("Podział" in str(error) if swap else "historii" in str(error)),str(error)
                else:
                    assert not swap
                    for rid in balances:
                        balances[rid]-=amounts[rid]
            with closing(connect(":memory:")) as restored:
                recover(restored,export(db),True)
                state=snapshot(restored)
                assert not state["runs"] and len(state["jobs"])==index+1
                assert {r["id"]:round(r["grams"]*100) for r in state["reels"]}==balances
                assert restored.execute("PRAGMA integrity_check").fetchone()[0]=="ok"
            print(f"AMS Lite {index+1}/{count}, A2 {balances[1]/100:.2f} g, A3 {balances[2]/100:.2f} g, {monotonic()-start:.1f}s",flush=True)


if __name__=="__main__":
    parser=ArgumentParser()
    parser.add_argument("--cycles",type=int,default=2)
    parser.add_argument("--interval",type=float,default=0)
    args=parser.parse_args()
    if not 1<=args.cycles<=60 or not 0<=args.interval<=20:
        parser.error("Check number of prints and interval")
    with TemporaryDirectory() as directory:
        run(Path(directory)/"ams.sqlite",args.cycles,args.interval)
