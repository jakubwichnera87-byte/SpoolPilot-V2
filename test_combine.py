from contextlib import closing
from unittest import TestCase
import json

from inventory import connect, change, snapshot
from recovery import export, recover, handle, fingerprint
from telemetry import Monitor


class Combine(TestCase):
    def setUp(self):
        self.db=connect(":memory:")
        self.addCleanup(self.db.close)
        self.monitor=Monitor()
        self.base=dict(name="Rolka",material="PLA",grams=610,color="#abcdef",
                       tare=184.25,price=80,memo="Próba")
        change(self.db,"add",self.base)
        change(self.db,"add",dict(self.base,name="B",slot="A1",locked=True,
                                   price=100,barcode="007",memo="Druga",subtype="Matte"))
        self.ids=dict(keep=dict(id=1,version=1),duplicate=dict(id=2,version=1),gross="625.26")

    def preview(self):
        return handle(self.db,"/combine-preview",json.dumps(self.ids),self.monitor)

    def apply(self,token,confirmed=True):
        return handle(self.db,"/combine-apply",json.dumps(dict(self.ids,confirmed=confirmed,token=token)),self.monitor)

    def test_move_references_and_retain_job_cost(self):
        db=self.db
        change(db,"job",dict(id=2,version=1,grams=30,title="A",request_id="a",wh=0,rate=1))
        self.ids["duplicate"]["version"]=2
        change(db,"order",dict(id=2,version=2,quantity=2,grams=1000,request_id="order"))
        with db:
            db.execute("INSERT INTO reel_tags VALUES(2,?)",("x"*64,))
            db.execute("INSERT INTO imported_usage VALUES(1,2,1,0)")
            db.execute("INSERT INTO receipts(reel_id,order_id,refill) VALUES(2,1,1)")
            db.execute("INSERT INTO legacy_weighings VALUES(2,'2025-01-03T00:00:00Z')")
            db.execute("INSERT INTO drying(reel_id,status) VALUES(2,'finished')")
            db.execute("""INSERT INTO runs(identity,title,phase,layer,layers,percent,finished)
                          VALUES('X','A','FINISH',2,2,100,'2025-02-01')""")
            db.execute("INSERT INTO feed_events(run_id,layer,slot,reel_id) VALUES(1,1,'A1',2)")
        before=fingerprint(db)
        view=self.preview()
        self.assertEqual(view["jobs"],1)
        self.assertEqual(before,fingerprint(db))
        self.apply(view["token"])
        state=snapshot(db)
        reel,=state["reels"]
        self.assertEqual((reel["grams"],reel["slot"],reel["version"]),(441.01,"A1",2))
        self.assertEqual((reel["barcode"],reel["memo"],reel["subtype"]),("007","Próba\nDruga","Matte"))
        self.assertTrue(reel["tagged"] and reel["locked"])
        self.assertEqual(state["jobs"][0]["material_cost"],300)
        self.assertEqual(db.execute("SELECT source FROM shopping").fetchone()[0],1)
        for table in ("usage","imported_usage","receipts","drying","feed_events","legacy_weighings"):
            self.assertEqual(db.execute(f"SELECT reel_id FROM {table}").fetchone()[0],1)
        change(db,"correct",dict(id=1,usage=[dict(id=1,revision=2,grams=15)]))
        self.assertEqual(snapshot(db)["reels"][0]["grams"],441.01)
        with closing(connect(":memory:")) as target:
            recover(target,export(db),True)
            self.assertEqual(snapshot(target),snapshot(db))
        with self.assertRaises(ValueError):
            self.apply(view["token"])

    def test_confirmation_stale_and_offline(self):
        token=self.preview()["token"]
        with self.assertRaises(ValueError):
            self.apply(token,False)
        self.ids["gross"]=700
        with self.assertRaises(ValueError):
            self.apply(token)
        self.ids["gross"]="625.26"
        self.monitor.connection("offline")
        before=fingerprint(self.db)
        with self.assertRaises(ValueError):
            self.apply(token)
        self.assertEqual(before,fingerprint(self.db))
        self.monitor.connection("disabled")
        change(self.db,"order",dict(id=1,version=1,quantity=1,grams=500,request_id="order"))
        with self.assertRaises(ValueError):
            self.apply(token)

    def test_stale_preview_cannot_bypass_anonymous_print_guard(self):
        token=self.preview()["token"]
        with self.db:
            self.db.execute("INSERT INTO lan_inflight VALUES(?)",("x"*64,))
        with self.assertRaisesRegex(ValueError,"druku LAN"):
            self.apply(token)
        self.assertEqual(len(snapshot(self.db)["reels"]),2)

    def test_conflicts(self):
        db=self.db
        with db:
            db.executemany("INSERT INTO reel_tags VALUES(?,?)",[(1,"a"*64),(2,"b"*64)])
        with self.assertRaisesRegex(ValueError,"RFID"):
            self.preview()
        with db:
            db.execute("DELETE FROM reel_tags")
        change(db,"job",dict(usage=[dict(id=i,version=1,grams=20) for i in (1,2)],
                             title="Para",request_id="multi",wh=0,rate=1))
        for key in ("keep","duplicate"):
            self.ids[key]["version"]=2
        with self.assertRaisesRegex(ValueError,"tym samym wydruku"):
            self.preview()
