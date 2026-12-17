from contextlib import closing
from unittest import TestCase

from inventory import connect,change,snapshot
from recovery import export,recover
from stations import configure,current,check_device
from telemetry import Monitor


class Assignments(TestCase):
    def setUp(self):
        self.db=connect(":memory:")
        self.addCleanup(self.db.close)
        self.monitor=Monitor()
        self.a=dict(action="save",label="Drukarka A",model="A1",feeder="AMS Lite",
                    units=1,host="192.168.3.41",serial="DEVICE01")
        self.b=dict(self.a,label="Drukarka B",host="192.168.3.42",serial="DEVICE02")
        self.reel=dict(name="Czarny",material="PLA",grams=780,price=60,color="#000000",tare=120,slot="A1")
        self.save(self.a)
        self.save(self.b)
        change(self.db,"add",dict(self.reel,locked=True))
        self.select(2)
        change(self.db,"add",dict(self.reel,material="PETG"))

    def save(self,data):
        configure(self.db,data,self.monitor)

    def select(self,rid):
        self.save(dict(action="select",id=rid))

    def test_two_a1_slots_remain_independent(self):
        for rid in (1,2,1,2):
            self.select(rid)
            reels={r["id"]:r for r in snapshot(self.db)["reels"]}
            self.assertEqual(reels[rid]["slot"],"A1")
            self.assertEqual(reels[rid]["locked"],rid==1)
            other=reels[3-rid]
            self.assertIsNone(other["slot"])
            self.assertEqual(other["parked"]["slot"],"A1")
            with self.assertRaises(ValueError):
                change(self.db,"edit",dict(self.reel,id=3-rid,version=other["version"],slot="A2"))
        with self.assertRaises(ValueError):
            self.save(dict(action="remove",id=1))
        with self.assertRaises(ValueError):
            check_device(self.db,self.a["serial"])

    def test_restore_keeps_slots_but_drops_connection_details(self):
        document=export(self.db)
        for p in (self.a,self.b):
            for key in ("host","serial"):
                self.assertNotIn(p[key],str(document))
        with closing(connect(":memory:")) as target:
            recover(target,document,True)
            self.assertIsNone(current(target)["serial"])
            configure(target,dict(action="select",id=1),self.monitor)
            self.assertEqual(list(map(tuple,target.execute("SELECT id,slot FROM reels WHERE slot IS NOT NULL"))),[(1,"A1")])
            self.assertEqual(target.execute("SELECT reel_id FROM feed_locks").fetchone()[0],1)
            with self.assertRaises(ValueError):
                check_device(target,self.a["serial"])

    def test_pending_allows_only_address_recovery(self):
        with self.db:
            self.db.execute("INSERT INTO lan_inflight VALUES('test')")
        with self.assertRaises(ValueError):
            self.select(1)
        with self.assertRaises(ValueError):
            self.save(dict(self.b,id=2,serial="DEVICE99"))
        self.save(dict(self.b,id=2,host="192.168.3.99"))
        self.assertEqual(current(self.db)["host"],"192.168.3.99")
