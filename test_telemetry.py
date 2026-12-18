from unittest import TestCase
from unittest.mock import patch
from telemetry import Monitor


class Reports(TestCase):
    def setUp(self):
        self.now = 0
        self.monitor = Monitor(lambda: self.now)
        self.monitor.connection("waiting")

    def send(self, **fields):
        self.monitor.update({"print":fields})
        return self.monitor.read()["values"]

    def test_ams_lite_empty_or_duplicate_positions_keep_neighbours_and_job(self):
        trays=[dict(id=str(n)) for n in range(4)]
        trays[1].update(tray_type="PLA",tray_color="334455FF",remain=100)
        frame=dict(ams=dict(tray_now="1",ams=[dict(id="0",tray=trays)]),
                   subtask_id="101",gcode_state="RUNNING",layer_num=4)
        sample=self.send(**frame)
        self.assertEqual(list(sample["slots"]),["A2"])
        self.assertEqual(sample["active"],"A2")
        self.assertNotIn("unverified_slots",sample)
        self.assertEqual(self.monitor.read(private=True)["values"]["unverified_slots"],["A1","A3","A4"])
        trays.append(dict(id="1",tray_type="PETG"))
        sample=self.send(**dict(frame,layer_num=5))
        self.assertEqual(sample["slots"],{})
        self.assertEqual(sample["layer_num"],5)
        self.assertIn("A2",self.monitor.read(private=True)["values"]["unverified_slots"])
        self.assertEqual(self.send(gcode_state="FINISH")["state"],"FINISH")

    def test_partial_does_not_refresh_other_sensors(self):
        self.send(bed_temper="48.5", nozzle_temper=200)
        self.now = 20
        self.send(layer_num=5)
        self.now = 31
        self.assertEqual(self.send(command="pushall",result="success"),{"layer_num":5})
        self.assertEqual(self.monitor.read()["age"],11)
        self.now = 51
        self.assertEqual(self.monitor.read()["status"],"stale")

    def test_heater_targets_expire_and_cannot_complete_or_follow_a_job(self):
        frame=dict(subtask_id="first",gcode_state="RUNNING",layer_num=18,total_layer_num=18,
                   nozzle_temper=95,bed_temper=40,mc_remaining_time=8)
        self.assertNotIn("cooling",self.send(**frame))
        self.assertNotIn("cooling",self.send(nozzle_target_temper=0))
        snapshot=self.send(bed_target_temper="0")
        self.assertTrue(snapshot["cooling"])
        self.assertNotIn("mc_remaining_time",snapshot)
        self.assertIsNone(self.monitor.read()["etaMs"])
        self.assertEqual(self.monitor.read(private=True)["values"]["state"],"RUNNING")
        self.assertNotIn("cooling",self.send(nozzle_target_temper=200))
        self.assertTrue(self.send(nozzle_target_temper=0)["cooling"])
        self.assertNotIn("cooling",self.send(bed_target_temper=False))
        self.assertTrue(self.send(bed_target_temper=0)["cooling"])
        self.now=31
        self.assertNotIn("cooling",self.send(**frame))
        self.assertTrue(self.send(bed_target_temper=0,nozzle_target_temper=0)["cooling"])
        self.assertNotIn("cooling",self.send(**dict(frame,subtask_id="second")))
        self.assertNotIn("cooling",self.send(gcode_state="FINISH",bed_target_temper=0,nozzle_target_temper=0))

    def test_invalid_is_not_a_measurement(self):
        self.send(mc_percent=False,bed_temper="NaN",ams={},nozzle_temper=None)
        self.assertIsNone(self.monitor.read()["age"])
        self.assertEqual(self.send(mc_percent="0")["mc_percent"],0)

    def test_job_metadata_and_command_echo_do_not_refresh_or_finish_print(self):
        self.assertFalse(self.monitor.update({"print":{"subtask_id":"a"}}))
        self.assertEqual(self.monitor.read()["status"],"waiting")
        self.assertEqual(self.monitor.read()["time"],0)
        self.send(command="push_status",gcode_state="RUNNING",layer_num=7,subtask_id="a")
        before=self.monitor.read()
        self.now=26
        for reply in (dict(subtask_id="a",subtask_name="echo"),
                      dict(command="stop",subtask_id="0",result="success",gcode_state="IDLE"),
                      dict(result="success",subtask_id="b",mc_percent=100),
                      dict(command="get_version",subtask_id="b")):
            self.assertFalse(self.monitor.update({"print":reply}))
        self.assertEqual(self.monitor.read(),dict(before,age=26))
        self.assertEqual(self.monitor.read(private=True)["values"]["task"],"a")
        self.now=30
        self.send(command="push_status",subtask_id="a")
        self.assertEqual(self.monitor.read()["status"],"stale")
        self.assertTrue(self.monitor.needs_full_report())
        self.assertTrue(self.monitor.read()["unconfirmedPrint"])

    def test_identity_change_clears_job_fields_without_synthetic_progress(self):
        self.send(gcode_state="RUNNING",subtask_id="a",layer_num=3,subtask_name="A",
                  mc_remaining_time=8,mc_percent=15,ams=dict(tray_now="1"),bed_temper=45)
        self.now=15
        self.assertEqual(self.send(subtask_id="b"),dict(bed_temper=45))
        self.assertEqual(self.monitor.read()["age"],15)
        self.assertIsNone(self.monitor.read()["etaMs"])
        self.assertTrue(self.monitor.needs_full_report())
        self.send(gcode_state="RUNNING")
        self.assertEqual(self.monitor.read(private=True)["values"]["task"],"b")

    def test_eta_belongs_to_the_remaining_time_report(self):
        stamp=1797500000000
        with patch("telemetry.time_ns",return_value=stamp*1000000):
            self.send(gcode_state="RUNNING",mc_remaining_time=72)
        eta=stamp+72*60000
        self.assertEqual(self.monitor.read()["time"],stamp)
        self.now=20
        self.send(gcode_state="RUNNING",nozzle_temper=212)
        self.assertEqual(self.monitor.read()["etaMs"],eta)
        self.now=30
        self.assertIsNone(self.monitor.read()["etaMs"])
        self.send(mc_remaining_time=65)
        self.assertIsNotNone(self.monitor.read()["etaMs"])
        for phase in ("PAUSE","RUNNING","FAILED","PREPARE","FINISH","IDLE"):
            self.assertNotIn("mc_remaining_time",self.send(gcode_state=phase))
            self.assertIsNone(self.monitor.read()["etaMs"])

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

    def test_plan_is_scoped_to_job_and_plate(self):
        from threading import Event
        from time import sleep
        ready,release=Event(),Event()
        def slow(*args):
            ready.set()
            release.wait(3)
            return dict(grams=30,plate=2,layers=4)
        self.send(gcode_state='RUNNING',subtask_id='private',total_layer_num=4,
                  gcode_file='/cache/hidden.3mf',plate_idx=2)
        with patch("printer_files.inspect_job",side_effect=slow) as read:
            self.monitor.track_file(object())
            self.assertTrue(ready.wait(3))
            self.monitor.track_file(object())
            self.assertEqual(read.call_count,1)
            self.assertEqual(self.monitor.read()["values"]["platePlan"],dict(reason='reading'))
            self.assertNotIn("private",str(self.monitor.read()))
            self.assertNotIn("hidden",str(self.monitor.read()))
            self.send(subtask_id='other')
            release.set()
            for _ in range(100):
                if not self.monitor.plan_busy:
                    break
                sleep(.01)
            self.assertFalse(self.monitor.plan_busy)
            self.assertNotIn('platePlan',self.send(gcode_state='RUNNING',total_layer_num=4))

    def test_plan_retry_and_pause(self):
        from time import sleep
        def tick():
            self.monitor.track_file(object())
            for _ in range(100):
                if not self.monitor.plan_busy:
                    break
                sleep(.01)
            return self.monitor.read()["values"].get("platePlan")
        self.send(gcode_state="RUNNING",subtask_id=1,total_layer_num=23,gcode_file="test.3mf")
        with patch("printer_files.inspect_job",side_effect=[dict(reason="missing"),dict(grams=16.4,layers=23)]) as read:
            self.assertEqual(tick(),dict(reason="missing"))
            self.now=65
            self.send(gcode_state="RUNNING",total_layer_num=23)
            self.assertEqual(tick(),dict(reason="missing"))
            self.now=92
            self.send(gcode_state="PAUSE",total_layer_num=23)
            self.assertEqual(tick()["grams"],16.4)
            self.send(gcode_state="RUNNING",layer_num=2)
            self.assertEqual(tick()["grams"],16.4)
            self.assertEqual(read.call_count,2)
            self.assertNotIn("platePlan",self.send(gcode_state="FINISH"))

    def test_isolated_skip_delta_does_not_extend_life_of_metrics(self):
        self.send(gcode_state="PAUSE",subtask_id="182",layer_num=12)
        self.now=19
        self.assertTrue(self.monitor.update(dict(print=dict(skipped_objects=[3],subtask_id="182"))))
        snapshot=self.monitor.read(private=True,capture=True)
        self.assertEqual(snapshot["age"],19)
        self.assertTrue(snapshot["values"]["omitted"])
        self.now=32
        self.assertEqual(self.monitor.read(private=True,capture=True)["values"],dict(task="182",omitted=True))
        self.assertEqual(self.monitor.read(private=True)["values"],{})
        self.send(gcode_state="RUNNING",subtask_id="183")
        self.assertNotIn("omitted",self.monitor.read(private=True,capture=True)["values"])

    def test_curve_stays_private_and_skip_disables_estimate(self):
        self.send(gcode_state="RUNNING",subtask_id="77",total_layer_num=2)
        self.monitor.file_key=("77",(),2)
        self.monitor.file_info=dict(layers=2,grams=28.72,curve=(0,1077,2872))
        plan=self.send(layer_num=2,mc_percent=99)["platePlan"]
        self.assertEqual(plan,dict(layers=2,grams=28.72,startGrams=10.77,endGrams=28.72))
        plan=self.send(s_obj=[1])["platePlan"]
        self.assertEqual(plan,dict(layers=2,grams=28.72,skipped=True))
        self.assertNotIn("startGrams",self.send(mc_percent=100)["platePlan"])
