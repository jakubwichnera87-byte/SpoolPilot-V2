from contextlib import closing
from unittest import TestCase
import json

from inventory import connect, change, snapshot
from recovery import preview_legacy, recover, export


class Service(TestCase):
    def setUp(self):
        self.db=connect(":memory:")
        self.addCleanup(self.db.close)
        self.data=dict(printer_config=dict(id=7,name="Studio",total_print_hours=62.5,serial_number="secret"),
            maintenance_items=[
                dict(id=1,printer_id=7,name="A",interval_hours=50,last_performed_hours=20),
                dict(id=2,printer_id=7,name="B",interval_hours=50,last_performed_hours=0),
                dict(id=1,printer_id=8,name="C",interval_hours=30,last_performed_hours=5)],
            maintenance_logs=[dict(maintenance_item_id=1,printer_id=8,item_name="C",hours_at_maintenance=5,
                                   performed_at="2025-02-01 10:00:00",notes="Test")])

    def machines(self):
        return snapshot(self.db)["equipment"]

    def load(self):
        staged=preview_legacy(self.db,json.dumps(self.data))
        self.assertNotIn("secret",staged["document"])
        self.assertEqual(staged["report"]["unknown_meters"],1)
        self.assertFalse(self.machines())
        recover(self.db,staged["document"],True)

    def test_isolation_and_unknown_meter(self):
        self.load()
        a,b=self.machines()
        self.assertEqual([(t["remaining"],t["status"]) for t in a["tasks"]],[(7.5,"soon"),(-12.5,"due")])
        self.assertEqual(a["logs"],[])
        self.assertEqual(b["logs"][0]["task"],b["tasks"][0]["id"])
        self.assertEqual(b["tasks"][0]["status"],"unknown")
        with self.assertRaises(ValueError):
            change(self.db,"service_done",dict(machine=1,revision=1,task=3))
        with self.assertRaises(ValueError):
            change(self.db,"meter",dict(machine=2,revision=1,meter=4))
        change(self.db,"meter",dict(machine=2,revision=1,meter=35))
        self.assertEqual(self.machines()[1]["tasks"][0]["remaining"],0)

    def test_revision_and_recovery(self):
        change(self.db,"equipment",dict(name="Mk2",meter=100.25))
        change(self.db,"schedule",dict(machine=1,revision=1,title="Oś",period=25.5,baseline=75))
        action=dict(machine=1,revision=2,task=1,notes="Wymiana")
        change(self.db,"service_done",action)
        with self.assertRaises(ValueError):
            change(self.db,"service_done",action)
        change(self.db,"reschedule",dict(machine=1,revision=3,task=1,period=10))
        change(self.db,"meter",dict(machine=1,revision=4,meter=105.251))
        device=self.machines()[0]
        self.assertEqual(len(device["logs"]),1)
        self.assertEqual(device["tasks"][0]["remaining"],4.999)
        with closing(connect(":memory:")) as target:
            recover(target,export(self.db),True)
            self.assertEqual(snapshot(target)["equipment"],self.machines())

    def test_invalid_actions_atomic(self):
        self.load()
        before=self.machines()
        for action,args in [("meter",dict(meter=1)),("schedule",dict(title="A",period=0,baseline=0)),
                            ("schedule",dict(title="A",period=1,baseline=63)),
                            ("service_done",dict(task=1,notes="a"*1001))]:
            with self.assertRaises(ValueError):
                change(self.db,action,dict(machine=1,revision=1,**args))
        self.assertEqual(before,self.machines())
