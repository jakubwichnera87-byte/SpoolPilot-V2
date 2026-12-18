"""Loopback Cloud MQTT replay. No account, external requests or printer commands."""
from argparse import ArgumentParser
from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import socket
import select
import ssl
from subprocess import run
from tempfile import TemporaryDirectory
from time import monotonic, sleep

from capture import Recorder, pending
from check_lan import packet
from inventory import change, connect, snapshot
from lan import start
from recovery import export, recover
from telemetry import Monitor


def until(predicate):
    timeout=monotonic()+6
    while not predicate():
        if monotonic()>timeout:
            raise TimeoutError("Missing printer event")
        sleep(.005)


def publish(peer,report,retained=False):
    topic=b"device/TEST123/report"
    body=len(topic).to_bytes(2,"big")+topic+json.dumps({"print":report}).encode()
    size=len(body)
    header=bytearray([49 if retained else 48])
    while size>127:
        header.append(128+(size%128))
        size//=128
    peer.sendall(header+bytes([size])+body)


def subscribe(listener,tls):
    raw,_=listener.accept()
    raw.settimeout(8)
    peer=tls.wrap_socket(raw,server_side=True)
    with peer.makefile("rb") as stream:
        kind,body=packet(stream)
        assert kind==16 and b"u_123" in body and b"test-token" in body
        peer.sendall(bytes([32,2,0,0]))
        kind,body=packet(stream)
        assert kind==130 and body[4:-1]==b"device/TEST123/report"
        peer.sendall(bytes([144,3])+body[:2]+bytes([0]))
        kind,body=packet(stream)
        size=int.from_bytes(body[:2],"big")
        assert kind==48 and body[2:2+size]==b"device/TEST123/request"
        assert json.loads(body[2+size:])["pushing"]["command"]=="pushall"
    return peer


def pace(peer,deadline):
    # Simulate the real MQTT keepalive and full-state refresh during slow prints.
    while monotonic()<deadline:
        if not select.select([peer],[],[],max(0,deadline-monotonic()))[0]:
            return
        with peer.makefile("rb",buffering=0) as stream:
            kind,body=packet(stream)
        if kind==192:
            assert body==b""
            peer.sendall(bytes([208,0]))
        else:
            assert kind==48
            size=int.from_bytes(body[:2],"big")
            assert body[2:2+size]==b"device/TEST123/request"
            assert json.loads(body[2+size:])["pushing"]["command"]=="pushall"


def replay(root,cycles,interval):
    cert,key=root/"test.pem",root/"test.key"
    run(["openssl","req","-newkey","rsa:2048","-nodes","-x509","-subj","/CN=printer",
         "-addext","subjectAltName=IP:127.0.0.1","-days","2","-keyout",key,"-out",cert],
        check=True,capture_output=True)
    tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(cert,key)
    ctx=ssl.create_default_context(cafile=str(cert))
    path=root/"session.sqlite"
    start_time=monotonic()
    with closing(connect(path)) as db,socket.create_server(("127.0.0.1",0)) as listener:
        listener.settimeout(12)
        for slot,plastic in (("A2","PLA"),("A3","PETG")):
            change(db,"add",dict(name=slot,slot=slot,material=plastic,price=60,tare=180,
                                 grams=924,color="#000000"))
        balances=[92400,92400]
        for index in range(cycles):
            task=str(3000+index)
            tray=1+index%2
            slot=f"A{tray+1}"
            plastic=("PLA","PETG")[tray-1]
            amount=19587 if not index else 880
            view=Monitor()
            recorder=Recorder(path,"TEST123")
            shutdown=start(view,"127.0.0.1","TEST123","test-token",ctx,listener.getsockname()[1],
                           username="u_123",on_report=recorder)
            peer=None
            try:
                for layer in range(1,226):
                    if layer in (1,113):
                        if peer:
                            peer.close()
                            until(lambda:view.read()["status"]=="offline")
                            assert view.read()["unconfirmedPrint"]
                        peer=subscribe(listener,tls)
                        publish(peer,dict(gcode_state="FINISH",subtask_id=task),retained=True)
                    plate=dict(command="push_status",subtask_id=task,subtask_name="Repeated part",
                               gcode_state="RUNNING",layer_num=layer,total_layer_num=225,
                               mc_percent=min(95,layer*100//225),mc_remaining_time=6,
                               ams=dict(tray_now=tray,ams=[dict(id=0,tray=[dict(id=0),dict(id=3),dict(id=tray,
                                   tray_type=plastic,tray_color="000000FF",remain=100)])]))
                    if layer==100:
                        publish(peer,dict(plate,gcode_state="PAUSE"))
                        until(lambda:db.execute("SELECT phase FROM runs ORDER BY id DESC LIMIT 1").fetchone()[0]=="PAUSE")
                    if layer==225:
                        plate.update(nozzle_temper=87,bed_temper=52,nozzle_target_temper=0,bed_target_temper=0)
                    publish(peer,plate)
                    def recorded():
                        row=db.execute("SELECT layer,phase FROM runs WHERE id=?",(index+1,)).fetchone()
                        return row and tuple(row)==(layer,"RUNNING")
                    until(recorded)
                    assert not recorder.error
                    values=view.read()
                    assert values["source"]=="cloud" and values["values"]["active"]==slot
                    assert values["values"]["layer_num"]==layer
                    assert list(values["values"]["slots"])==[slot]
                    if interval:
                        if layer in (1,100,113,225):
                            print(f"Print {index+1}, layer {layer}, {plastic}, {slot}",flush=True)
                        pace(peer,start_time+(index*225+layer)*interval)
                assert values["values"]["cooling"] and values["etaMs"] is None
                run_info,=pending(db)
                assert [e["reel_id"] for e in run_info["events"]]==[tray]
                assert len(snapshot(db)["jobs"])==index
                for _ in range(3):
                    publish(peer,dict(gcode_state="FINISH",subtask_id=task))
                until(lambda:pending(db)[0]["finished"])
                report=dict(id=task,status=2,deviceId="TEST123",title="Repeated part",
                            endTime=datetime.now(timezone.utc).isoformat(),weight=amount/100,
                            amsDetailMapping=[dict(ams=tray,weight=amount/100,filamentType=plastic)])
                reel=next(r for r in snapshot(db)["reels"] if r["id"]==tray)
                action=dict(request_id="check",title=report["title"],cloud=report,wh=10,rate=1,observedSplit=True,
                            usage=[dict(id=tray,version=reel["version"],grams=amount/100)])
                change(db,"job",action)
                try:
                    change(db,"job",action)
                except ValueError as exc:
                    assert "historii" in str(exc)
                else:
                    raise AssertionError("Replayed Cloud task accepted twice")
                balances[tray-1]-=amount
                document=export(db)
                assert "test-token" not in document and "TEST123" not in document
                with closing(connect(":memory:")) as copy:
                    recover(copy,document,True)
                    state=snapshot(copy)
                    assert not state["runs"] and len(state["jobs"])==index+1
                    assert [round(r["grams"]*100) for r in reversed(state["reels"])]==balances
            finally:
                shutdown()
                if peer:
                    peer.close()
            assert view.read()["status"]=="disabled"
            print(f"Cloud TLS {index+1}/{cycles} · 225 layers · {slot} · {balances[tray-1]/100:.2f} g · {monotonic()-start_time:.1f}s",flush=True)


if __name__=="__main__":
    parser=ArgumentParser()
    parser.add_argument("--cycles",type=int,default=2)
    parser.add_argument("--interval",type=float,default=0)
    args=parser.parse_args()
    if not 1<=args.cycles<=160 or not 0<=args.interval<=15:
        parser.error("Choose 1–160 prints and a layer interval of 0–15 seconds.")
    with TemporaryDirectory() as directory:
        replay(Path(directory),args.cycles,args.interval)
