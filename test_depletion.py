from contextlib import closing
from unittest import TestCase

from inventory import change, connect, snapshot
from recovery import export, recover


class EmptyReel(TestCase):
    def setUp(self):
        self.db=connect(":memory:")
        self.addCleanup(self.db.close)
        self.reel=dict(name="Kamień", material="PLA", subtype="Matte", grams=1000, color="#111111",
                       price=56, tare=180, weighed=True)

    def consume(self,rid=1,used=970,failed="",**values):
        change(self.db,"add",{**self.reel,**values})
        change(self.db,"job",dict(id=rid,version=1,grams=used,wh=210,rate=1,
                                  request_id="print"+str(rid),title="Kształt",failed=failed))

    def empty(self,rid=1,learn=True):
        change(self.db,"depleted",dict(id=rid,version=2,learn=learn))

    def test_learn_per_variant_once_and_recover(self):
        self.consume()
        self.empty()
        with self.assertRaises(ValueError):
            self.empty()
        change(self.db,"add",self.reel)
        change(self.db,"add",dict(self.reel,subtype="Silk"))
        change(self.db,"add",dict(self.reel,material="PETG"))
        before=snapshot(self.db)
        petg,silk,fresh,empty=before["reels"]
        self.assertEqual(empty["grams"],0)
        self.assertEqual(before["jobs"][0]["grams"],970)
        self.assertEqual(fresh["calibration"],dict(samples=1,percent=3.093))
        self.assertEqual(empty["calibration"],fresh["calibration"])
        self.assertIsNone(petg["calibration"])
        self.assertIsNone(silk["calibration"])
        with closing(connect(":memory:")) as target:
            recover(target,export(self.db),True)
            self.assertEqual(snapshot(target),before)
        change(self.db,"correct",dict(id=1,usage=[dict(id=1,revision=1,grams=999)]))
        self.assertIsNone(snapshot(self.db)["reels"][-1]["calibration"])
        self.assertEqual(snapshot(self.db)["reels"][-1]["grams"],0)

    def test_weighted_samples(self):
        self.consume()
        self.empty()
        self.consume(2,used=480,grams=500)
        self.empty(2)
        self.assertEqual(snapshot(self.db)["reels"][0]["calibration"],dict(samples=2,percent=3.448))

    def test_guard_short_unweighed_failed_and_outliers(self):
        for i,opts in enumerate([dict(used=165,grams=166),dict(weighed=False),dict(failed="on"),
                                 dict(used=850)],1):
            self.consume(i,**opts)
            before=snapshot(self.db)
            with self.assertRaises(ValueError):
                self.empty(i)
            self.assertEqual(before,snapshot(self.db))
            self.empty(i,False)
            self.assertIsNone(snapshot(self.db)["reels"][0]["calibration"])

    def test_mounted_or_pending(self):
        self.consume(slot="A2")
        with self.assertRaisesRegex(ValueError,"odłącz"):
            self.empty(learn=False)
        self.consume(2)
        with self.db:
            self.db.execute("INSERT INTO runs(identity,title,phase,layer,layers,percent) VALUES('q','p','PAUSE',1,2,50)")
            self.db.execute("INSERT INTO feed_events(run_id,layer,slot,reel_id) VALUES(1,1,'A2',2)")
        with self.assertRaisesRegex(ValueError,"rozlicz"):
            self.empty(2)
