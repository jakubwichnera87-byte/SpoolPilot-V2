from unittest import TestCase
from inventory import connect,change,snapshot
from recovery import export,recover
from repair import review,proposed


class Repair(TestCase):
    def setUp(self):
        self.db=connect(":memory:")
        self.addCleanup(self.db.close)
        for i in [1,2]:
            change(self.db,"add",dict(name=f"Roll {i}",material="PLA",grams=1000,
                                      color="#123456",price=80,tare=100))
        for i,g in enumerate([335,665],1):
            change(self.db,"job",dict(title=f"Print {i}",rate=1,wh=100,request_id=f"job{i}",
                       usage=[dict(id=1,version=i,grams=g),dict(id=2,version=i,grams=5)]))
        self.data=dict(id=1,version=3,entries=[dict(job=i,revision=1,base=300*i,waste=2,extra=1.5)
                                               for i in [1,2]])
        self.backup=export(self.db)
        self.data["backup"]=recover(self.db,self.backup)["backup"]

    def test_preview_and_apply(self):
        state=snapshot(self.db)
        result=review(self.db,self.data)
        self.assertEqual(snapshot(self.db),state)
        self.assertEqual((result["before"],result["after"],result["stockAfter"]),(1000,921,79))
        self.assertEqual([r["new"] for r in result["rows"]],[307.5,613.5])
        self.data["preview"]=result["preview"]
        review(self.db,self.data,True)
        after=snapshot(self.db)
        self.assertEqual([r["grams"] for r in after["reels"]],[990,79])
        self.assertEqual([j["material_cost"] for j in after["jobs"]],[4948,2500])
        with self.assertRaises(ValueError):
            review(self.db,self.data,True)
        self.assertEqual(after,snapshot(self.db))

    def test_protect_measurements(self):
        change(self.db,"weigh",dict(id=1,version=3,gross=132))
        self.data["version"]=4
        preview=review(self.db,self.data)
        self.assertEqual(preview["stockAfter"],32)
        self.assertTrue(preview["measured"])
        self.data["preview"]=preview["preview"]
        with self.assertRaisesRegex(ValueError,"kopię"):
            review(self.db,self.data,True)
        self.data["backup"]=recover(self.db,export(self.db))["backup"]
        review(self.db,self.data,True)
        self.assertEqual(snapshot(self.db)["reels"][-1]["grams"],32)

    def test_atomic_and_stale(self):
        state=snapshot(self.db)
        self.data["preview"]=review(self.db,self.data)["preview"]
        for patch in [dict(base=590),dict(base=700),dict(job=1),dict(revision=2),dict(extra=-1)]:
            data=dict(self.data,entries=[self.data["entries"][0],dict(self.data["entries"][1],**patch)])
            with self.assertRaises(ValueError):
                review(self.db,data,True)
            self.assertEqual(snapshot(self.db),state)
        self.assertEqual(proposed(dict(base=1,waste=.5,extra=0)),100)
        self.assertEqual(proposed(dict(base=1,waste=1.5,extra=0)),102)
