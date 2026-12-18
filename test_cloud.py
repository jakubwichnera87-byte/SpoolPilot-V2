from unittest import TestCase
from capture import observe
from cloud import slot_key,parse
from inventory import connect,change,snapshot
from recovery import export


def task():
    return dict(status=2,id=801,deviceId="PRIVATE123",title="Test Cloud",
                endTime="2026-01-01T14:00:00.500+01:00",costTime=3600,weight=45,
                amsDetailMapping=[dict(ams=0,weight=30),dict(ams=1,weight=15)])


class Delayed(TestCase):
    def setUp(self):
        self.db=connect(":memory:")
        self.addCleanup(self.db.close)
        for i in [1,2]:
            change(self.db,"add",dict(name="Reel",material="PLA",slot=f"A{i}",
                   grams=500,color="#667788",price=60,tare=100))
        self.job=dict(request_id="random",cloud=task(),title="Cloud",wh=10,rate=1,
                      usage=[dict(id=1,grams=30,version=1),dict(id=2,grams=15,version=1)])

    def record_ams(self,**options):
        from datetime import datetime,timezone
        with self.db:
            self.db.execute("UPDATE reels SET color='#000000'")
        for part in self.job["cloud"]["amsDetailMapping"]:
            part["filamentType"]="PLA"
        for layer,slot in enumerate(("A1","A2","A1"),1):
            data=dict(task="801",state="RUNNING",active=slot,layer_num=layer,total_layer_num=3,
                      slots={slot:dict(material="PLA",color="000000")})
            if layer==2:
                data.update(options)
            observe(self.db,"PRIVATE123",data)
        observe(self.db,"PRIVATE123",dict(task="801",state="FINISH",layer_num=3,total_layer_num=3))
        self.job["cloud"]["endTime"]=datetime.now(timezone.utc).isoformat()

    def test_identical_black_pla_cannot_swap_ams_amounts(self):
        self.record_ams()
        self.job["usage"][0]["grams"]=15
        self.job["usage"][1]["grams"]=30
        with self.assertRaisesRegex(ValueError,"AMS"):
            change(self.db,"job",self.job)
        self.assertFalse(snapshot(self.db)["jobs"])
        self.assertEqual([r["grams"] for r in snapshot(self.db)["reels"]],[500,500])

    def test_verified_split_uses_history_not_current_slot_order(self):
        self.record_ams()
        from cloud import preview
        rows=preview(self.db,self.job["cloud"])["rows"]
        self.assertEqual([r["observedReel"] for r in rows],[1,2])
        with self.db:
            self.db.execute("UPDATE reels SET slot='' WHERE id=1")
            self.db.execute("UPDATE reels SET slot='A1' WHERE id=2")
            self.db.execute("UPDATE reels SET slot='A2' WHERE id=1")
        self.assertEqual(preview(self.db,self.job["cloud"])["rows"],rows)
        change(self.db,"job",dict(self.job,observedSplit=True))
        self.assertEqual([r["grams"] for r in snapshot(self.db)["reels"]],[485,470])

    def test_unverified_slot_or_skip_cannot_leave_partial_suggestions(self):
        self.record_ams(unverified_slots=["A2"])
        self.assertFalse(any("observedReel" in row for row in parse(self.db,self.job["cloud"])["rows"]))
        with self.assertRaisesRegex(ValueError,"AMS"):
            change(self.db,"job",dict(self.job,observedSplit=True))

    def test_weighing_invalidates_draft_even_if_material_matches(self):
        self.record_ams()
        self.assertTrue(all("observedReel" in row for row in parse(self.db,self.job["cloud"])["rows"]))
        change(self.db,"weigh",dict(id=2,version=1,gross=580))
        self.job["usage"][1]["version"]=2
        with self.assertRaisesRegex(ValueError,"AMS"):
            change(self.db,"job",dict(self.job,observedSplit=True))
        self.assertFalse(snapshot(self.db)["jobs"])

    def test_skip_invalidates_split(self):
        self.record_ams(omitted=True)
        self.assertFalse(any("observedReel" in row for row in parse(self.db,self.job["cloud"])["rows"]))

    def test_black_reels_require_the_right_polymer_and_weight(self):
        with self.db:
            self.db.execute("UPDATE reels SET color='#000000'")
            self.db.execute("UPDATE reels SET material='PETG' WHERE id=2")
        first,second=self.job["cloud"]["amsDetailMapping"]
        first["targetFilamentType"]="PET-G"
        second["filamentType"]="PLA+"
        with self.assertRaisesRegex(ValueError,"PET-G"):
            change(self.db,"job",self.job)
        self.assertEqual([r["grams"] for r in snapshot(self.db)["reels"]],[500,500])
        self.assertFalse(snapshot(self.db)["jobs"])
        self.job["usage"][0]["grams"]=15
        self.job["usage"][1]["grams"]=30
        change(self.db,"job",self.job)
        self.assertEqual([r["grams"] for r in snapshot(self.db)["reels"]],[470,485])

    def test_inconsistent_cloud_report_does_not_debit_reel(self):
        self.job["cloud"]["amsDetailMapping"][0].update(filamentType="PLA",targetFilamentType="PETG")
        with self.assertRaisesRegex(ValueError,"PLA.*PETG"):
            change(self.db,"job",self.job)
        self.assertFalse(snapshot(self.db)["jobs"])

    def test_running_tasks_are_preview_only(self):
        from cloud import preview
        data=dict(task(),status=1,weight=85,amsDetailMapping=[dict(ams=0,weight=55),dict(ams=1,weight=30)])
        del data["endTime"]
        report=preview(self.db,data)
        self.assertTrue(report["running"])
        self.assertEqual([(r["slot"],r["amount"]) for r in report["rows"]],[("A1",5500),("A2",3000)])
        with self.assertRaises(ValueError):
            preview(self.db,dict(data,weight=50))
        with self.assertRaises(ValueError):
            change(self.db,"job",dict(self.job,cloud=data))
        self.assertFalse(snapshot(self.db)["jobs"])

    def test_cloud_keys(self):
        for flat,pair in [(0,(0,0)),(1,(0,1)),(4,(1,0)),(129,(129,0)),(516,(129,0)),
                          (253,(254,0)),(254,(255,0)),(255,(255,0)),(-1,(-1,-1))]:
            self.assertEqual(slot_key(dict(ams=flat)),pair)
        self.assertEqual(slot_key(dict(ams=3,amsId=0,slotId=0)),(0,3))
        self.assertEqual(slot_key(dict(ams=1,amsId=2,slotId=3)),(2,3))
        self.assertEqual(slot_key(dict(amsId=2)),(-1,-1))

    def test_late_arrival_and_correction(self):
        for i,time in enumerate(["2026-01-01T13:00:00.501Z","2026-01-01 13:00:00.500"],1):
            change(self.db,"weigh",dict(id=i,version=1,gross=600))
            with self.db:
                self.db.execute("UPDATE measurements SET created=? WHERE reel_id=?",(time,i))
            self.job["usage"][i-1]["version"]=2
        preview=parse(self.db,task())
        self.assertEqual(preview["protected"],[1])
        self.assertEqual([x["slot"] for x in preview["rows"]],["A1","A2"])
        change(self.db,"job",self.job)
        self.assertEqual([r["grams"] for r in snapshot(self.db)["reels"]],[485,500])
        change(self.db,"correct",dict(id=1,usage=[dict(id=1,grams=32,revision=1),dict(id=2,grams=12,revision=1)]))
        self.assertEqual([r["grams"] for r in snapshot(self.db)["reels"]],[488,500])
        self.assertNotIn("PRIVATE123",export(self.db))
        with self.assertRaises(ValueError):
            change(self.db,"job",self.job)
        observe(self.db,"PRIVATE123",dict(task="801",state="RUNNING"))
        self.assertFalse(snapshot(self.db)["runs"])

    def test_lan_precedes_cloud(self):
        for phase in ["RUNNING","FINISH"]:
            observe(self.db,"PRIVATE123",dict(task="801",state=phase))
        self.assertEqual(parse(self.db,task())["lan"],1)
        change(self.db,"job",self.job)
        self.assertFalse(snapshot(self.db)["runs"])
        self.assertEqual(len(snapshot(self.db)["jobs"]),1)

    def test_invalid_report_no_writes(self):
        for patch in [dict(status=1),dict(endTime=""),dict(weight=44),dict(amsDetailMapping=[None]),dict(id=0)]:
            with self.assertRaises(ValueError):
                change(self.db,"job",dict(self.job,cloud=dict(task(),**patch)))
        self.job["usage"][0]["grams"]=20
        with self.assertRaises(ValueError):
            change(self.db,"job",self.job)
        self.assertFalse(snapshot(self.db)["jobs"])


class MissingFinish(TestCase):
    def setUp(self):
        import bambu
        from telemetry import Monitor
        from unittest.mock import patch
        from datetime import datetime,timezone
        self.db=connect(":memory:")
        self.addCleanup(self.db.close)
        self.monitor=Monitor()
        self.monitor.connection("waiting","PRIVATE123")
        self.monitor.update(dict(print=dict(gcode_state="RUNNING",subtask_id="801",mc_percent=47)))
        change(self.db,"add",dict(name="A2",slot="A2",grams=924,tare=180,price=60,color="#000000",material="PLA"))
        observe(self.db,"PRIVATE123",dict(task="801",state="RUNNING",layer_num=45,total_layer_num=225,
                                          active="A2",name="Repeated part"))
        with self.db:
            self.db.execute("UPDATE runs SET started='2026-01-01 10:00:00'")
        self.enterContext(patch.object(bambu,"account",bambu.Account()))
        self.enterContext(patch.object(bambu,"Timer"))
        self.exchange=self.enterContext(patch("bambu.exchange"))
        self.key=bambu.account.store("global","ready","dummy-token")["session"]
        self.row=dict(task(),endTime=datetime.now(timezone.utc).isoformat(),weight=195.87,
                      amsDetailMapping=[dict(ams=1,weight=195.87,filamentType="PLA")])
        self.reload()

    def reload(self,**changes):
        import bambu
        self.exchange.return_value=dict(hits=[dict(self.row,**changes)])
        self.task=bambu.account.call(dict(action="tasks",session=self.key,serial="PRIVATE123"))["tasks"][0]
        self.action=dict(request_id="random",cloud=self.task,title="Repeated part",wh=10,rate=1,
                         usage=[dict(id=1,version=1,grams=195.87)])

    def test_only_exact_live_task_gets_its_progress(self):
        from cloud import preview
        active=dict(self.task,status=1)
        self.assertEqual(preview(self.db,active,self.monitor)["progress"],47)
        for edit in (dict(id="802"),dict(deviceId="OTHER"),dict(id=None)):
            self.assertNotIn("progress",preview(self.db,dict(active,**edit),self.monitor))
        self.monitor.connection("offline")
        self.assertNotIn("progress",preview(self.db,active,self.monitor))

    def test_missing_finish_explicit_consent_and_no_second_debit(self):
        from recovery import recover
        from contextlib import closing
        with self.assertRaisesRegex(ValueError,"Bieżący"):
            parse(self.db,self.task,self.monitor)
        self.monitor.connection("offline")
        revision=parse(self.db,self.task,self.monitor)["resume"]
        with self.assertRaisesRegex(ValueError,"ponownie"):
            change(self.db,"job",self.action,monitor=self.monitor)
        self.action["confirmCloudFinish"]=revision
        change(self.db,"job",self.action,monitor=self.monitor)
        observe(self.db,"PRIVATE123",dict(task="801",state="FINISH"))
        with self.assertRaisesRegex(ValueError,"historii"):
            change(self.db,"job",self.action,monitor=self.monitor)
        self.assertEqual(tuple(self.db.execute("SELECT phase,percent,job_id FROM runs").fetchone()),("FINISH",100,1))
        document=export(self.db)
        self.assertNotIn(self.task["receipt"],document)
        with closing(connect(":memory:")) as copy:
            recover(copy,document,True)
            state=snapshot(copy)
            self.assertEqual(state["reels"][0]["grams"],728.13)
            self.assertEqual(len(state["jobs"]),1)
            self.assertFalse(state["runs"])

    def test_missing_finish_cannot_use_edited_old_unverified_or_expired_report(self):
        from bambu import account
        self.monitor.connection("disabled")
        for edit in (dict(receipt=None),dict(weight=199),dict(title="Changed")):
            with self.assertRaisesRegex(ValueError,"świeży"):
                parse(self.db,dict(self.task,**edit),self.monitor)
        old=self.task
        self.reload(endTime="2025-01-01T10:00:00Z",startTime=None)
        with self.assertRaisesRegex(ValueError,"świeży"):
            parse(self.db,old,self.monitor)
        with self.assertRaisesRegex(ValueError,"Data"):
            parse(self.db,self.task,self.monitor)
        self.reload()
        account.forget(self.key)
        with self.assertRaisesRegex(ValueError,"świeży"):
            parse(self.db,self.task,self.monitor)
        self.assertFalse(snapshot(self.db)["jobs"])

    def test_changed_run_and_failure_prevent_settlement(self):
        self.monitor.connection("disabled")
        self.action["confirmCloudFinish"]=parse(self.db,self.task,self.monitor)["resume"]
        for phase in ("PAUSE","FAILED"):
            observe(self.db,"PRIVATE123",dict(task="801",state=phase,layer_num=53))
            with self.assertRaises(ValueError):
                change(self.db,"job",self.action,monitor=self.monitor)
        self.assertEqual(snapshot(self.db)["reels"][0]["grams"],924)
