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
