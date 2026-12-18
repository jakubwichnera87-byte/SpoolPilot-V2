from contextlib import closing
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import patch
from android.src.main.python.phone import fetch

from telemetry import Monitor
from pairing import PhoneServer
from inventory import connect, change
from android.src.main.python.phone import remote


class ReadOnly(TestCase):
    def test_phone_with_cached_plan_after_pc_shutdown(self):
        from capture import Recorder
        from inventory import snapshot
        tmp=self.enterContext(TemporaryDirectory())
        root=Path(tmp)
        db=root/"server.sqlite"
        handset=root/"inventory.sqlite"
        with closing(connect(db)) as conn:
            change(conn,"add",dict(name="Blue Gray",slot="A2",material="PLA",grams=924,
                                   price=60,color="#333333",tare=180))
        subprocess.run(["openssl","req","-newkey","rsa:2048","-nodes","-x509","-days","1",
                        "-subj","/CN=test","-keyout","test.key","-out","test.pem"],
                       cwd=root,capture_output=True,check=True)
        monitor=Monitor()
        monitor.connection("waiting","DEVICE123")
        monitor.update(dict(print=dict(gcode_state="RUNNING",layer_num=1,total_layer_num=225,
                            subtask_id="11223344",mc_percent=2,ams=dict(tray_now=1))))
        with monitor.lock:
            monitor.file_key=(monitor.job,(),225)
            monitor.file_info=dict(plate=2,grams=195.87,layers=225,single=True,material="PLA")
        server_capture=Recorder(db,"DEVICE123")
        server_capture(monitor.read(private=True)["values"])
        with PhoneServer("127.0.0.1",0,root/"test.pem",root/"test.key",db,monitor,lambda:server_capture) as server:
            server.start()
            try:
                limited=json.loads(remote(tmp,"pair",server.access.invite()))
                self.assertIsNone(limited["printer"])
                self.assertNotIn("match",json.loads((root/"phone-session").read_text())["printer"] or {})
                from android.src.main.python import phone as client, mobile
                from capture import identity
                with patch.object(client,"fetch",side_effect=AssertionError("scope")):
                    self.assertFalse(client._fetch_plan(root,identity("DEVICE123","11223344")))
                with monitor.lock:
                    plan=monitor.file_info
                    monitor.file_info=None
                online=json.loads(remote(tmp,"pair",server.access.invite(telemetry=True)))
                self.assertNotIn("match",online["printer"])
                self.assertNotIn("11223344",str(online))
                self.assertNotIn("forecast",online["printer"]["values"])
                original=json.loads((root/"phone-session").read_text())
                with monitor.lock:
                    monitor.file_info=plan
                self.assertFalse(client._fetch_plan(root,identity("OTHER","11223344")))
                self.assertEqual(original,json.loads((root/"phone-session").read_text()))
                with patch.object(mobile,"_recorder",Recorder(handset,"DEVICE123")),patch.object(mobile,"_monitor",monitor):
                    mobile.widget()
                    self.assertTrue(client._background_lock.acquire(timeout=4))
                    client._background_lock.release()
                    self.assertEqual(json.loads(mobile.readings())["values"]["pairedPlan"],dict(slot="A2",after=728.13))
                    self.assertIsNone(client.saved_plan(root,identity("DEVICE123","11223344"),"A3"))
                    monitor.source="cloud"
                    monitor.cloud_plan=dict(slot="A2",grams=67,material="PLA")
                    self.assertNotIn("pairedPlan",json.loads(mobile.readings())["values"])
                    monitor.cloud_plan=None
                    monitor.source="lan"
                cached=json.loads((root/"phone-session").read_text())
                self.assertEqual(cached["printer"]["values"]["forecast"]["after"],728.13)
                self.assertEqual(cached["reels"],original["reels"])
                self.assertEqual(cached["receivedMs"],original["receivedMs"])
                self.assertNotIn("DEVICE123",(root/"phone-session").read_text())
                self.assertNotIn("match",server.readings())
            finally:
                server.shutdown()

        def last():
            result=json.loads(remote(tmp,"refresh",""))
            self.assertTrue(result["cached"])
            self.assertNotIn("match",result["printer"])
            self.assertEqual(result["reels"][0]["grams"],924)
            return result["printer"].get("phoneResult")

        self.assertIsNone(last())
        phone=Recorder(handset,"DEVICE123")
        other=Recorder(handset,"OTHER")
        first=dict(state="RUNNING",task="11223344",active="A2",layer_num=58,total_layer_num=225)
        other(first)
        other(dict(first,state="FINISH",layer_num=225))
        self.assertIsNone(last())
        phone(first)
        self.assertIsNone(last())
        phone(dict(first,state="FINISH",layer_num=225))
        self.assertEqual(last(),"finished")
        self.assertEqual(last(),"finished")
        from android.src.main.python import mobile
        device=Monitor()
        device.connection("waiting","DEVICE123")
        device.source="cloud"
        def notice():
            with patch.object(mobile,"_recorder",phone),patch.object(mobile,"_monitor",device):
                return json.loads(mobile.widget())["values"].get("forecast")
        device.update(dict(print=dict(gcode_state="FINISH",subtask_id="11223344")))
        self.assertEqual(notice(),dict(after=728.13,before=924.0,slot="A2",reel=1,cached=True))
        events=mobile.Outcomes()
        events.enable(True)
        for phase in ("RUNNING","FINISH","FINISH","IDLE"):
            events(dict(first,state=phase))
        with patch.object(mobile,"_recorder",phone),patch.object(mobile,"_outcomes",events):
            alert=json.loads(mobile.notification())
            self.assertEqual(alert["state"],"FINISH")
            self.assertEqual(alert["forecast"]["after"],728.13)
            self.assertNotIn("11223344",str(alert))
            self.assertEqual(json.loads(mobile.notification()),dict(state="",forecast=None))
        device.update(dict(print=dict(gcode_state="FINISH",subtask_id="11223345")))
        self.assertIsNone(notice())
        device.update(dict(print=dict(gcode_state="FINISH",subtask_id="11223344")))
        with closing(connect(handset)) as db_phone,closing(connect(db)) as db_server:
            self.assertFalse(snapshot(db_phone)["jobs"])
            self.assertEqual(snapshot(db_server)["reels"][0]["grams"],924)
            with db_phone:
                db_phone.execute("UPDATE runs SET phase='FAILED'")
            self.assertEqual(last(),"failed")
            self.assertIsNone(notice())
            with db_phone:
                db_phone.execute("UPDATE runs SET phase='FINISH'")
                db_phone.execute("INSERT INTO local_skips SELECT id FROM runs")
            self.assertEqual(last(),"review")
            self.assertIsNone(notice())
            with db_phone:
                db_phone.execute("DELETE FROM local_skips")
                db_phone.execute("UPDATE feed_events SET slot='A3'")
            self.assertEqual(last(),"review")
            self.assertIsNone(notice())

    def test_pairing_round_trip(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = root/"test.sqlite"
            with closing(connect(db)) as conn:
                item = dict(name="Test",material="PLA",grams=100,price=80,color="#123456",tare=10)
                change(conn,"add",item)
                change(conn,"add",item)
                change(conn,"archive",dict(id=2,version=1))
            subprocess.run(["openssl","req","-newkey","rsa:2048","-nodes","-x509","-days","1",
                            "-subj","/CN=test","-keyout","test.key","-out","test.pem"],
                           cwd=root,capture_output=True,check=True)
            monitor=Monitor(lambda:0)
            filament=dict(id=1,tray_type="PLA",tray_info_idx="GFA01",tray_color="9B9EA0FF",tag_uid="SECRET99")
            monitor.update(dict(print=dict(gcode_state="RUNNING",subtask_id="secret-id",subtask_name="secret-title",
                                mc_percent=57,total_layer_num=22,mc_remaining_time=16,ams=dict(tray_now="1",ams=[dict(id=0,tray=[filament])]))))
            with monitor.lock:
                monitor.file_key=(monitor.job,(),22)
                monitor.file_info=dict(plate=1,grams=41.27,layers=22)
            with PhoneServer("127.0.0.1",0,root/"test.pem",root/"test.key",db,monitor) as server:
                server.start()
                try:
                    link = server.access.invite()
                    fake = link.replace(server.access.fingerprint,"0"*64)
                    self.assertIn("error",json.loads(remote(tmp,"pair",fake)))
                    state = json.loads(remote(tmp,"pair",link))
                    self.assertEqual(len(state["reels"]),1)
                    self.assertNotIn("price",state["reels"][0])
                    self.assertNotIn("scaleToken",state["reels"][0])
                    self.assertIn("error",json.loads(remote(tmp,"pair",link)))
                    self.assertEqual(state,json.loads(remote(tmp,"refresh","")))
                    session = json.loads((root/"phone-session").read_text())["session"]
                    self.assertFalse(state["writable"])
                    from android.src.main.python.phone import widget
                    self.assertIsNone(json.loads(widget(tmp)))
                    with self.assertRaises(ValueError):
                        fetch(session,"telemetry")
                    with self.assertRaises(ValueError):
                        fetch(session,"shelf",dict(id=1,database=server.identity,
                                                   operation="test",before="",after="N"))
                    edit_link = server.access.invite(writable=True)
                    state = json.loads(remote(tmp,"pair",edit_link))
                    self.assertTrue(state["writable"])
                    with patch("android.src.main.python.phone.fetch",side_effect=OSError):
                        self.assertTrue(json.loads(remote(tmp,"refresh",""))["cached"])
                        queue = json.loads(remote(tmp,"queue",json.dumps(dict(id=1,after="A1"))))
                        self.assertEqual(len(queue["pending"]),1)
                        self.assertTrue(json.loads(remote(tmp,"sync",""))["cached"])
                    def lose_response(*args):
                        fetch(*args)
                        raise OSError("dropped")
                    with patch("android.src.main.python.phone.fetch",side_effect=lose_response):
                        self.assertTrue(json.loads(remote(tmp,"sync",""))["cached"])
                    synced = json.loads(remote(tmp,"sync",""))
                    self.assertEqual(synced["summary"],{"duplicate":1})
                    self.assertEqual(synced["reels"][0]["shelf"],"A1")
                    self.assertEqual(synced["pending"],[])
                    with closing(connect(db)) as conn:
                        self.assertEqual(conn.execute("SELECT version FROM reels WHERE id=1").fetchone()[0],2)
                    def call(action,**values):
                        return json.loads(remote(tmp,action,json.dumps(values)))
                    self.assertNotIn("tare",synced["reels"][0])
                    self.assertIn("error",call("weigh",id=1,gross="101.25"))
                    call("queue",id=1,after="C")
                    with closing(connect(db)) as conn:
                        change(conn,"edit",dict(item,id=1,version=2,shelf="B"))
                    conflict=call("sync")["pending"][0]
                    self.assertEqual(conflict["outcome"],"conflict")
                    self.assertIn("error",call("resolve",id=1,server="stale",operation=conflict["operation"]))
                    resolved=call("resolve",id=1,server="B",operation=conflict["operation"])
                    self.assertNotEqual(conflict["operation"],resolved["pending"][0]["operation"])
                    self.assertEqual(call("sync")["reels"][0]["shelf"],"C")
                    link=server.access.invite(weighing=True)
                    state=json.loads(remote(tmp,"pair",link))
                    self.assertTrue(state["weighing"])
                    self.assertFalse(state["writable"])
                    from android.src.main.python.phone import widget
                    self.assertIsNone(json.loads(widget(tmp)))
                    with self.assertRaises(ValueError):
                        fetch(session,"telemetry")
                    self.assertEqual(state["reels"][0]["tare"],10)
                    session=json.loads((root/"phone-session").read_text())["session"]
                    with self.assertRaises(ValueError):
                        fetch(session,"shelf",dict(id=1,database=server.identity,
                                                  operation="forbidden",before="C",after="D"))
                    for gross in ["bad","9.99","NaN","100.001"]:
                        self.assertIn("error",call("weigh",id=1,gross=gross))
                    with patch("android.src.main.python.phone.fetch",side_effect=OSError):
                        self.assertEqual(len(call("weigh",id=1,gross="100.25")["pending"]),1)
                    with closing(connect(db)) as conn:
                        change(conn,"job",dict(id=1,version=4,grams=5,rate=1,wh=100,title="Test",request_id="j"))
                    self.assertEqual(call("sync")["pending"][0]["outcome"],"conflict")
                    call("discard",id=1)
                    with patch("android.src.main.python.phone.clock_ms",return_value=0):
                        self.assertIn("Zmieniono zegar",call("weigh",id=1,gross="99.25")["error"])
                    stamp=call("weigh",id=1,gross="99.25")["pending"][0]["measuredMs"]
                    with patch("android.src.main.python.phone.fetch",side_effect=lose_response):
                        self.assertEqual(len(call("sync")["pending"]),1)
                    result=call("sync")
                    self.assertEqual(result["summary"],{"duplicate":1})
                    self.assertEqual(result["reels"][0]["grams"],89.25)
                    with closing(connect(db)) as conn:
                        self.assertEqual(conn.execute("SELECT COUNT(*) FROM measurements").fetchone()[0],1)
                        from datetime import datetime,timezone
                        recorded=conn.execute("SELECT created FROM measurements").fetchone()[0]
                        utc=datetime.fromisoformat(recorded).replace(tzinfo=timezone.utc)
                        self.assertEqual(round(utc.timestamp()*1000),stamp)
                    link=server.access.invite(writable=True,weighing=True)
                    state=json.loads(remote(tmp,"pair",link))
                    self.assertTrue(state["reels"][0]["scaleToken"])
                    with patch("android.src.main.python.phone.fetch",side_effect=OSError):
                        first=call("queue",id=1,after="D")["pending"][0]
                        both=call("weigh",id=1,gross="90.25")["pending"]
                        self.assertEqual(len(both),2)
                        self.assertIn("error",call("weigh",id=1,gross="91"))
                        self.assertIn("error",call("queue",id=1,after="E"))
                        self.assertIn("error",call("discard",id=1))
                        self.assertIn("error",call("discard",id=1,operation="stale"))
                        self.assertEqual(len(call("sync")["pending"]),2)
                    with patch("android.src.main.python.phone.fetch",side_effect=lose_response):
                        self.assertEqual(len(call("sync")["pending"]),2)
                    result=call("sync")
                    self.assertEqual(result["summary"],{"duplicate":1,"applied":1})
                    self.assertEqual((result["reels"][0]["grams"],result["reels"][0]["shelf"]),(80.25,"D"))
                    self.assertIn("error",call("discard",id=1,operation=first["operation"]))
                    second=call("weigh",id=1,gross="88")["pending"][0]
                    self.assertEqual(len(call("queue",id=1,after="E")["pending"]),2)
                    self.assertEqual(len(call("discard",id=1,operation=second["operation"])["pending"]),1)
                    self.assertEqual(call("sync")["reels"][0]["shelf"],"E")
                    call("weigh",id=1,gross="87")
                    call("queue",id=1,after="F")
                    with closing(connect(db)) as conn, conn:
                        conn.execute("UPDATE reels SET shelf='G',version=version+1 WHERE id=1")
                    result=call("sync")
                    self.assertEqual(result["summary"],{"conflict":1,"applied":1})
                    self.assertEqual(result["reels"][0]["grams"],77)
                    self.assertEqual(result["pending"][0]["after"],"F")
                    call("discard",id=1)
                    self.assertNotIn("memo",result["reels"][0])
                    self.assertIn("error",call("memo",id=1,after="Prywatna"))
                    restricted=json.loads((root/"phone-session").read_text())["session"]
                    with self.assertRaises(ValueError):
                        fetch(restricted,"memo",dict(id=1,database=server.identity,operation="other",
                                                     memo=True,before="",after="Prywatna"))
                    state=json.loads(remote(tmp,"pair",server.access.invite(notes=True)))
                    self.assertTrue(state["notes"])
                    self.assertFalse(state["writable"] or state["weighing"])
                    self.assertEqual(state["reels"][0]["memo"],"")
                    self.assertIn("error",call("queue",id=1,after="R"))
                    self.assertIn("error",call("memo",id=1,after="X"*1001))
                    body="Żółta próbka " + "🧵"*970
                    with patch("android.src.main.python.phone.fetch",side_effect=OSError):
                        self.assertEqual(len(call("memo",id=1,after=body)["pending"]),1)
                    with patch("android.src.main.python.phone.fetch",side_effect=lose_response):
                        self.assertTrue(call("sync")["cached"])
                    result=call("sync")
                    self.assertEqual(result["summary"],{"duplicate":1})
                    self.assertEqual(result["reels"][0]["memo"],body)
                    self.assertNotIn("memo",fetch(restricted,"inventory")["reels"][0])
                    call("memo",id=1,after="Korekta")
                    limited=json.loads(remote(tmp,"pair",server.access.invite(writable=True)))
                    self.assertNotIn("Korekta",json.dumps(limited))
                    self.assertNotIn("memo",limited["reels"][0])
                    self.assertEqual(call("sync")["summary"],{"denied":1})
                    link=server.access.invite(notes=True,writable=True,weighing=True)
                    json.loads(remote(tmp,"pair",link))
                    call("queue",id=1,after="H")
                    self.assertEqual(len(call("weigh",id=1,gross="86")["pending"]),3)
                    result=call("sync")
                    self.assertEqual(result["summary"],{"applied":3})
                    self.assertEqual(result["reels"][0]["memo"],"Korekta")
                    self.assertEqual(result["reels"][0]["shelf"],"H")
                    self.assertEqual(result["reels"][0]["grams"],76)
                    call("memo",id=1,after="Telefon")
                    with closing(connect(db)) as conn:
                        change(conn,"edit",dict(id=1,patch=dict(memo=dict(before="Korekta",after="Serwer"))))
                    pending,=call("sync")["pending"]
                    self.assertEqual(pending["outcome"],"conflict")
                    self.assertIn("error",call("resolve",id=1,operation=pending["operation"],server="Korekta"))
                    call("resolve",id=1,operation=pending["operation"],server="Serwer")
                    self.assertEqual(call("sync")["reels"][0]["memo"],"Telefon")
                    call("memo",id=1,after="")
                    self.assertEqual(call("sync")["reels"][0]["memo"],"")
                    # One acknowledgement, one lost response, one not yet sent.
                    call("queue",id=1,after="J")
                    call("memo",id=1,after="Sekret testowy")
                    queued=call("weigh",id=1,gross="85")["pending"]
                    def lose_note(*args):
                        response=fetch(*args)
                        if args[1]=="memo":
                            raise OSError("dropped")
                        return response
                    with patch("android.src.main.python.phone.fetch",side_effect=lose_note):
                        partial=call("sync")
                    self.assertEqual(partial["summary"],{"applied":1,"retry":1})
                    self.assertTrue(partial["cached"])
                    self.assertEqual([x["operation"] for x in partial["pending"]],
                                     [x["operation"] for x in queued[1:]])
                    receipt=partial["lastSync"]
                    self.assertEqual(receipt["total"],3)
                    self.assertEqual(receipt["items"],[dict(kind="shelf",id=1,outcome="applied"),
                                                       dict(kind="memo",id=1,outcome="retry")])
                    self.assertNotIn("Sekret",json.dumps(receipt))
                    reopened=call("refresh")
                    self.assertEqual(reopened["lastSync"],receipt)
                    self.assertEqual(reopened["pending"][0]["outcome"],"retry")
                    self.assertIsNone(reopened["pending"][1]["outcome"])
                    result=call("sync")
                    self.assertEqual(result["summary"],{"duplicate":1,"applied":1})
                    self.assertFalse(result["pending"])
                    self.assertEqual(result["reels"][0]["grams"],75)
                    def lose_read(*args):
                        if args[1]=="inventory":
                            raise OSError("dropped")
                        return fetch(*args)
                    call("memo",id=1,after="Inna")
                    with patch("android.src.main.python.phone.fetch",side_effect=lose_read):
                        result=call("sync")
                    self.assertTrue(result["cached"])
                    self.assertIn("Odśwież",result["error"])
                    self.assertEqual(result["summary"],{"applied":1})
                    self.assertFalse(result["pending"])
                    self.assertEqual(call("refresh")["reels"][0]["memo"],"Inna")
                    link=server.access.invite(telemetry=True)
                    state=json.loads(remote(tmp,"pair",link))
                    self.assertEqual(state["printer"]["values"]["mc_percent"],57)
                    self.assertFalse(state["writable"] or state["weighing"])
                    contents=(root/"phone-session").read_bytes()
                    report=widget(tmp)
                    self.assertEqual(json.loads(report)["time"],monitor.read()["time"])
                    self.assertEqual(json.loads(report)["etaMs"],monitor.read()["time"]+16*60000)
                    self.assertNotIn("secret",report.lower())
                    self.assertNotIn("digest",report)
                    self.assertEqual(json.loads(report)["values"]["platePlan"]["grams"],41.27)
                    self.assertEqual(json.loads(report)["values"]["slots"]["A2"]["colorName"],"Ash Gray")
                    self.assertEqual(json.loads(report)["values"]["active"],"A2")
                    self.assertEqual(contents,(root/"phone-session").read_bytes())
                    server.access.revoke()
                    self.assertEqual(json.loads(widget(tmp))["status"],"offline")
                    self.assertIn("error",json.loads(remote(tmp,"refresh","")))
                    self.assertFalse(json.loads(remote(tmp,"forget",""))["paired"])
                    self.assertFalse((root/"phone-session").exists())
                finally:
                    server.shutdown()


if __name__=="__main__":
    main()
