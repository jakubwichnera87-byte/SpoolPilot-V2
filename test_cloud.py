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
