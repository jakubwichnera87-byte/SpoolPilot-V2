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

    def test_disconnect_cannot_confirm_other_devices_print(self):
        self.monitor.connection("connecting",serial="DEVICE123")
        self.monitor.connection("waiting")
        self.send(gcode_state="RUNNING",subtask_id="0",subtask_name="Test")
        self.assertFalse(self.monitor.read()["unconfirmedPrint"])
        for status in ("offline","disabled"):
            self.monitor.connection(status)
            self.assertTrue(self.monitor.read()["unconfirmedPrint"])
            self.assertFalse(self.monitor.read()["values"])
        self.monitor.connection("connecting",serial="OTHER123")
        self.monitor.connection("waiting")
        self.send(gcode_state="IDLE")
        self.assertNotIn("DEVICE123",str(self.monitor.read()))
        self.assertTrue(self.monitor.read()["unconfirmedPrint"])
        with self.monitor.restore_window("test") as result:
            self.assertIsNone(result["ticket"])
        self.monitor.connection("connecting",serial="DEVICE123")
        self.monitor.connection("waiting")
        self.send(nozzle_temper=45)
        self.assertTrue(self.monitor.needs_full_report())
        self.send(gcode_state="FINISH")
        self.assertFalse(self.monitor.read()["unconfirmedPrint"])
        with self.monitor.restore_window("test") as result:
            self.assertTrue(result["ticket"])

    def test_sensor_only_refresh_does_not_confirm_active_job(self):
        self.assertTrue(self.monitor.needs_full_report())
        self.send(gcode_state="PAUSE")
        self.assertFalse(self.monitor.needs_full_report())
        self.now=30
        self.send(bed_temper=56)
        report=self.monitor.read()
        self.assertEqual(report["status"],"receiving")
        self.assertTrue(report["unconfirmedPrint"])
        self.assertTrue(self.monitor.needs_full_report())
        self.send(gcode_state="IDLE")
        self.assertFalse(self.monitor.read()["unconfirmedPrint"])
        self.monitor.connection("disabled")
        self.assertFalse(self.monitor.needs_full_report())
