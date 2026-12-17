"""The recorded reel, not the current contents of a tray, owns its history."""
from unittest import TestCase

from capture import observe, pending
from inventory import connect, change, snapshot
from feeders import fingerprint
from telemetry import Monitor


class HistoryAssignment(TestCase):
    def setUp(self):
        self.db=connect(":memory:")
        self.addCleanup(self.db.close)
        self.reel=dict(name="PLA",material="PLA",grams=500,price=60,color="#123456",tare=120)
        for rid in (1,2):
            change(self.db,"add",dict(self.reel,slot="A"+str(rid)))
            with self.db:
                self.db.execute("INSERT INTO reel_tags VALUES(?,?)",(rid,fingerprint("ABCDEF0"+str(rid))))
        self.monitor=Monitor()

    def send(self,**fields):
        if self.monitor.update({"print":fields}):
            observe(self.db,"DEVICE01",self.monitor.read(private=True)["values"])

    def start(self,*trays):
        self.send(gcode_state="RUNNING",subtask_id="504",layer_num=1,total_layer_num=10,
                  ams=dict(tray_now="0",ams=[dict(id="0",tray=list(trays))]))

    def tray(self,number,**kw):
        return dict(dict(id=0,tray_type="PLA",tray_color="123456FF",tag_uid="ABCDEF0"+str(number)),**kw)

    def test_conflicting_tag_cannot_populate_default_debit_even_after_report_expires(self):
        now=0
        self.monitor=Monitor(lambda:now)
        self.start(self.tray(2))
        now=32
        self.send(gcode_state="RUNNING",layer_num=5,ams=dict(tray_now="0"))
        self.send(gcode_state="FINISH")
        run,=pending(self.db)
        self.assertEqual([(e["slot"],e["reel_id"]) for e in run["events"]],[("A1",None)])
        self.assertNotIn("ABCDEF02",str(run))
        self.assertEqual([r["grams"] for r in snapshot(self.db)["reels"]],[500,500])

    def test_dryer_over_ams_cannot_charge_same_shade_of_pla(self):
        self.start(self.tray(1,tray_type="PETG",tag_uid="00000000"))
        self.send(gcode_state="FINISH")
        run,=pending(self.db)
        self.assertEqual([(e["slot"],e["reel_id"],e["issue"]) for e in run["events"]],[("A1",None,"material")])
