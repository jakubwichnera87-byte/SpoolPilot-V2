from unittest import TestCase
from telemetry import Monitor


class Reports(TestCase):
    def setUp(self):
        self.now = 0
        self.monitor = Monitor(lambda: self.now)
        self.monitor.connection("waiting")

    def send(self, **fields):
        self.monitor.update({"print":fields})
        return self.monitor.read()["values"]

    def test_partial_does_not_refresh_other_sensors(self):
        self.send(bed_temper="48.5", nozzle_temper=200)
        self.now = 20
        self.send(layer_num=5)
        self.now = 31
        self.assertEqual(self.send(command="pushall",result="success"),{"layer_num":5})
        self.assertEqual(self.monitor.read()["age"],11)
        self.now = 51
        self.assertEqual(self.monitor.read()["status"],"stale")

    def test_invalid_is_not_a_measurement(self):
        self.send(mc_percent=False,bed_temper="NaN",ams={},nozzle_temper=None)
        self.assertIsNone(self.monitor.read()["age"])
        self.assertEqual(self.send(mc_percent="0")["mc_percent"],0)

    def test_distinct_prints(self):
        self.send(gcode_state="RUNNING",subtask_id="a",layer_num=10,mc_percent=80)
        self.assertEqual(self.send(gcode_state="FINISH")["mc_percent"],100)
        self.send(gcode_state="PREPARE",subtask_id="b",layer_num=10)
        self.assertEqual(self.send(mc_percent=80)["mc_percent"],0)
        self.send(gcode_state="RUNNING",layer_num=1)
        self.assertEqual(self.send(gcode_state="PAUSE")["layer_num"],1)
        self.assertEqual(self.send(gcode_state="RUNNING",subtask_id="c")["layer_num"],0)

    def test_active_slot_and_external(self):
        unit = dict(id="1",tray=[dict(id="3",tray_type="ABS",remain=35,tag_uid="secret")])
        v = self.send(ams=dict(ams=[unit],tray_now="7"))
        self.assertEqual(v["active"],"B4")
        self.assertNotIn("secret",str(v))
        v = self.send(ams=dict(tray_now="254"),vt_tray=dict(tray_type="PETG"))
        self.assertEqual((v["active"],v["external"]["material"]),("EXT","PETG"))
        self.monitor.connection("offline")
        self.assertEqual(self.monitor.read()["values"],{})
        self.monitor.connection("waiting")
        self.assertIsNone(self.monitor.read()["age"])
