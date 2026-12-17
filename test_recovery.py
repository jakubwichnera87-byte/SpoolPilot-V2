from contextlib import closing
from hashlib import sha256
import json
from unittest import TestCase

from inventory import connect, change, snapshot
from pairing import prepare
from recovery import export, recover, encode


class Recovery(TestCase):
    def setUp(self):
        self.db = connect(":memory:")
        self.addCleanup(self.db.close)
        self.reel = dict(name="Żółty",material="PLA",grams=1000,price=68.5,
                         color="#ffff00",tare=180,density=1.24,diameter=1.75,
                         barcode="0012345",memo="private",flow=0.975,pa=0,nominal=1000)
        change(self.db,"add",self.reel)
        change(self.db,"job",dict(id=1,version=1,title="Obudowa",grams=45.32,
                                   rate=1,wh=100,request_id="print-01",note="Zażółć"))
        change(self.db,"edit",dict(self.reel,id=1,version=2,grams=950))
        change(self.db,"dry",dict(id=1,version=3,minutes=30,temperature=41,request_id="timer"))
        change(self.db,"order",dict(id=1,version=3,quantity=3,grams=1000,request_id="plan"))
        change(self.db,"receive",dict(id=1,version=1,quantity=2,grams=1000,price=65,
                                       tare=180,request_id="partial"))
        change(self.db,"archive",dict(id=2,version=1))
        change(self.db,"delete",dict(id=3,version=1))
        self.identity = prepare(self.db)
        self.backup = export(self.db)

    def test_roundtrip(self):
        self.assertNotIn(self.identity,self.backup)
        self.assertNotIn("share_identity",self.backup)
        with closing(connect(":memory:")) as target:
            view = recover(target,self.backup)
            self.assertTrue(view["empty"])
            self.assertEqual(view["counts"],dict(reels=2,archive=1,jobs=1,drying=1,shopping=1,equipment=0,schedules=0,service_log=0,runs=0,feed_events=0))
            self.assertFalse(snapshot(target)["reels"])
            recover(target,self.backup,True)
            self.assertEqual(snapshot(self.db),snapshot(target))
            self.assertEqual(json.loads(json.loads(export(target))["content"])["tables"],
                             json.loads(json.loads(self.backup)["content"])["tables"])
            change(target,"add",self.reel)
            self.assertEqual(snapshot(target)["reels"][0]["id"],4)

    def test_mismatch_rolls_back_before_commit(self):
        with closing(connect(":memory:")) as target:
            target.execute("""CREATE TRIGGER mismatch AFTER INSERT ON jobs
                              BEGIN UPDATE jobs SET grams=grams+1 WHERE id=NEW.id; END""")
            with self.assertRaisesRegex(ValueError,"Wycofano"):
                recover(target,self.backup,True)
            self.assertEqual(snapshot(target)["jobs"],[])
            self.assertEqual(snapshot(target)["reels"],[])

    def test_no_overwrite(self):
        with closing(connect(":memory:")) as target:
            self.assertTrue(recover(target,self.backup)["empty"])
            change(target,"add",self.reel)
            before = snapshot(target)
            with self.assertRaises(ValueError):
                recover(target,self.backup,True)
            self.assertEqual(before,snapshot(target))
            change(target,"delete",dict(id=1,version=1))
            self.assertFalse(recover(target,self.backup)["empty"])

    def test_bad_checksum_or_reference(self):
        envelope = json.loads(self.backup)
        data = json.loads(envelope["content"])
        data["tables"]["archive"][0][0]=42
        envelope["content"] = encode(data)
        with closing(connect(":memory:")) as target:
            with self.assertRaisesRegex(ValueError,"kontrolna"):
                recover(target,encode(envelope),True)
            envelope["sha256"]=sha256(envelope["content"].encode()).hexdigest()
            with self.assertRaises(ValueError):
                recover(target,encode(envelope),True)
            self.assertFalse(snapshot(target)["reels"])

    def test_previous_format(self):
        envelope = json.loads(self.backup)
        content = json.loads(envelope["content"])
        del content["tables"]["usage_basis"]
        envelope.update(format="SpoolPilot-V2/17",content=encode(content))
        envelope["sha256"]=sha256(envelope["content"].encode()).hexdigest()
        with closing(connect(":memory:")) as target:
            recover(target,encode(envelope),True)
            self.assertEqual(snapshot(target),snapshot(self.db))
        del content["tables"]["run_plans"]
        envelope.update(format="SpoolPilot-V2/16",content=encode(content))
        envelope["sha256"]=sha256(envelope["content"].encode()).hexdigest()
        with closing(connect(":memory:")) as target:
            recover(target,encode(envelope),True)
            self.assertEqual(snapshot(target),snapshot(self.db))
        del content["tables"]["depletion"]
        envelope.update(format="SpoolPilot-V2/15",content=encode(content))
        envelope["sha256"]=sha256(envelope["content"].encode()).hexdigest()
        with closing(connect(":memory:")) as target:
            recover(target,encode(envelope),True)
            self.assertEqual(snapshot(target),snapshot(self.db))
        del content["tables"]["imported_plans"]
        envelope.update(format="SpoolPilot-V2/14",content=encode(content))
        envelope["sha256"]=sha256(envelope["content"].encode()).hexdigest()
        with closing(connect(":memory:")) as target:
            recover(target,encode(envelope),True)
            self.assertEqual(snapshot(target),snapshot(self.db))
        for table in ("stations","parked_feeds","run_stations","feed_issues"):
            del content["tables"][table]
        envelope.update(format="SpoolPilot-V2/13",content=encode(content))
        envelope["sha256"]=sha256(envelope["content"].encode()).hexdigest()
        with closing(connect(":memory:")) as target:
            recover(target,encode(envelope),True)
            self.assertEqual(snapshot(target),snapshot(self.db))
        del content["tables"]["weigh_guards"]
        envelope.update(format="SpoolPilot-V2/12",content=encode(content))
        envelope["sha256"]=sha256(envelope["content"].encode()).hexdigest()
        with closing(connect(":memory:")) as target:
            recover(target,encode(envelope),True)
            self.assertEqual(snapshot(target),snapshot(self.db))
        del content["tables"]["cost_defaults"]
        envelope.update(format="SpoolPilot-V2/11",content=encode(content))
        envelope["sha256"]=sha256(envelope["content"].encode()).hexdigest()
        with closing(connect(":memory:")) as target:
            recover(target,encode(envelope),True)
            self.assertEqual(snapshot(target),snapshot(self.db))
        del content["tables"]["dry_intervals"]
        envelope.update(format="SpoolPilot-V2/10",content=encode(content))
        envelope["sha256"]=sha256(envelope["content"].encode()).hexdigest()
        with closing(connect(":memory:")) as target:
            recover(target,encode(envelope),True)
            self.assertEqual(snapshot(target),snapshot(self.db))
        for table in ("order_details","refill_reels","reserves"):
            del content["tables"][table]
        envelope.update(format="SpoolPilot-V2/9",content=encode(content))
        envelope["sha256"]=sha256(envelope["content"].encode()).hexdigest()
        with closing(connect(":memory:")) as target:
            recover(target,encode(envelope),True)
            self.assertEqual(snapshot(target),snapshot(self.db))
        del content["tables"]["legacy_weighings"],content["tables"]["legacy_cloud"]
        envelope.update(format="SpoolPilot-V2/8",content=encode(content))
        envelope["sha256"]=sha256(envelope["content"].encode()).hexdigest()
        with closing(connect(":memory:")) as target:
            recover(target,encode(envelope),True)
            self.assertEqual(snapshot(target),snapshot(self.db))
        del content["tables"]["runs"],content["tables"]["feed_events"]
        envelope.update(format="SpoolPilot-V2/7",content=encode(content))
        envelope["sha256"]=sha256(envelope["content"].encode()).hexdigest()
        with closing(connect(":memory:")) as target:
            recover(target,encode(envelope),True)
            self.assertEqual(snapshot(target),snapshot(self.db))
        del content["tables"]["variants"]
        envelope.update(format="SpoolPilot-V2/6",content=encode(content))
        envelope["sha256"]=sha256(envelope["content"].encode()).hexdigest()
        with closing(connect(":memory:")) as target:
            recover(target,encode(envelope),True)
            self.assertEqual(snapshot(target),snapshot(self.db))
        del content["tables"]["feed_locks"], content["tables"]["reel_tags"]
        envelope.update(format="SpoolPilot-V2/5",content=encode(content))
        envelope["sha256"]=sha256(envelope["content"].encode()).hexdigest()
        with closing(connect(":memory:")) as target:
            recover(target,encode(envelope),True)
            self.assertEqual(snapshot(target),snapshot(self.db))
        del content["tables"]["energy"]
        previous=snapshot(self.db)
        previous["jobs"][0]["energy"]=None
        envelope.update(format="SpoolPilot-V2/4",content=encode(content))
        envelope["sha256"]=sha256(envelope["content"].encode()).hexdigest()
        with closing(connect(":memory:")) as target:
            recover(target,encode(envelope),True)
            self.assertEqual(snapshot(target),previous)
        for table in ("equipment","schedules","service_log"):
            del content["tables"][table]
        envelope.update(format="SpoolPilot-V2/3",content=encode(content))
        envelope["sha256"]=sha256(envelope["content"].encode()).hexdigest()
        with closing(connect(":memory:")) as target:
            recover(target,encode(envelope),True)
            self.assertEqual(snapshot(target),previous)
        del content["tables"]["imported_usage"]
        envelope.update(format="SpoolPilot-V2/2",content=encode(content))
        envelope["sha256"]=sha256(envelope["content"].encode()).hexdigest()
        with closing(connect(":memory:")) as target:
            recover(target,encode(envelope),True)
            self.assertEqual(snapshot(target),previous)
        del content["tables"]["material_details"]
        envelope.update(format="SpoolPilot-V2/1",content=encode(content))
        envelope["sha256"]=sha256(envelope["content"].encode()).hexdigest()
        with closing(connect(":memory:")) as target:
            recover(target,encode(envelope),True)
            reel=snapshot(target)["reels"][-1]
            self.assertEqual(reel["grams"],950)
            self.assertIsNone(reel["flow"])
            self.assertEqual(reel["memo"],"")

    def test_disconnect_and_obsolete_preview(self):
        from telemetry import Monitor
        from recovery import handle
        monitor=Monitor()
        with closing(connect(":memory:")) as target:
            def preview():
                return handle(target,"/preview",self.backup,monitor)
            first=preview()
            self.assertEqual(first["details"],dict(active=1,grams=950,favorites=0,openOrders=1,unfinished=0))
            monitor.connection("waiting")
            monitor.update(dict(print=dict(gcode_state="RUNNING",subtask_id=0)))
            monitor.connection("offline")
            self.assertIsNone(preview()["ticket"])
            with self.assertRaisesRegex(ValueError,"Druk w toku"):
                handle(target,"/recover",self.backup,monitor,first["ticket"])
            self.assertEqual(snapshot(target)["reels"],[])
            monitor.connection("waiting")
            monitor.update(dict(print=dict(mc_percent=60)))
            self.assertTrue(preview()["blocked"])
            monitor.update(dict(print=dict(gcode_state="FINISH")))
            with self.assertRaisesRegex(ValueError,"Ponów podgląd"):
                handle(target,"/recover",self.backup,monitor,first["ticket"])
            current=preview()
            # Two exports can share a timestamp on a low-resolution clock.
            with closing(connect(":memory:")) as other:
                change(other,"add",dict(self.reel,name="Inna szpula"))
                alternate=export(other)
            with self.assertRaisesRegex(ValueError,"Ponów podgląd"):
                handle(target,"/recover",alternate,monitor,current["ticket"])
            self.assertEqual(snapshot(target)["reels"],[])
            handle(target,"/recover",self.backup,monitor,current["ticket"])
            self.assertEqual(snapshot(target),snapshot(self.db))

    def test_legacy_and_v2_require_current_idle_signal(self):
        from telemetry import Monitor
        from recovery import handle
        now=[0]
        monitor=Monitor(lambda:now[0])
        sample=json.dumps(dict(spools=[dict(id=1,material="PLA",remaining_g=55)]))
        with closing(connect(":memory:")) as db:
            monitor.update(dict(print=dict(gcode_state="IDLE")))
            view=handle(db,"/legacy-preview",sample,monitor)
            self.assertTrue(view["document"])
            now[0]=31
            monitor.update(dict(print=dict(bed_temper=42)))
            self.assertIsNone(handle(db,"/legacy-preview",sample,monitor)["document"])
            with self.assertRaisesRegex(ValueError,"aktualnego"):
                handle(db,"/recover",view["document"],monitor,view["ticket"])
            monitor.update(dict(print=dict(gcode_state="PAUSE")))
            monitor.connection("offline")
            self.assertTrue(handle(db,"/legacy-preview",sample,monitor)["blocked"])
            self.assertEqual(snapshot(db)["reels"],[])

    def test_replace_checks_entire_target_and_rotates_mobile_identity(self):
        from telemetry import Monitor
        from recovery import handle, epoch
        monitor=Monitor()
        with closing(connect(":memory:")) as db:
            identity=prepare(db)
            change(db,"add",self.reel)
            with db:
                db.execute("INSERT INTO mobile_operations VALUES('sample','hash')")
            view=handle(db,"/preview",self.backup,monitor)
            safety=handle(db,"/preview",export(db),monitor)
            request=dict(document=self.backup,target=view["target"],proof=safety["proof"],confirm="ZASTĄP")
            def apply(**kwargs):
                return handle(db,"/replace",encode(dict(request,**kwargs)),monitor,view["ticket"])
            for invalid in [dict(confirm=""),dict(proof=view["proof"]),dict(document=export(db))]:
                with self.assertRaises(ValueError):
                    apply(**invalid)
            with db:
                db.execute("UPDATE material_details SET memo='edit'")
            with self.assertRaisesRegex(ValueError,"zmiana danych"):
                apply()
            with db:
                db.execute("UPDATE material_details SET memo='private'")
                db.execute("""CREATE TEMP TRIGGER fail BEFORE INSERT ON jobs
                              BEGIN SELECT RAISE(ABORT,'test'); END""")
            with self.assertRaisesRegex(ValueError,"Nie można"):
                apply()
            self.assertEqual(prepare(db),identity)
            self.assertEqual(epoch(db),"")
            self.assertEqual(handle(db,"/preview",export(db),monitor)["source"],view["target"])
            db.execute("DROP TRIGGER fail")
            self.assertTrue(apply()["restored"])
            self.assertTrue(epoch(db))
            self.assertNotEqual(prepare(db),identity)
            self.assertIsNone(db.execute("SELECT * FROM mobile_operations").fetchone())
            self.assertEqual(snapshot(db),snapshot(self.db))
            with self.assertRaises(ValueError):
                apply()

    def test_active_work_blocks_replacement(self):
        from telemetry import Monitor
        from recovery import handle
        monitor=Monitor()
        with closing(connect(":memory:")) as source:
            change(source,"add",self.reel)
            document=export(source)
        for expected in ["suszenie","druku LAN"]:
            view=handle(self.db,"/preview",document,monitor)
            safety=handle(self.db,"/preview",export(self.db),monitor)
            request=dict(document=document,target=view["target"],proof=safety["proof"],confirm="ZASTĄP")
            with self.assertRaisesRegex(ValueError,expected):
                handle(self.db,"/replace",encode(request),monitor,view["ticket"])
            if expected=="suszenie":
                with self.db:
                    self.db.execute("""INSERT INTO runs(identity,title,phase,layer,layers,percent)
                                       VALUES('id','task','RUNNING',10,20,50)""")
