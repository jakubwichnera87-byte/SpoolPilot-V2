import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from android.src.main.python.mobile import request


class MobileStore(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = str(Path(tmp.name)/"inventory.sqlite")

    def call(self,action,**kw):
        return json.loads(request(self.path,action,json.dumps(kw)))

    def test_paired_prediction_rejects_mismatched_first_material_after_restart(self):
        from contextlib import closing
        from android.src.main.python.phone import compatible_feed
        from capture import Recorder
        from inventory import connect
        sample=dict(task="12",state="RUNNING",layer_num=1,total_layer_num=225,active="A2")
        Recorder(self.path,"dev")(sample)
        Recorder(self.path,"dev")(dict(sample,layer_num=129,slots={"A2":dict(material="PETG HF",color="000000")}))
        Recorder(self.path,"dev")(dict(sample,layer_num=225,state="FINISH"))
        printer=dict(values=dict(forecast=dict(slot="A2",before=924,after=728.13)),feedCheck=dict(material="PLA",color="000000"))
        with closing(connect(self.path)) as db:
            self.assertFalse(compatible_feed(db,1,printer,b"test","sample"))
            printer["feedCheck"]["material"]="PETG"
            self.assertTrue(compatible_feed(db,1,printer,b"test","sample"))

    def test_independent_plan_can_veto_stale_pc_estimate_after_reopening(self):
        from contextlib import closing
        from android.src.main.python.phone import compatible_feed
        from capture import Recorder
        from inventory import connect
        printer=dict(values=dict(forecast=dict(slot="A2",before=924,after=728.13),total_layer_num=225,
                                 platePlan=dict(plate=2)),feedCheck=dict(material="PLA"))
        plan=dict(slot="A2",material="PLA",grams=195.87)
        plate=dict(grams=195.87,layers=225,single=True,plate=2)
        for key,(evidence,ok) in enumerate([
            (dict(cloudPlan=plan),True),
            (dict(cloudPlan=dict(plan,grams=67)),False),
            (dict(cloudPlan=dict(plan,material="PETG")),False),
            (dict(cloudPlan=dict(plan,slot="A3")),False),
            (dict(cloudPlan=dict(plan,slotGrams={"A2":160,"A3":35.87})),False),
            (dict(cloudPlan=dict(reason="conflict")),False),
            (dict(platePlan=plate),True),
            (dict(platePlan=dict(plate,plate=1)),False),
            (dict(platePlan=dict(plate,grams=67)),False),
            (dict(platePlan=dict(plate,single=False)),False),
            (dict(total_layer_num=110),False),
        ],1):
            with self.subTest(evidence=evidence):
                sample=dict(task=str(key),state="RUNNING",layer_num=1,total_layer_num=225,active="A2")
                Recorder(self.path,"dev")(dict(sample,**evidence))
                Recorder(self.path,"dev")(dict(task=str(key),state="FINISH"))
                with closing(connect(self.path)) as db:
                    self.assertEqual(compatible_feed(db,key,printer,b"test","sample"),ok)

    def test_ftps_approval_on_the_phone(self):
        from capture import Recorder
        self.call("/add",name="Rolka",material="PLA",slot="A2",grams=400,color="#111111",price=68,tare=210)
        record=Recorder(self.path,"mock-printer")
        record(dict(task="12",state="RUNNING",layer_num=1,total_layer_num=3,active="A2",
                    platePlan=dict(grams=25.88,plate=1,layers=3,single=True)))
        row,=self.call("/state")["runs"]
        result=self.call("/approve-run",run=row["id"],runRevision=row["revision"],id=1,slot="A2",version=1,grams=25.88)
        self.assertTrue(result["ok"])
        for _ in range(2):
            record(dict(task="12",state="FINISH",layer_num=3))
        state=self.call("/state")
        self.assertEqual(state["reels"][0]["grams"],374.12)
        self.assertEqual(len(state["jobs"]),1)

    def test_empty_on_phone(self):
        self.call("/add",name="Rolka",material="PETG",grams=500,color="#111111",price=68,tare=210,weighed=True)
        self.call("/job",id=1,version=1,title="Łuk",grams=480,wh=80,rate=1,request_id="print")
        self.assertTrue(self.call("/depleted",id=1,version=2,learn=True)["ok"])
        self.assertIn("error",self.call("/depleted",id=1,version=2,learn=True))
        reel,=self.call("/state")["reels"]
        self.assertEqual((reel["grams"],reel["calibration"]["percent"]),(0,4.167))

    def test_cloud_offline(self):
        from test_cloud import task
        report=self.call("/cloud-preview",**task())
        self.assertEqual([r["amount"] for r in report["rows"]],[3000,1500])
        self.assertTrue(self.call("/add",name="Rolka",material="PLA",grams=1000,
                                  color="#112233",price="65",tare=170)["ok"])
        self.assertTrue(self.call("/job",id=1,version=1,title="Cloud",grams=45,
                                  wh=0,rate=1,request_id="test",cloud=task())["ok"])
        self.assertIn("error",self.call("/cloud-preview",**task()))
        self.assertEqual(self.call("/state")["reels"][0]["grams"],955)

    def test_mobile_repair(self):
        self.call("/add",name="Rolka",material="PLA",grams=1000,color="#112233",price="65",tare=170)
        self.call("/job",id=1,version=1,title="Uchwyt",grams=125,wh=0,rate=1,request_id="mobile")
        doc=self.call("/backup")["document"]
        args=dict(id=1,version=2,entries=[dict(job=1,revision=1,base=100,waste=2,extra=1.5)])
        args["preview"]=self.call("/repair-preview",**args)["preview"]
        self.assertIn("error",self.call("/repair-apply",**args))
        args["backup"]=json.loads(request(self.path,"/preview",doc))["backup"]
        self.assertTrue(self.call("/repair-apply",**args)["applied"])
        self.assertEqual(self.call("/state")["reels"][0]["grams"],896.5)

    def test_mobile_printer_validation_and_restore_guard(self):
        from android.src.main.python import mobile
        for address in ("8.8.8.8","127.0.0.1","example.org"):
            invalid=dict(host=address,serial="DEVICE",code="secret",pem="invalid")
            error=mobile.printer(self.path,json.dumps(invalid))
            self.assertTrue(error)
            self.assertNotIn("secret",error)
        doc=self.call("/backup")["document"]
        preview=json.loads(request(self.path,"/preview",doc))
        from unittest.mock import patch
        from telemetry import Monitor
        self.enterContext(patch.object(mobile,"_monitor",Monitor()))
        mobile._monitor.connection("waiting")
        mobile._monitor.update({"print":{"gcode_state":"RUNNING","layer_num":2}})
        mobile._monitor.update({"print":{"subtask_name":"confidential","subtask_id":"private-123"}})
        self.assertNotIn("confidential",mobile.widget())
        self.assertNotIn("private-123",mobile.widget())
        self.assertTrue(json.loads(mobile.widget())["lan"])
        self.assertTrue(json.loads(request(self.path,"/preview",doc))["blocked"])
        self.assertIn("error",json.loads(request(self.path,"/recover",doc,ticket=preview["ticket"])))
        self.assertIn("error",self.call("/ams-preview"))
        mobile._monitor.connection("disabled")
        self.assertTrue(json.loads(mobile.readings())["unconfirmedPrint"])
        self.assertTrue(json.loads(request(self.path,"/preview",doc))["blocked"])

    def test_defaults_conflict_and_round_trip(self):
        data=dict(rate="1.2059",watts=150,price="69.95",revision=0)
        self.assertTrue(self.call("/cost-defaults",**data)["ok"])
        self.assertIn("error",self.call("/cost-defaults",**data))
        self.assertIn("error",self.call("/cost-defaults",rate=1,price=1,watts=1.5,revision=1))
        doc=self.call("/backup")["document"]
        new=self.path+"-target"
        preview=json.loads(request(new,"/preview",doc))
        self.assertTrue(json.loads(request(new,"/recover",doc,ticket=preview["ticket"]))["restored"])
        state=json.loads(request(new,"/state","{}"))
        self.assertEqual(state["defaults"],dict(rate=1.2059,watts=150,price=69.95,revision=1))

    def test_mobile_job(self):
        self.assertTrue(self.call("/add",name="Rolka",material="PLA",grams=1000,
                                  color="#112233",price="65",tare=170)["ok"])
        self.assertTrue(self.call("/job",id=1,version=1,title="Uchwyt",grams=125,
                                  wh=0,rate=1,request_id="mobile-test")["ok"])
        saved = self.call("/state")
        self.assertEqual(saved["reels"][0]["grams"],875)
        self.assertEqual(saved["jobs"][0]["title"],"Uchwyt")
        self.assertIn("error",self.call("/edit",id=1,version=1))
        self.assertTrue(self.call("/weigh",id=1,version=2,gross=170)["ok"])
        self.assertEqual(self.call("/state")["reels"][0]["grams"],0)

    def test_only_local_operations(self):
        for action in ("/slice","/telemetry","/read","/pair"):
            self.assertIn("error",self.call(action))
        self.assertIn("error",self.call("/add",name="x"*20000))
        self.assertFalse(self.call("/state")["reels"])

    def test_mobile_recovery(self):
        self.call("/add",name="Rolka",material="PLA",grams=1000,
                  color="#112233",price="65",tare=170)
        doc=self.call("/backup")["document"]
        new_path=self.path+"-new"
        preview=json.loads(request(new_path,"/preview",doc))
        self.assertTrue(preview["empty"])
        self.assertIn("error",json.loads(request(new_path,"/recover",doc)))
        self.assertTrue(json.loads(request(new_path,"/recover",doc,ticket=preview["ticket"]))["restored"])
        self.assertEqual(self.call("/state"),json.loads(request(new_path,"/state","{}")))

    def test_preview_legacy_does_not_replace_local_data(self):
        sample=dict(spools=[dict(id=12,material="PLA",label_weight=750,weight_used=20)],
                    cloud=dict(token="PRIVATE_TOKEN"))
        response=self.call("/legacy-preview",**sample)
        self.assertNotIn("PRIVATE_TOKEN",json.dumps(response))
        self.assertEqual(response["report"]["derived_mass"],1)
        self.assertEqual(self.call("/state")["reels"],[])
        self.call("/add",name="A",material="PLA",grams=100,price=10,tare=100,color="#ffffff")
        self.assertIsNone(self.call("/legacy-preview",**sample)["document"])
        result=json.loads(request(self.path,"/recover",response["document"]))
        self.assertIn("error",result)
        self.assertEqual(self.call("/state")["reels"][0]["grams"],100)

    def test_malformed_legacy(self):
        for data in [dict(spools=[]),dict(spools=[None]),dict(spools=[dict(id=1)]),
                     dict(prints=[dict(id=1,status=[])])]:
            self.assertIn("error",self.call("/legacy-preview",**data))
        self.assertFalse(self.call("/state")["reels"])

    def test_service_in_local_store(self):
        self.assertTrue(self.call("/equipment",name="A",meter=12.5)["ok"])
        self.assertTrue(self.call("/schedule",machine=1,revision=1,title="Test",period=10,baseline=0)["ok"])
        self.assertEqual(self.call("/state")["equipment"][0]["tasks"][0]["status"],"due")
        self.assertTrue(self.call("/service_done",machine=1,revision=2,task=1)["ok"])
        self.assertEqual(self.call("/state")["equipment"][0]["tasks"][0]["remaining"],10)

    def test_mobile_plates(self):
        from android.src.main.python.mobile import read_model
        from test_slices import project
        file=Path(self.path).with_suffix(".3mf")
        file.write_bytes(project({"Metadata/plate_1.gcode":"; filament used [g] = 20",
                                  "Metadata/plate_2.gcode":"; filament used [g] = 45.55"}))
        self.assertEqual(json.loads(read_model(file,-1))["plates"],[1,2])
        self.assertEqual(json.loads(read_model(file,2))["grams"],45.55)
        self.assertIn("error",json.loads(read_model(file,3)))

    def test_local_replacement_needs_preview_and_refresh(self):
        self.call("/add",name="Rolka",material="PLA",grams=1000,color="#112233",price="65",tare=170)
        doc=self.call("/backup")["document"]
        self.call("/job",id=1,version=1,title="Uchwyt",grams=125,wh=0,rate=1,request_id="mobile")
        safety=self.call("/backup")["document"]
        preview=json.loads(request(self.path,"/preview",doc))
        verified=json.loads(request(self.path,"/preview",safety))
        args=dict(document=doc,confirm="ZASTĄP",target=preview["target"],proof=verified["proof"])
        self.assertIn("error",self.call("/replace",ticket=verified["ticket"],**args))
        self.assertTrue(self.call("/replace",ticket=preview["ticket"],**args)["restored"])
        state=self.call("/state")
        self.assertEqual(state["reels"][0]["grams"],1000)
        self.assertEqual(state["jobs"],[])
        self.assertIn("error",self.call("/archive",id=1,version=1))
        self.assertTrue(json.loads(request(self.path,"/archive",'{"id":1,"version":1}',state["epoch"]))["ok"])


class AlertDelivery(TestCase):
    def setUp(self):
        from android.src.main.python.mobile import Outcomes
        self.events=Outcomes()

    def emit(self,state,key="job-1"):
        self.events(dict(task=key,state=state,name="private"))

    def test_silent_default_repeat_and_delay(self):
        self.emit("RUNNING")
        self.emit("FINISH")
        self.events.enable(True)
        self.assertEqual(self.events.take(),"")
        self.emit("FINISH")
        self.assertEqual(self.events.take(),"")
        for _ in range(2):
            for phase in ("RUNNING","PAUSE","RUNNING","FINISH","FINISH","IDLE"):
                self.emit(phase,"job-2")
        self.assertEqual(self.events.take(),"FINISH")
        self.assertEqual(self.events.take(),"")
        self.emit("RUNNING","job-2")
        self.emit("FAILED","job-2")
        self.assertEqual(self.events.take(),"")
        self.emit("RUNNING","job-3")
        self.emit("FAILED","job-3")
        self.assertEqual(self.events.take(),"FAILED")

    def test_unrelated_anonymous_and_disabled(self):
        self.events.enable(True)
        self.emit("PAUSE")
        self.emit("FAILED","job-9")
        self.assertEqual(self.events.take(),"")
        for phase in ("RUNNING","FINISH"):
            self.emit(phase,None)
        self.assertEqual(self.events.take(),"")
        self.emit("RUNNING")
        self.emit("FINISH")
        self.events.enable(False)
        self.assertEqual(self.events.take(),"")
        self.events.enable(True)
        self.emit("RUNNING","job-4")
        self.events.clear()
        self.emit("FAILED","job-4")
        self.assertEqual(self.events.take(),"")
