"""Loopback FTPS -> PC -> paired Android cache, then printer reports without PC."""
from argparse import ArgumentParser
from contextlib import closing
from hashlib import md5
import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic,sleep
from unittest.mock import patch

from android.src.main.python import mobile,phone
from capture import Recorder
from check_ftps import Transfer
from check_plate_session import transfer
from feeders import fingerprint
from inventory import change,connect,snapshot
from pairing import PhoneServer
from telemetry import Monitor
from test_slices import project


def simulate(root,index,seconds,*,virtual=False,trace=None):
    workstation=root/"pc.sqlite"
    handset=root/"inventory.sqlite"
    serial="A1TEST1"
    task=str(48201+index)
    modes=("finish","failed","skip","switch","reconnect","finish","material","empty","rfid","color","other_tag","trusted_tag","mass","late_plan","studio")
    mode=modes[index%len(modes)]
    real_start=monotonic()
    elapsed=0
    now=(lambda:elapsed) if virtual else monotonic
    start=now()
    with closing(connect(workstation)) as db:
        change(db,"add",dict(name="Blue Gray",material="PLA",slot="A2",price=60,tare=180,
                             grams=924,color="#334455"))
        tagged=mode in ("rfid","other_tag","trusted_tag")
        if tagged:
            with db:
                db.execute("INSERT INTO reel_tags VALUES(1,?)",(fingerprint("40506070"),))
    desktop=Monitor(now)
    desktop.connection("waiting",serial)
    pc=Recorder(workstation,serial)
    monitor=Monitor(now)
    monitor.source="cloud"
    monitor.connection("waiting",serial)
    recorder=Recorder(handset,serial)
    alerts=mobile.Outcomes()
    alerts.enable(True)
    plate=project({"Metadata/plate_1.gcode":"; total layer number: 225\n; filament used [g] = 67",
                   "Metadata/plate_2.gcode":"; total layer number: 225\n; filament used [g] = 0,195.87\n; filament_type = PETG;PLA"})
    reports=0
    seen_change=False

    expected=dict(slot="A2",after=728.13)
    if mode=="studio":
        from studio import submit
        local_file=root/"Visible print title.3mf"
        local_file.write_bytes(plate)
        submit(workstation,local_file,plate=2)
        expected.update(studio=True,planned=195.87)

    def send(state,layer,percent,pc_on=False,**extra):
        nonlocal reports,seen_change
        reports+=1
        tray=2 if mode=="switch" and layer>=129 else 1
        trays=[dict(id=str(i)) for i in range(4)]
        trays[tray].update(tray_type="PLA",tray_color="334455FF",remain=100)
        if tagged:
            trays[tray]["tag_uid"]="10203040" if mode=="rfid" and layer==129 and not seen_change else "40506070"
        if layer==129 and not seen_change:
            if mode=="material":
                trays[tray]["tray_type"]="PETG"
            if mode=="empty":
                trays[tray]=dict(id=str(tray))
            if mode=="color":
                trays[tray]["tray_color"]="000000FF"
        data=dict(gcode_state=state,subtask_id=task,subtask_name="Visible print title",
                  gcode_file="Metadata/plate_2.gcode",layer_num=layer,total_layer_num=225,
                  mc_percent=percent,ams=dict(tray_now=tray,ams=[dict(id=0,tray=trays)]),**extra)
        if pc_on:
            assert desktop.update(dict(print=data))
            pc(desktop.read(private=True)["values"])
            assert not pc.error
        if mode=="other_tag":
            if layer<129:
                trays[tray].pop("tag_uid",None)
            else:
                trays[tray]["tag_uid"]="10203040"
        if mode=="mass" and layer==129:
            monitor.cloud_plan=dict(slot="A2",grams=67,material="PLA")
            seen_change=True
        if mode=="late_plan" and state=="FINISH":
            monitor.cloud_plan=dict(slot="A2",grams=195.87,material="PETG")
        assert monitor.update(dict(print=data))
        values=monitor.read(private=True)["values"]
        recorder(values)
        alerts(values)
        assert not recorder.error
        if state=="RUNNING":
            assert values["layer_num"]==layer
            assert values["active"]==("A3" if tray==2 else "A2")
        if layer==129 and mode in ("rfid","empty","color","material","switch","other_tag"):
            seen_change=True
        if extra.get("s_obj"):
            seen_change=True
        shown=None
        if state in ("RUNNING","PAUSE"):
            assert not alerts.pending[0]
            if reports>2 and (virtual or trace):
                shown=json.loads(mobile.readings())["values"].get("pairedPlan")
                if seen_change:
                    assert not shown,(mode,reports,layer,shown)
                else:
                    assert shown==expected,(mode,reports,layer,shown)
        if trace:
            trace.writerow((index+1,mode,reports,round(now()-start,3),int(pc_on),layer,percent,state,
                            values.get("active"),trays[tray].get("tray_type"),int(seen_change),
                            int(bool(values.get("cooling"))),shown["after"] if shown else ""))
        return values

    def tick(layer,percent,deadline,**info):
        nonlocal elapsed
        while seconds:
            gap=deadline-now()
            if gap<=0:
                return
            if virtual:
                elapsed=min(deadline,elapsed+15)
            else:
                sleep(min(15,gap))
            send("RUNNING",layer,percent,**info)

    with patch.object(mobile,"_monitor",monitor),patch.object(mobile,"_recorder",recorder),patch.object(mobile,"_outcomes",alerts):
        with PhoneServer("127.0.0.1",0,Transfer.root/"device.pem",Transfer.root/"device.key",
                         workstation,desktop,lambda:pc) as server:
            server.start()
            try:
                invitation=server.access.invite(telemetry=True)
                cached=json.loads(phone.remote(str(root),"pair",invitation))
                assert cached["reels"][0]["grams"]==924 and "forecast" not in cached["printer"]["values"]
                assert desktop.announce(dict(command="project_file",subtask_id=task,plate_idx=2,
                                             url="file:///sdcard/cache/part.3mf",md5=md5(plate,usedforsecurity=False).hexdigest()))
                send("RUNNING",1,4,True)
                if mode=="studio":
                    desktop.file_key=(task,(),225)
                    desktop.file_info=dict(reason="login")
                else:
                    assert transfer(desktop,plate)["grams"]==195.87
                send("RUNNING",1,4,True)
                mobile.widget()
                assert phone._background_lock.acquire(timeout=8)
                phone._background_lock.release()
                assert json.loads(mobile.readings())["values"]["pairedPlan"]==expected
                session=(root/"phone-session").read_text()
                assert all(secret not in session for secret in (serial,"40506070",fingerprint("40506070")))
                for layer,pct in enumerate((4,10,16,23),1):
                    send("RUNNING",layer,pct,True)
                    tick(layer,pct,start+seconds*pct/100,pc_on=True)
            finally:
                server.shutdown()
        desktop.connection("disabled")
        print(f"{mode}: PC offline at layer 4, 23%, A2 728.13 g forecast",flush=True)
        for layer in range(5,226):
            if layer==113 and mode=="reconnect":
                monitor.connection("offline")
                assert not monitor.read()["values"]
                monitor.connection("waiting",serial)
            pct=23+int(72*(layer-4)/221)
            if layer==120:
                if mode=="failed":
                    break
                send("PAUSE",layer,pct)
                if mode=="skip":
                    send("RUNNING",layer,pct,s_obj=[3])
            send("RUNNING",layer,pct)
            if layer==130 and mode in ("material","empty","rfid","color","skip","switch","other_tag"):
                assert "pairedPlan" not in json.loads(mobile.readings())["values"]
            if layer in (113,225):
                print(f"{mode}: layer {layer}, {pct}%, {reports} reports",flush=True)
            tick(layer,pct,start+seconds*(.23+.72*(layer-4)/221))
        if mode!="failed":
            for nozzle,bed,end in [(125,56,.97),(87,52,1)]:
                heat=dict(nozzle_temper=nozzle,nozzle_target_temper=0,bed_temper=bed,
                          bed_target_temper=0,mc_remaining_time=6)
                values=send("RUNNING",225,95,**heat)
                assert values["cooling"] and monitor.read()["etaMs"] is None
                assert not json.loads(mobile.notification())["state"]
                tick(225,95,start+seconds*end,**heat)
        phase="FAILED" if mode=="failed" else "FINISH"
        for state in (phase,phase,phase,"IDLE"):
            send(state,layer,pct)
        notice=json.loads(mobile.notification())
        assert notice["state"]==phase
        assert not json.loads(mobile.notification())["state"]
        offline=json.loads(phone.remote(str(root),"refresh",""))
        assert offline["cached"] and offline["reels"][0]["grams"]==924
        result=offline["printer"]["phoneResult"]
        assert "feedCheck" not in offline["printer"]
        if mode in ("finish","reconnect","trusted_tag","studio"):
            assert result=="finished" and notice["forecast"]["after"]==728.13
        else:
            assert result==("failed" if mode=="failed" else "review")
            assert notice["forecast"] is None
        for path in (workstation,handset):
            with closing(connect(path)) as db:
                ledger=snapshot(db)
                assert not ledger["jobs"] and len(ledger["runs"])==1
                if path==workstation:
                    assert ledger["reels"][0]["grams"]==924
                else:
                    assert ledger["runs"][0]["phase"]==phase
        print(f"{mode}: {result}, {reports} reports, one notification, no duplicated debit, {now()-start:.1f}s scenario in {monotonic()-real_start:.1f}s",flush=True)


if __name__=="__main__":
    args=ArgumentParser()
    args.add_argument("--prints",type=int,default=15)
    args.add_argument("--seconds",type=float,default=0,help="duration per completed print, zero runs accelerated")
    args.add_argument("--virtual",action="store_true",help="advance the telemetry clock by up to 15s per sample without sleeping")
    args.add_argument("--trace",type=Path,help="create a new CSV with synthetic telemetry and phone estimates")
    settings=args.parse_args()
    if settings.virtual and not settings.seconds:
        settings.seconds=9300
    if not 1<=settings.prints<=72 or not 0<=settings.seconds<=14400:
        args.error("Check number of prints and duration")
    Transfer.setUpClass()
    output=None
    try:
        writer=None
        if settings.trace:
            output=settings.trace.open("x",encoding="utf-8",newline="")
            writer=csv.writer(output)
            writer.writerow(("print","scenario","frame","time_s","pc_online","layer","percent","state","slot",
                             "material","review","cooling","paired_after_g"))
        for index in range(settings.prints):
            with TemporaryDirectory() as folder:
                simulate(Path(folder),index,settings.seconds,virtual=settings.virtual,trace=writer)
                if output:
                    output.flush()
    finally:
        if output:
            output.close()
        Transfer.doClassCleanups()
