from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import sleep
from unittest import TestCase
from unittest.mock import patch

import bambu
from capture import Recorder,pending
from inventory import connect,change,snapshot
from lan import local_readings
from telemetry import Monitor


class ActivePlan(TestCase):
    def setUp(self):
        root=self.enterContext(TemporaryDirectory())
        self.path=Path(root)/"test.sqlite"
        self.db=self.enterContext(closing(connect(self.path)))
        change(self.db,"add",dict(name="A2",slot="A2",grams=924,tare=180,price=60,color="#000000",material="PLA"))
        self.clock=0
        self.view=Monitor(lambda:self.clock)
        self.view.source="cloud"
        self.view.connection("waiting","DEMO1")
        self.recorder=Recorder(self.path,"DEMO1")
        self.job=dict(id=200,status=4,title="Identical",deviceId="DEMO1",weight=195.87,
                      amsDetailMapping=[dict(ams=1,weight=195.87,filamentType="PLA")])
        self.message=dict(subtask_id="101",task_id="200",layer_num=1,total_layer_num=225,
                          gcode_state="RUNNING",ams=dict(tray_now=1))
        self.emit()

    def emit(self,**changes):
        self.view.update({"print":dict(self.message,**changes)})
        self.recorder(self.view.read(private=True)["values"])
        self.assertFalse(self.recorder.error)

    def wait(self):
        for _ in range(100):
            if not self.view.cloud_busy:
                return
            sleep(.01)
        self.fail("background transfer did not finish")

    def get(self,*tasks):
        with patch("bambu.exchange",return_value=dict(hits=list(tasks))) as api:
            self.view.track_cloud(lambda ids:bambu.active_plan("global","DEMO1","dummy",ids))
            self.wait()
        return api.call_count

    def display(self):
        return local_readings(self.view,self.recorder)["values"]

    def test_select_by_serial_and_task_even_on_older_firmware(self):
        self.assertEqual(self.get(dict(self.job,id=500),dict(self.job,deviceId="OTHER"),self.job),1)
        self.assertEqual(self.display()["forecast"],dict(slot="A2",reel=1,before=924,after=728.13))
        self.assertNotIn("forecast",self.view.read()["values"])
        self.assertNotIn("DEMO1",str(self.view.read()))
        self.assertEqual(self.get(self.job),0)
        self.emit(layer_num=225,nozzle_target_temper=0,bed_target_temper=0,nozzle_temper=87,bed_temper=52)
        self.assertTrue(self.display()["cooling"])
        self.emit(gcode_state="FINISH",layer_num=225)
        self.assertNotIn("cloudPlan",self.display())
        self.assertEqual(snapshot(self.db)["reels"][0]["grams"],924)

    def test_task_id_only_is_read_only_without_a_stable_subtask(self):
        self.emit(subtask_id="0",task_id="200")
        self.get(self.job)
        self.assertEqual(self.display()["cloudPlan"]["grams"],195.87)
        self.assertNotIn("forecast",self.display())
        self.assertNotIn("task",self.view.read(private=True)["values"])
        self.assertEqual(len(pending(self.db)),1)

    def test_late_plan_retries_and_wrong_polymer_blocks_stock(self):
        self.assertEqual(self.get(dict(self.job,id=500)),1)
        self.assertEqual(self.display()["cloudPlan"]["reason"],"missing")
        self.clock=10
        self.assertEqual(self.get(self.job),0)
        self.clock=16
        self.get(dict(self.job,amsDetailMapping=[dict(ams=1,weight=195.87,filamentType="PETG")]))
        self.assertEqual(self.display()["forecast"],dict(reason="material"))
        self.emit(s_obj=[1])
        self.assertNotIn("forecast",self.display())

    def test_ambiguous_mixed_finished_and_stale_tasks(self):
        for rows,reason in [([self.job,dict(self.job,id=101)],"ambiguous"),
                            ([dict(self.job,status=2)],"missing"),([dict(self.job,weight=0)],"weight"),
                            ([dict(self.job,weight=198)],"conflict")]:
            with patch("bambu.exchange",return_value=dict(hits=rows)):
                self.assertEqual(bambu.active_plan("global","DEMO1","dummy",{"101","200"}),dict(reason=reason))
        self.get(dict(self.job,amsDetailMapping=[dict(ams=0,weight=100),dict(ams=1,weight=95.87)]))
        self.assertNotIn("forecast",self.display())
        self.assertEqual(self.display()["cloudPlan"]["grams"],195.87)
        self.assertEqual(self.display()["cloudPlan"]["slotGrams"],{"A1":100,"A2":95.87})
        self.clock=31
        self.assertEqual(self.display(),{})

    def test_per_slot_plan_aggregates_tool_rows_and_never_drops_unknown_mass(self):
        parts=[dict(ams=1,weight=0.03),dict(ams=1,weight=150.12),dict(ams=2,weight=45.72)]
        def fetch():
            with patch("bambu.exchange",return_value=dict(hits=[dict(self.job,amsDetailMapping=parts)])):
                return bambu.active_plan("global","DEMO1","dummy",{"200"})
        self.assertEqual(fetch(),dict(grams=195.87,slotGrams={"A2":150.15,"A3":45.72}))
        parts[-1].pop("ams")
        self.assertEqual(fetch(),dict(grams=195.87))

    def test_delayed_response_does_not_follow_next_job(self):
        hold=Event()
        self.view.track_cloud(lambda ids:hold.wait(2) and dict(grams=987))
        self.emit(subtask_id="102",task_id="201")
        hold.set()
        self.wait()
        self.assertNotIn("cloudPlan",self.display())

    def test_ftps_material_conflict_disables_preapproval(self):
        self.view.source="lan"
        self.view.file_key=("101",(),225)
        self.view.file_info=dict(layers=225,grams=195.87,material="PETG",single=True)
        self.emit()
        run,=pending(self.db)
        self.assertTrue(run["platePlan"]["conflict"])
        with self.assertRaises(ValueError):
            change(self.db,"approve-run",dict(run=run["id"],runRevision=run["revision"],
                                             id=1,slot="A2",version=1,grams=195.87))
        self.emit(gcode_state="FINISH",layer_num=225)
        self.assertEqual(snapshot(self.db)["reels"][0]["grams"],924)
