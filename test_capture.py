from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from capture import Recorder, observe, pending
from inventory import connect, change, snapshot
from recovery import export, recover
from telemetry import Monitor


class Resumption(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/"test.sqlite"
        self.db=connect(self.path)
        self.addCleanup(self.db.close)
        for i in range(3):
            change(self.db,"add",dict(name=f"Roll {i}",material="PLA",slot=f"A{i+1}",
                                      grams=900,color="#111111",price=80,tare=100))
        self.recorder=Recorder(self.path,"private-serial")
        self.msg=dict(state="RUNNING",task="private-task",layer_num=1,total_layer_num=10,active="A1",name="Gear")

    def send(self,**kw):
        self.recorder(dict(self.msg,**kw))
        self.assertFalse(self.recorder.error)

    def approve(self):
        self.send(platePlan=dict(plate=2,grams=75.42,layers=10,single=True))
        run,=pending(self.db)
        data=dict(run=run["id"],runRevision=run["revision"],id=1,slot="A1",version=1,grams=75.42)
        for mismatch in (dict(id=2),dict(slot="A2"),dict(grams=35),dict(version=2)):
            with self.assertRaises(ValueError):
                change(self.db,"approve-run",dict(data,**mismatch))
        change(self.db,"approve-run",data)
        self.assertTrue(pending(self.db)[0]["approved"])
        return data

    def test_preapproved_ftps_waits_for_finish_and_survives_reopen(self):
        data=self.approve()
        self.send(layer_num=10,cooling=True)
        self.assertFalse(snapshot(self.db)["jobs"])
        with self.assertRaises(ValueError):
            change(self.db,"approve-run",data)
        self.recorder=Recorder(self.path,"private-serial")
        for _ in range(3):
            self.send(state="FINISH",layer_num=0,active="")
        result=snapshot(self.db)
        self.assertEqual(result["runs"],[])
        job,=result["jobs"]
        self.assertEqual(job["grams"],75.42)
        self.assertIsNone(job["power_cost"])
        self.assertEqual(self.db.execute("SELECT grams FROM reels WHERE id=1").fetchone()[0],824.58)
        with closing(connect(":memory:")) as backup:
            recover(backup,export(self.db),True)
            self.assertEqual(snapshot(backup)["jobs"],[job])

    def test_approval_cannot_transfer_to_another_installation(self):
        self.approve()
        with closing(connect(":memory:")) as other:
            recover(other,export(self.db),True)
            self.assertNotIn("approved",pending(other)[0])

    def test_can_withdraw_before_completion(self):
        self.approve()
        run,=pending(self.db)
        change(self.db,"approve-run",dict(run=run["id"],runRevision=run["revision"],withdraw=True))
        self.send(state="FINISH",layer_num=10)
        self.assertNotIn("approved",pending(self.db)[0])
        self.assertFalse(snapshot(self.db)["jobs"])

    def test_approval_invalidated_by_conflicting_reports_and_failures(self):
        for n,patch in enumerate([dict(active="A2"),dict(omitted=True),dict(state="FAILED"),
                dict(platePlan=dict(plate=3,grams=75.42,layers=10,single=True)),
                dict(state="FINISH",layer_num=7),dict(state="FINISH",layer_num=10,slots={"A1":{"material":"PETG"}})]):
            with self.subTest(patch=patch):
                self.msg["task"]=str(n+1)
                self.send(platePlan=dict(plate=2,grams=75.42,layers=10,single=True))
                row=pending(self.db)[0]
                change(self.db,"approve-run",dict(run=row["id"],runRevision=row["revision"],id=1,slot="A1",version=1,grams=75.42))
                self.send(**patch)
                self.send(state="FINISH",layer_num=10)
                self.assertNotIn("approved",pending(self.db)[0])
                self.assertFalse(snapshot(self.db)["jobs"])

    def test_skip_only_delta_survives_reconnect_without_refreshing_the_readings(self):
        self.approve()
        now=0
        monitor=Monitor(lambda:now)
        monitor.connection("waiting","private-serial")
        task=self.msg["task"]
        monitor.update(dict(print=dict(subtask_id=task,gcode_state="RUNNING",layer_num=1,total_layer_num=10)))
        now=45
        self.assertTrue(monitor.update(dict(print=dict(command="push_status",s_obj=[2]))))
        self.assertEqual(monitor.read()["status"],"stale")
        self.assertEqual(monitor.read()["age"],45)
        self.assertEqual(monitor.read()["values"],{})
        self.recorder(monitor.read(private=True,capture=True)["values"])
        self.recorder=Recorder(self.path,"private-serial")
        self.send(state="FINISH",layer_num=10)
        self.assertFalse(snapshot(self.db)["jobs"])
        run,=pending(self.db)
        self.assertTrue(run["platePlan"]["skipped"])
        self.assertNotIn("approved",run)

    def test_measurement_during_print_invalidates_choice(self):
        self.approve()
        change(self.db,"weigh",dict(id=1,version=1,gross=987))
        self.send(state="FINISH",layer_num=10)
        self.assertNotIn("approved",pending(self.db)[0])
        self.assertFalse(snapshot(self.db)["jobs"])

    def settle(self):
        run,=pending(self.db)
        return dict(run=run["id"],runRevision=run["revision"],title="Gear",rate=1,wh=100,
                    usage=[dict(id=i,version=1,grams=g) for i,g in enumerate([13.19,15.33,12.29],1)])

    def test_read_consistent_timeline_while_first_packet_arrives(self):
        self.db.execute("PRAGMA journal_mode=WAL")
        with closing(connect(self.path)) as writer:
            def interleave(sql):
                if "SELECT DISTINCT r.id,m.reel_id" in sql:
                    observe(writer,"private-serial",self.msg)
            self.db.set_trace_callback(interleave)
            try:
                self.assertEqual(pending(self.db),[])
            finally:
                self.db.set_trace_callback(None)
        run,=pending(self.db)
        self.assertEqual(run["events"][0]["reel_id"],1)
        self.db.execute("BEGIN")
        pending(self.db)
        self.assertTrue(self.db.in_transaction)
        self.db.rollback()

    def test_restart_and_replay(self):
        self.send()
        self.send(active="A2",layer_num=4)
        self.recorder=Recorder(self.path,"private-serial")
        self.send(active="A2",layer_num=6)
        self.send(active="A3",layer_num=8)
        self.send(state="FINISH",layer_num=0)
        data=self.settle()
        run,=pending(self.db)
        self.assertEqual([(e["layer"],e["reel_id"]) for e in run["events"]],[(1,1),(4,2),(8,3)])
        self.assertNotIn("private-serial",export(self.db))
        self.assertNotIn("private-task",export(self.db))
        with closing(connect(":memory:")) as target:
            recover(target,export(self.db),True)
            self.assertEqual(pending(target),[run])
        for _ in range(2):
            change(self.db,"job",data)
            self.send(state="FINISH",layer_num=10)
        state=snapshot(self.db)
        self.assertEqual(state["runs"],[])
        self.assertEqual(len(state["jobs"]),1)
        self.assertEqual(state["jobs"][0]["grams"],40.81)
        self.assertEqual([r["grams"] for r in state["reels"]],[887.71,884.67,886.81])

    def test_rollback_and_weigh_before_settlement(self):
        self.send()
        with self.assertRaises(ValueError):
            change(self.db,"job",self.settle())
        self.send(state="FINISH")
        data=self.settle()
        change(self.db,"weigh",dict(id=1,version=1,gross=110))
        with self.assertRaises(ValueError):
            change(self.db,"job",data)
        self.assertFalse(snapshot(self.db)["jobs"])
        data["usage"][0]["version"]=2
        change(self.db,"job",data)
        state=snapshot(self.db)
        self.assertEqual(state["reels"][-1]["grams"],10)
        self.assertEqual(state["reels"][-1]["reference"]["used"],0)
        self.assertTrue(state["jobs"][0]["usage"][0]["history_only"])
        change(self.db,"correct",dict(id=1,usage=[dict(id=i,revision=1,grams=14) for i in range(1,4)]))
        self.assertEqual(snapshot(self.db)["reels"][-1]["grams"],10)

    def test_identity_gaps_and_other_printer(self):
        self.send(task=None)
        self.send(state="FINISH")
        self.assertEqual(pending(self.db),[])
        self.send()
        self.send(layer_num=4,active="A4")
        self.send(layer_num=2,active="A2")
        self.send(layer_num=4,active="A3")
        observe(self.db,"other",self.msg)
        other,first=pending(self.db)
        self.assertNotEqual(other["id"],first["id"])
        self.assertEqual([e["reel_id"] for e in first["events"]],[1,None,3])

    def test_monitor_does_not_reuse_active_feed_after_job_change(self):
        m=Monitor()
        m.update(dict(print=dict(gcode_state="RUNNING",subtask_id="1",ams=dict(tray_now="1"))))
        self.assertNotIn("task",m.read()["values"])
        m.update(dict(print=dict(gcode_state="RUNNING",subtask_id="2",layer_num=1)))
        self.assertNotIn("active",m.read(private=True)["values"])
        m.connection("waiting")
        m.update(dict(print=dict(gcode_state="RUNNING",layer_num=5)))
        self.assertNotIn("task",m.read(private=True)["values"])

    def test_explicit_task_reset_and_partial_reports(self):
        monitor=Monitor()
        monitor.update(dict(print=dict(gcode_state="RUNNING",subtask_id="a",layer_num=1)))
        monitor.update(dict(print=dict(layer_num=2)))
        self.assertEqual(monitor.read(private=True)["values"]["task"],"a")
        monitor.update(dict(print=dict(subtask_id="b")))
        self.assertNotIn("state",monitor.read(private=True)["values"])
        monitor.update(dict(print=dict(gcode_state="RUNNING",subtask_id="0")))
        self.assertNotIn("task",monitor.read(private=True)["values"])

    def test_anonymous_job_guard_survives_restart_without_leaking_to_json(self):
        from recovery import handle, preview_legacy
        other=self.path.with_name("empty.sqlite")
        backup=export(self.db)
        device="test-one"
        recorder=Recorder(other,device)
        recorder(dict(state="PREPARE"))
        recorder(dict(state="RUNNING",layer_num=2))
        recorder(dict(state="PAUSE"))
        self.assertFalse(recorder.error)
        sample='{"spools":[{"id":1,"material":"PLA","remaining_g":500}]}'
        with closing(connect(other)) as db:
            self.assertEqual(pending(db),[])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM lan_inflight").fetchone()[0],1)
            self.assertNotIn(recorder.fingerprint,export(db))
            self.assertNotIn(device,export(db))
            self.assertNotIn("lan_inflight",export(db))
        Recorder(other,"other-device")(dict(state="IDLE"))
        again=Recorder(other,device)
        again(dict(nozzle_temper=48))
        with closing(connect(other)) as db:
            view=handle(db,"/preview",backup,Monitor())
            self.assertTrue(view["blocked"])
            self.assertIsNone(view["ticket"])
            self.assertIsNone(preview_legacy(db,sample)["document"])
            with self.assertRaisesRegex(ValueError,"druku LAN"):
                recover(db,backup,True)
            self.assertFalse(snapshot(db)["reels"])
        again(dict(state="IDLE"))
        with closing(connect(other)) as db:
            self.assertTrue(recover(db,backup,True)["restored"])
            self.assertEqual(snapshot(db),snapshot(self.db))

    def test_all_unconfirmed_devices_must_finish(self):
        from capture import unconfirmed
        other=Recorder(self.path,"other-device")
        self.recorder(dict(state="RUNNING"))
        other(dict(state="PAUSE"))
        self.recorder(dict(state="FAILED"))
        self.assertTrue(unconfirmed(self.db))
        other(dict(state="FINISH"))
        self.assertIsNone(unconfirmed(self.db))

    def test_recorder_reconciles_marker_after_event_write_error(self):
        from unittest.mock import patch
        from capture import unconfirmed
        import sqlite3
        self.recorder(dict(state="IDLE"))
        with patch("capture.observe",side_effect=sqlite3.OperationalError("test")):
            self.recorder(self.msg)
        self.assertTrue(self.recorder.error)
        self.assertTrue(unconfirmed(self.db))
        self.recorder(dict(state="IDLE"))
        self.assertFalse(self.recorder.error)
        self.assertIsNone(unconfirmed(self.db))

    def test_live_plan_survives_restart_restore_and_settlement(self):
        plan=dict(grams=41.98,layers=10,plate=2,single=True)
        self.send(platePlan=plan)
        first,=pending(self.db)
        self.send(platePlan=plan)
        self.assertEqual(pending(self.db),[first])
        self.recorder=Recorder(self.path,"private-serial")
        self.send(layer_num=9)
        self.send(state="FINISH",layer_num=10)
        run,=pending(self.db)
        self.assertEqual(run["platePlan"],dict(plan,skipped=False,conflict=False))
        self.assertEqual([r["grams"] for r in snapshot(self.db)["reels"]],[900]*3)
        with closing(connect(":memory:")) as target:
            recover(target,export(self.db),True)
            self.assertEqual(pending(target),[run])
            for _ in range(2):
                change(target,"job",self.settle())
            job,=snapshot(target)["jobs"]
            self.assertEqual(job["platePlan"],dict(run["platePlan"],below=True))
            self.assertEqual(job["grams"],40.81)

    def test_plan_conflict_omission_and_incomplete_read(self):
        for plan in (dict(grams=1,layers=9),dict(grams=float('nan'),layers=10),
                     dict(reason="transfer"),dict(grams=1,layers=10,plate=0)):
            self.send(platePlan=plan)
            self.assertNotIn("platePlan",pending(self.db)[0])
        self.send(platePlan=dict(grams=45,layers=10))
        self.send(platePlan=dict(grams=20,layers=10))
        self.send(state="FINISH",omitted=True)
        self.assertEqual(pending(self.db)[0]["platePlan"],
                         dict(grams=45,plate=None,layers=10,single=False,conflict=True,skipped=True))
        change(self.db,"job",self.settle())
        self.assertFalse(snapshot(self.db)["jobs"][0]["platePlan"]["below"])

    def test_finish_immediately_after_read_does_not_share_old_task(self):
        view=Monitor()
        view.connection("waiting","private-serial")
        for key in ("a","b"):
            view.update({"print":dict(subtask_id=key,gcode_state="RUNNING",layer_num=1,total_layer_num=10)})
            self.recorder(view.read(private=True)["values"])
            if key=="a":
                with view.lock:
                    view.file_key=(key,(),10)
                    view.file_info=dict(grams=77.77,single=True,layers=10,curve=(1,2,3))
            view.update({"print":dict(gcode_state="FINISH",subtask_id=key)})
            self.assertNotIn("platePlan",view.read()["values"])
            self.recorder(view.read(private=True)["values"])
        b,a=pending(self.db)
        self.assertNotIn("platePlan",b)
        self.assertEqual(a["platePlan"]["grams"],77.77)
        self.assertNotIn("curve",a["platePlan"])
