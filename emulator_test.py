"""Run Android tests against an isolated TLS fixture on the CI runner."""
from contextlib import closing
from pathlib import Path
import subprocess
import base64
import socket
import ssl
from threading import Thread, Event
from check_lan import packet
from tempfile import TemporaryDirectory
from pairing import PhoneServer
from inventory import connect, change


def run(*args):
    subprocess.run(args,check=True)


def printer(listener,root,passed):
    server=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(root/"test.pem",root/"test.key")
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
            assert packet(stream)==(224,b"")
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
        with PhoneServer("127.0.0.1",0,root/"test.pem",root/"test.key",db) as server:
            channel = f"tcp:{server.server_port}"
            run("adb","reverse",channel,channel)
            server.start()
            try:
                link = server.access.invite(writable=True,weighing=True)
                with socket.create_server(("127.0.0.1",0)) as listener:
                    run("adb","reverse","tcp:8883",f"tcp:{listener.getsockname()[1]}")
                    passed=Event()
                    Thread(target=printer,args=(listener,root,passed),daemon=True).start()
                    try:
                        cert=base64.b64encode((root/"test.pem").read_bytes()).decode()
                        run("gradle","-p","android","connectedDebugAndroidTest",
                            "-Pandroid.testInstrumentationRunnerArguments.pem="+cert,
                            "-Pandroid.testInstrumentationRunnerArguments.pairLink="+link)
                        assert passed.wait(5), "No verified MQTT session and disconnect"
                    finally:
                        run("adb","reverse","--remove","tcp:8883")
                with closing(connect(db)) as conn:
                    assert conn.execute("SELECT shelf FROM reels WHERE id=1").fetchone()[0]=="Półka 7"
                    assert conn.execute("SELECT grams FROM reels WHERE id=1").fetchone()[0]==387.25
                    assert conn.execute("SELECT COUNT(*) FROM measurements WHERE reel_id=1").fetchone()[0]==1
                assert server.access.pending is None, "Emulator did not claim pairing link"
            finally:
                server.shutdown()
                run("adb","reverse","--remove",channel)
