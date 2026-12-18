from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
import os
import subprocess
import sys

from inventory import connect, change, snapshot
from capture import observe, pending
from recovery import export
from studio import submit
from test_slices import project


class Slicer(TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path=Path(temp.name)/"inventory.db"
        self.file=Path(temp.name)/"part name.gcode"
        self.data=b"; total layer number: 5\n; filament used [g] = 33.41\n"
        self.file.write_bytes(self.data)
        self.db=connect(self.path)
        self.addCleanup(self.db.close)
        change(self.db,"add",dict(name="Roll",material="PLA",slot="A2",
                                   grams=570,color="#555555",price=75,tare=190))

    def report(self,**kw):
        data=dict(name="Part Name",task="11",state="RUNNING",active="A2",layer_num=1,total_layer_num=5)
        observe(self.db,"test",dict(data,**kw))
        return pending(self.db)[0].get("proposal")

    def display(self,source="lan",reason="login",plate=2,tray="PLA",layer=1):
        from capture import Recorder
        from lan import local_readings
        from telemetry import Monitor
        monitor=Monitor()
        monitor.source=source
        monitor.connection("waiting","TEST")
        monitor.update({"print":dict(gcode_state="RUNNING",subtask_name="Part Name",subtask_id="123",
                        gcode_file=f"Metadata/plate_{plate}.gcode",total_layer_num=5,layer_num=layer,
                        ams=dict(tray_now=1,ams=[dict(id="0",tray=[dict(id="1",tray_type=tray)])]))})
        if source=="lan":
            monitor.file_key=("123",(),5)
            monitor.file_info=dict(reason=reason)
        else:
            monitor.cloud_plan=dict(reason=reason)
        record=Recorder(self.path,"TEST")
        record(monitor.read(private=True)["values"])
        return local_readings(monitor,record)["values"]

    def test_local_slice_is_display_only_after_printer_login_denial(self):
        payload=self.data+b"; filament_type = PLA\n"
        self.file.write_bytes(project({"Metadata/plate_1.gcode":self.data,"Metadata/plate_2.gcode":payload}))
        submit(self.path,self.file,plate=2)
        values=self.display()
        self.assertEqual(values["forecast"],dict(slot="A2",reel=1,before=570,after=536.59,studio=True,planned=33.41))
        self.assertEqual(values["platePlan"],dict(reason="login"))
        self.assertNotIn("forecast",self.display(plate=1))
        self.assertNotIn("forecast",self.display(reason="identity"))
        self.assertTrue(self.display(source="cloud",reason="missing")["forecast"]["studio"])
        self.assertNotIn("forecast",self.display(source="cloud",reason="conflict"))
        self.assertNotIn("forecast",self.display(source="cloud",reason="missing"))
        self.assertNotIn("forecast",self.display(tray="PETG"))
        observe(self.db,"TEST",dict(task="123",state="FINISH",layer_num=5))
        self.assertFalse(snapshot(self.db)["jobs"])
        self.assertEqual(snapshot(self.db)["reels"][0]["grams"],570)

    def test_unknown_or_wrong_profile_cannot_trigger_background_fallback(self):
        submit(self.path,self.file)
        self.assertNotIn("forecast",self.display())
        with self.db:
            self.db.execute("DELETE FROM studio_inbox")
        self.file.write_bytes(self.data+b"; filament_type = PETG\n")
        submit(self.path,self.file)
        self.assertNotIn("forecast",self.display())
        self.assertNotIn("proposal",pending(self.db)[0])
        self.assertNotIn("studio_materials",export(self.db))

    def test_repeated_and_partial_jobs_have_no_forecast(self):
        self.file.write_bytes(self.data+b"; filament_type = PLA\n")
        submit(self.path,self.file)
        self.assertNotIn("forecast",self.display(layer=2))
        self.report(task="124")
        self.assertNotIn("forecast",self.display())
        self.assertFalse(any("proposal" in run for run in pending(self.db)))

    def test_command_reads_without_mutating_source_or_exposing_names(self):
        env=dict(os.environ,SPOOL_DB=str(self.path),SLIC3R_PP_OUTPUT_NAME="C:\\Path\\Secret.gcode.3mf")
        summary=subprocess.check_output([sys.executable,"server.py",self.file],env=env,timeout=10)
        self.assertIn(b"33.41",summary)
        self.assertEqual(self.file.read_bytes(),self.data)
        record,=self.db.execute("SELECT * FROM studio_inbox")
        self.assertNotIn("Secret",str(tuple(record)))
        self.assertNotIn(record["name_hash"],export(self.db))
        self.assertIsNone(self.report())
        self.assertEqual(self.report(task="12",name="Secret")["grams"],33.41)
        self.assertEqual(snapshot(self.db)["reels"][0]["grams"],570)

    def test_repeat_submissions_conflict_and_expiry(self):
        for _ in range(2):
            submit(self.path,self.file)
        self.assertEqual(self.report(),dict(grams=33.41,layers=5,plate=None))
        self.file.write_bytes(self.data+b"; another toolpath\n")
        submit(self.path,self.file)
        self.assertIsNone(self.report())
        with self.db:
            self.db.execute("UPDATE studio_inbox SET queued=0")
        self.assertIsNone(self.report())
        submit(self.path,self.file)
        self.assertEqual(self.db.execute("SELECT count(*) FROM studio_inbox").fetchone()[0],1)

    def test_ambiguous_and_wrong_jobs(self):
        submit(self.path,self.file)
        self.assertIsNone(self.report(task="10",total_layer_num=4))
        self.assertIsNone(self.report(task="11",name="Part_Name"))
        self.assertIsNotNone(self.report(task="12"))
        self.assertIsNone(self.report(task="13"))
        self.assertFalse(any("proposal" in run for run in pending(self.db)))

    def test_multiplate_and_precedence(self):
        payload=project({"Metadata/plate_1.gcode":self.data,"Metadata/plate_2.gcode":self.data})
        self.file.write_bytes(payload)
        with self.assertRaisesRegex(ValueError,"--plate"):
            submit(self.path,self.file)
        submit(self.path,self.file,plate=2)
        self.assertEqual(self.report()["plate"],2)
        self.assertIsNone(self.report(platePlan=dict(grams=60,layers=5,plate=1)))
        self.assertEqual(self.file.read_bytes(),payload)

    def test_reject_multitool_unsliced_and_placeholder(self):
        for data in (self.data.replace(b"33.41",b"30,3.41"),b"; total layer number: 4\n"):
            self.file.write_bytes(data)
            with self.assertRaises(ValueError):
                submit(self.path,self.file)
        self.file.write_bytes(self.data)
        with self.assertRaises(ValueError):
            submit(self.path,self.file,"plate_1.gcode")
        self.assertIsNone(self.report())

    def test_plan_cannot_be_applied_to_earlier_task_or_weighed_reel(self):
        submit(self.path,self.file)
        self.assertIsNotNone(self.report())
        with self.db:
            self.db.execute("UPDATE runs SET started=datetime('now','-1 hour')")
        self.assertIsNone(self.report())
        self.report(state="FINISH")
        change(self.db,"weigh",dict(id=1,version=1,gross=650))
        with self.db:
            self.db.execute("UPDATE runs SET started=CURRENT_TIMESTAMP")
        self.assertIsNone(self.report(state="FINISH"))
