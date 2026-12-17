"""Loopback MQTT 3.1.1 fixture. No printer or external host needed."""
import json
import os
import sys
from pathlib import Path
import socket
import ssl
import subprocess
from tempfile import TemporaryDirectory
import time
from unittest import TestCase, main

from capture import Recorder, pending
from lan import start
from inventory import connect
from feeders import sync
from telemetry import Monitor


def packet(stream):
    header = stream.read(1)
    size = 0
    for shift in range(0,28,7):
        byte = stream.read(1)[0]
        size += (byte & 127) << shift
        if byte < 128:
            return header[0],stream.read(size)
    raise ValueError("Invalid MQTT packet")


class Transport(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        for label in ("expected","other"):
            subprocess.run(["openssl","req","-newkey","rsa:2048","-nodes","-x509",
                            "-subj","/CN=printer","-addext","subjectAltName=IP:127.0.0.1","-days","1","-keyout",label+".key",
                            "-out",label+".pem"],cwd=self.path,check=True,capture_output=True)
        self.listener = socket.create_server(("127.0.0.1",0))
        self.addCleanup(self.listener.close)
        self.listener.settimeout(8)
        self.device = Monitor()
        self.record=Recorder(self.path/"test.sqlite","TEST123")
        self.start_client()

    def start_client(self):
        shutdown = start(self.device,"127.0.0.1","TEST123","dummy-code",
                         self.path/"expected.pem",self.listener.getsockname()[1],on_report=self.record)
        self.addCleanup(shutdown)

    def accept(self,label):
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(self.path/(label+".pem"),self.path/(label+".key"))
        conn,_ = self.listener.accept()
        self.addCleanup(conn.close)
        conn.settimeout(5)
        sock = tls.wrap_socket(conn,server_side=True)
        self.addCleanup(sock.close)
        stream = sock.makefile("rb")
        self.addCleanup(stream.close)
        return sock,stream

    def test_untrusted_certificate(self):
        with self.assertRaises(ssl.SSLError):
            sock,stream = self.accept("other")
            stream.read(1)

    def test_report_and_subscription(self):
        sock,stream = self.accept("expected")
        kind,body = packet(stream)
        self.assertEqual(kind,16)
        self.assertIn(b"dummy-code",body)
        sock.sendall(bytes([32,2,0,0]))
        kind,body = packet(stream)
        self.assertEqual(kind,130)
        topic = b"device/TEST123/report"
        self.assertEqual(body[4:-1],topic)
        sock.sendall(bytes([144,3])+body[:2]+bytes([0]))
        kind,body = packet(stream)
        self.assertEqual(kind,48)
        length = int.from_bytes(body[:2],"big")
        self.assertEqual(body[2:2+length],b"device/TEST123/request")
        self.assertEqual(json.loads(body[2+length:])["pushing"]["command"],"pushall")
        payload = bytes([0,len(topic)])+topic+b'{"print":{"nozzle_temper":201.5}}'
        sock.sendall(bytes([48,len(payload)])+payload)
        for _ in range(100):
            if self.device.read()["status"]=="receiving":
                break
            time.sleep(.02)
        self.assertEqual(self.device.read()["values"],{"nozzle_temper":201.5})
        tray=dict(id=0,tray_type="PLA",tray_color="112233FF",tag_uid="AC1234EF",tray_weight="750",remain=60)
        unit=dict(id="1",humidity=3,temp="26.5",tray=[tray])
        report=dict(print=dict(gcode_state="RUNNING",subtask_id="private-id",layer_num=1,ams=dict(ams=[unit],tray_now="4")))
        payload=bytes([0,len(topic)])+topic+json.dumps(report).encode()
        sock.sendall(bytes([48,len(payload)%128+128,len(payload)//128])+payload)
        for _ in range(100):
            values=self.device.read()["values"]
            if "slots" in values:
                break
            time.sleep(.02)
        self.assertEqual(values["active"],"B1")
        self.assertEqual(values["units"]["B"],dict(temp=26.5,humidity=3))
        self.assertNotIn("AC1234EF",str(values))
        self.assertNotIn("private-id",str(values))
        # A non-status acknowledgement must not detach the pending run.
        payload=bytes([0,len(topic)])+topic+b'{"print":{"command":"pause","result":"success","subtask_id":"0"}}'
        sock.sendall(bytes([48,len(payload)])+payload)
        payload=bytes([0,len(topic)])+topic+b'{"print":{"gcode_state":"FINISH"}}'
        sock.sendall(bytes([48,len(payload)])+payload)
        db=connect(self.record.path)
        self.addCleanup(db.close)
        for _ in range(100):
            runs=pending(db)
            if runs and runs[0]["finished"]:
                break
            time.sleep(.02)
        self.assertFalse(self.record.error)
        self.assertEqual(runs[0]["phase"],"FINISH")
        self.assertEqual(runs[0]["events"][0]["slot"],"B1")
        db=connect(":memory:")
        self.addCleanup(db.close)
        row=sync(db,self.device)["changes"][0]
        self.assertEqual((row["action"],row["slot"],row["grams"]),("create","B1",450))


class TrustAndSave(Transport):
    def start_client(self):
        from concurrent.futures import ThreadPoolExecutor
        from unittest.mock import patch
        import lan,printer_profile,hashlib
        self.enterContext(patch.dict(os.environ,XDG_CONFIG_HOME=str(self.path)))
        port=self.listener.getsockname()[1]
        db=connect(self.record.path)
        self.addCleanup(db.close)
        with ThreadPoolExecutor(max_workers=1) as pool:
            result=pool.submit(lan.certificate,"127.0.0.1",port)
            _,stream=self.accept("expected")
            self.assertEqual(stream.read(1),b"")
            identity=result.result(timeout=3)
        expected=(self.path/"expected.pem").read_text()
        self.assertEqual(ssl.PEM_cert_to_DER_cert(identity["pem"]),ssl.PEM_cert_to_DER_cert(expected))
        self.assertEqual(identity["fingerprint"],hashlib.sha256(ssl.PEM_cert_to_DER_cert(expected)).digest().hex(":").upper())
        config=dict(host="127.0.0.1",serial="TEST123",code="dummy-code",pem=identity["pem"],remember=True)
        self.enterContext(patch("lan.start",side_effect=lambda *a,**kw:start(*a,port=port,**kw)))
        self.db=db
        self.vault=printer_profile
        self.stop,self.record,files=lan.session(self.device,self.record.path,db,config)
        self.addCleanup(files.close)
        self.addCleanup(self.stop)
        self.assertFalse(printer_profile.location(self.record.path).exists())

    def test_untrusted_certificate(self):
        super().test_untrusted_certificate()
        self.assertFalse(self.vault.location(self.record.path).exists())

    def test_report_and_subscription(self):
        import lan
        super().test_report_and_subscription()
        path=self.record.path
        self.assertEqual(self.vault.load(path)["serial"],"TEST123")
        self.stop()
        stop,_,files=lan.session(self.device,path,self.db,dict(mode="saved",host="127.0.0.55"))
        self.addCleanup(files.close)
        self.addCleanup(stop)
        _,stream=self.accept("expected")
        kind,body=packet(stream)
        self.assertEqual(kind,16)
        self.assertIn(b"dummy-code",body)


class CloudTransport(Transport):
    def test_cloud_plan_on_mqtt_report(self):
        from unittest.mock import patch
        from check_cloud_session import publish,until
        import bambu,lan
        from inventory import change
        db=connect(self.record.path)
        self.addCleanup(db.close)
        change(db,"add",dict(name="A2",slot="A2",grams=924,tare=180,price=60,color="#000000",material="PLA"))
        task=dict(status=4,deviceId="TEST123",id=177,title="Repeated part",weight=195.87,
                  amsDetailMapping=[dict(ams=1,weight=195.87,filamentType="PLA")])
        with patch("bambu.exchange",return_value=dict(hits=[dict(task,id=176,weight=67),task])) as exchange:
            sock,stream=self.accept("expected")
            self.assertEqual(packet(stream)[0],16)
            sock.sendall(bytes([32,2,0,0]))
            kind,body=packet(stream)
            self.assertEqual(kind,130)
            sock.sendall(bytes([144,3])+body[:2]+bytes([0]))
            self.assertEqual(packet(stream)[0],48)
            publish(sock,dict(gcode_state="RUNNING",layer_num=1,total_layer_num=225,
                              subtask_id=177,ams=dict(tray_now=1)))
            until(lambda:self.device.read()["values"].get("cloudPlan",{}).get("grams")==195.87)
            exchange.assert_called_once_with("global",bambu.TASKS+"?limit=20&offset=0",token="dummy-code")
            values=lan.local_readings(self.device,self.record)["values"]
            self.assertEqual(values["forecast"]["after"],728.13)
            self.assertNotIn("forecast",self.device.read()["values"])

    def start_client(self):
        from unittest.mock import patch
        import bambu,lan
        port=self.listener.getsockname()[1]
        config=dict(mode="cloud",session="temporary",serial="TEST123")
        db=connect(self.record.path)
        self.addCleanup(db.close)
        def local(monitor,host,serial,token,tls,**kw):
            self.assertEqual(host,"us.mqtt.bambulab.com")
            self.assertTrue(tls.check_hostname)
            self.assertEqual(tls.verify_mode,ssl.CERT_REQUIRED)
            self.assertEqual(kw["username"],"u_123")
            tls.load_verify_locations(cafile=str(self.path/"expected.pem"))
            return start(monitor,"127.0.0.1",serial,token,tls,port=port,**kw)
        with patch.object(bambu.account,"broker",return_value=("us.mqtt.bambulab.com","u_123","dummy-code")),patch("lan.start",side_effect=local):
            stop,self.record,files=lan.session(self.device,self.record.path,db,config)
        self.addCleanup(stop)
        self.assertIsNone(files)
        self.assertEqual(self.device.read()["source"],"cloud")


class AndroidTransport(Transport):
    def start_client(self):
        from unittest.mock import patch
        from android.src.main.python import mobile
        self.device=mobile._monitor
        port=self.listener.getsockname()[1]
        config=dict(host="127.0.0.1",serial="TEST123",code="dummy-code",
                    pem=(self.path/"expected.pem").read_text())
        with patch("lan.start",side_effect=lambda *a,**kw:start(*a,port=port,**kw)):
            self.assertEqual(mobile.printer(self.record.path,json.dumps(config)),"")
        self.addCleanup(mobile.printer,self.record.path,"")
        self.record=mobile._recorder

    def test_report_and_subscription(self):
        from android.src.main.python import mobile
        super().test_report_and_subscription()
        self.assertNotIn("AC1234EF",mobile.readings())
        changes=json.loads(mobile.request(self.record.path,"/ams-preview","{}"))["changes"]
        self.assertEqual(changes[0]["slot"],"B1")


class DesktopPipe(TestCase):
    def test_code_and_shutdown(self):
        with TemporaryDirectory() as tmp, socket.create_server(("127.0.0.1",0)) as listener:
            listener.settimeout(10)
            root=Path(tmp)
            cert=root/"sim.pem"
            key=root/"sim.key"
            subprocess.run(["openssl","req","-newkey","rsa:2048","-nodes","-x509",
                            "-subj","/CN=printer","-addext","subjectAltName=IP:127.0.0.1","-days","1","-keyout",key,"-out",cert],
                           check=True,capture_output=True)
            env=dict(os.environ,SPOOL_DB=str(root/"isolated.sqlite"),SPOOL_CERT=str(cert),
                     SPOOL_HOST="127.0.0.1",SPOOL_SERIAL="TEST123",
                     SPOOL_MQTT_PORT=str(listener.getsockname()[1]))
            command=[sys.executable,str(Path(__file__).with_name("server.py")),"--desktop","--port","0"]
            with subprocess.Popen(command,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE) as proc:
                try:
                    code=b"example-only"
                    proc.stdin.write(code+b"\n")
                    proc.stdin.flush()
                    tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                    tls.load_cert_chain(cert,key)
                    conn,_=listener.accept()
                    conn.settimeout(5)
                    with tls.wrap_socket(conn,server_side=True) as sock, sock.makefile("rb") as stream:
                        kind,body=packet(stream)
                        self.assertEqual(kind,16)
                        self.assertIn(code,body)
                        sock.sendall(bytes([32,2,0,0]))
                        proc.stdin.close()
                        self.assertEqual(proc.wait(timeout=10),0)
                    logs=proc.stdout.read()+proc.stderr.read()
                    self.assertIn(b"SpoolPilot V2 - http://127.0.0.1:",logs)
                    self.assertNotIn(code,logs)
                finally:
                    if proc.poll() is None:
                        proc.terminate()


if __name__=="__main__":
    main()
