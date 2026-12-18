"""Run Android tests against an isolated TLS fixture on the CI runner."""
from contextlib import closing
from pathlib import Path
import subprocess
import base64
import socket
import ssl
from threading import Thread, Event
from check_lan import packet
from check_cloud_session import publish
from capture import Recorder
from telemetry import Monitor
from check_ftps import serve, project
from tempfile import TemporaryDirectory
from pairing import PhoneServer
from inventory import connect, change


def run(*args):
    subprocess.run(args,check=True)


def printer_files(listener,root,passed):
    server=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(root/"test.pem",root/"test.key")
    model=project({"Metadata/plate_1.gcode":"; filament used [g] = 4",
                   "Metadata/plate_2.gcode":"; filament used [g] = 24.75"})
    for index,content in enumerate((b"part.3mf\r\n",model)):
        def reverse(port):
            remote=19991+index
            run("adb","reverse",f"tcp:{remote}",f"tcp:{port}")
            return remote
        commands=[]
        serve(listener,server,server,content,len(content),commands,reverse)
        assert commands[-1]==("NLST","RETR part.3mf")[index]
    passed.set()


def paired_plan(root):
    db=root/"pc.sqlite"
    with closing(connect(db)) as conn:
        change(conn,"add",dict(name="Blue Gray",slot="A2",material="PLA",grams=924,
                               price=60,color="#334455",tare=180))
    monitor=Monitor(lambda:0)
    monitor.connection("waiting","MOBILE1")
    monitor.update(dict(print=dict(gcode_state="RUNNING",subtask_id="test-end",layer_num=4,
                                   total_layer_num=225,mc_percent=23,ams=dict(tray_now=1))))
    monitor.file_key=("test-end",(),225)
    monitor.file_info=dict(plate=2,grams=195.87,layers=225,single=True,material="PLA")
    recorder=Recorder(db,"MOBILE1")
    recorder(monitor.read(private=True)["values"])
    assert not recorder.error
    return PhoneServer("127.0.0.1",0,root/"test.pem",root/"test.key",db,monitor,lambda:recorder)


def printer(listener,root,passed,transferred,pc):
    server=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(root/"test.pem",root/"test.key")
    with listener.accept()[0] as probe,server.wrap_socket(probe,server_side=True) as anonymous:
        anonymous.settimeout(8)
        assert anonymous.recv(1)==b"", "The certificate check must not send MQTT credentials"
    with listener.accept()[0] as raw, server.wrap_socket(raw,server_side=True) as conn:
        conn.settimeout(30)
        with conn.makefile("rb") as stream:
            kind,body=packet(stream)
            assert kind==16 and b"test-code" in body
            conn.sendall(bytes([32,2,0,0]))
            kind,body=packet(stream)
            topic=b"device/MOBILE1/report"
            assert kind==130 and body[4:-1]==topic
            conn.sendall(bytes([144,3])+body[:2]+bytes([0]))
            kind,body=packet(stream)
            assert kind==48 and b"pushall" in body
            payload=bytes([0,len(topic)])+topic+b'{"print":{"gcode_state":"IDLE","nozzle_temper":214}}'
            conn.sendall(bytes([48,len(payload)])+payload)
            if not transferred.wait(45):
                raise AssertionError("FTPS must finish before terminal reports")
            assert pc.access.pending is None
            pc.shutdown()
            run("adb","reverse","--remove",f"tcp:{pc.server_port}")
            trays=[dict(id=str(i)) for i in range(4)]
            trays[1].update(tray_type="PLA",tray_color="334455FF",remain=100)
            state=dict(gcode_state="RUNNING",subtask_id="test-end",layer_num=4,total_layer_num=225,
                       mc_percent=23,ams=dict(tray_now="1",ams=[dict(id=0,tray=trays)]))
            publish(conn,state,topic=topic)
            publish(conn,dict(state,layer_num=225,mc_percent=95,nozzle_temper=87,bed_temper=52,
                              nozzle_target_temper=0,bed_target_temper=0),topic=topic)
            for phase in ("FINISH","FINISH","IDLE"):
                publish(conn,dict(gcode_state=phase,subtask_id="test-end"),topic=topic)
            while True:
                header,data=packet(stream)
                if header==224:
                    break
                if header==192:
                    conn.sendall(bytes([208,0]))
                else:
                    assert header==48 and b"pushall" in data
            passed.set()


if __name__=="__main__":
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        db = root/"test.sqlite"
        with closing(connect(db)) as conn:
            change(conn,"add",dict(name="Serwer testowy",material="PLA",grams=410,
                                   price=80,color="#123456",tare=10))
        subprocess.run(["openssl","req","-newkey","rsa:2048","-nodes","-x509","-days","1",
                        "-subj","/CN=test","-keyout","test.key","-out","test.pem"],
                       cwd=root,capture_output=True,check=True)
        with PhoneServer("127.0.0.1",0,root/"test.pem",root/"test.key",db) as server,paired_plan(root) as pc:
            pc_channel=f"tcp:{pc.server_port}"
            run("adb","reverse",pc_channel,pc_channel)
            pc.start()
            channel = f"tcp:{server.server_port}"
            run("adb","reverse",channel,channel)
            server.start()
            try:
                plan_link=pc.access.invite(telemetry=True)
                link = server.access.invite(writable=True,weighing=True,notes=True)
                with (socket.create_server(("127.0.0.1",0)) as listener,
                      socket.create_server(("127.0.0.1",0)) as files):
                    run("adb","reverse","tcp:19990",f"tcp:{files.getsockname()[1]}")
                    transferred=Event()
                    Thread(target=printer_files,args=(files,root,transferred),daemon=True).start()
                    run("adb","reverse","tcp:8883",f"tcp:{listener.getsockname()[1]}")
                    passed=Event()
                    Thread(target=printer,args=(listener,root,passed,transferred,pc),daemon=True).start()
                    try:
                        cert=base64.b64encode((root/"test.pem").read_bytes()).decode()
                        run("gradle","-p","android","connectedDebugAndroidTest",
                            "-Pandroid.testInstrumentationRunnerArguments.pem="+cert,
                            "-Pandroid.testInstrumentationRunnerArguments.planLink="+plan_link,
                            "-Pandroid.testInstrumentationRunnerArguments.pairLink="+link)
                        assert transferred.wait(5), "No verified FTPS list and transfer"
                        assert passed.wait(5), "No verified MQTT session and disconnect"
                    finally:
                        for port in (8883,19990,19991,19992):
                            subprocess.run(["adb","reverse","--remove",f"tcp:{port}"],check=False)
                with closing(connect(db)) as conn:
                    assert conn.execute("SELECT shelf FROM reels WHERE id=1").fetchone()[0]=="Półka 7"
                    assert conn.execute("SELECT memo FROM material_details WHERE reel_id=1").fetchone()[0]=="Żółta próbka"
                    assert conn.execute("SELECT grams FROM reels WHERE id=1").fetchone()[0]==387.25
                    assert conn.execute("SELECT COUNT(*) FROM measurements WHERE reel_id=1").fetchone()[0]==1
                with closing(connect(root/"pc.sqlite")) as source:
                    assert source.execute("SELECT grams FROM reels").fetchone()[0]==924
                    assert source.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]==0
                assert server.access.pending is None, "Emulator did not claim pairing link"
            finally:
                pc.shutdown()
                server.shutdown()
                run("adb","reverse","--remove",channel)
