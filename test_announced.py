from ftplib import error_perm
from time import sleep
from unittest import TestCase
from unittest.mock import patch,Mock
from printer_files import announced_file,Implicit,inspect_job
from telemetry import Monitor


class Announced(TestCase):
    def setUp(self):
        self.now=0
        self.view=Monitor(lambda:self.now)
        self.echo=dict(command="project_file",url="file:///sdcard/cache/part%202.3mf",
                       subtask_id=1234,plate_idx="2",md5="B"*32)
        self.report=dict(gcode_state="RUNNING",subtask_id="1234",layer_num=1,total_layer_num=225,
                         subtask_name="Project",gcode_file="Metadata/plate_2.gcode")

    def get(self):
        self.view.track_file(object())
        for _ in range(100):
            if not self.view.plan_busy:
                return self.view.read()["values"].get("platePlan")
            sleep(.01)
        self.fail("Background read did not end")

    def test_project_title_encoding_and_string_plate(self):
        from printer_files import locate_job
        self.assertEqual(locate_job("Uchwyt / lewy: A","/data/Metadata/plate_2.gcode","2"),
                         (("/cache","Uchwyt 2f lewy3a A.3mf",2),("/cache","Uchwyt 2f lewy3a A.gcode.3mf",2)))
        self.assertEqual(locate_job("A","/sdcard/cache/part.3mf","2"),(("/cache","part.3mf",2),))
        for name in ("../model","file/../test","/tmp/a","file\\..\\x","part\r\nNOOP"):
            self.assertFalse(locate_job(name,"","2"))
        for plate in ("1","0",False,"-1","2.0"):
            self.assertFalse(locate_job("part","Metadata/plate_2.gcode",plate))
        self.assertFalse(locate_job("part","Metadata/plate_0.gcode",None))
        self.assertFalse(locate_job("part","/sdcard/../part.3mf","2"))

    def test_disputed_plate_without_studio_echo_invalidates_automatic_selection(self):
        self.view.update(dict(print=dict(self.report,plate_idx="1")))
        with patch("printer_files.inspect_job") as read:
            self.assertEqual(self.get(),dict(reason="plate"))
            read.assert_not_called()
        self.view.update(dict(print=dict(self.report,gcode_state="FINISH")))
        self.assertEqual(self.view.read(private=True)["values"]["platePlan"],dict(reason="plate"))

    def test_unsupported_size_checks_directory_for_ambiguity(self):
        from printer_files import PrinterFiles,MultipleArchives
        with patch("printer_files.Implicit") as client:
            ftp=client.return_value
            ftp.size.side_effect=error_perm("502 No SIZE")
            def listing(command,out,limit):
                self.assertEqual(command,"NLST")
                out.write(b'part.3mf\r\n/cache/part.gcode.3mf\r\n')
            ftp.receive.side_effect=listing
            with self.assertRaises(MultipleArchives):
                PrinterFiles("127.0.0.1","test",None).remote("/cache","part.3mf",("part.gcode.3mf",))
            self.assertEqual(ftp.receive.call_count,1)

    def test_only_local_exact_job_and_safe_names(self):
        self.assertEqual(announced_file(self.echo),("1234",("/cache","part 2.3mf",2),"b"*32))
        for url in ("file://other/cache/a.3mf","file:///cache/%2e%2e/a.3mf","https://example.invalid/a.3mf",
                    "file:///cache/a.3mf?token=z","file:///cache/a%0d%0ab.3mf","file:///cache/a%5cb.3mf"):
            self.assertIsNone(announced_file(dict(self.echo,url=url)))
        for item in (dict(subtask_id=0),dict(plate_idx=0),dict(md5="wrong"),dict(result="fail")):
            self.assertIsNone(announced_file(dict(self.echo,**item)))

    def test_hint_never_changes_state_or_crosses_jobs(self):
        self.view.update(dict(print=self.report))
        status=self.view.read()
        self.assertTrue(self.view.announce(self.echo))
        self.assertEqual(self.view.read(),status)
        with patch("printer_files.inspect_job",return_value=dict(grams=195.87)) as read:
            self.assertEqual(self.get()["grams"],195.87)
            self.assertEqual(read.call_args.args[1:],((("/cache","part 2.3mf",2),),225,"b"*32))
            self.view.update(dict(print=dict(self.report,subtask_id="1235")))
            self.get()
            self.assertEqual(read.call_args.args[1][0],("/cache","Project.3mf",2))
            self.assertIsNone(read.call_args.args[-1])
        self.assertNotIn("part 2",str(self.view.read()))

    def test_expiry_and_plate_disagreement(self):
        self.view.announce(self.echo)
        self.view.update(dict(print=dict(self.report,plate_idx=3)))
        with patch("printer_files.inspect_job") as read:
            self.assertEqual(self.get(),dict(reason="plate"))
            read.assert_not_called()
        self.view.connection("waiting")
        self.view.announce(self.echo)
        self.now=301
        self.view.update(dict(print=self.report))
        with patch("printer_files.inspect_job",return_value=dict(grams=45)) as read:
            self.get()
            self.assertIsNone(read.call_args.args[-1])

    def test_login_vs_file_denial_and_retry_guard(self):
        path=(("/cache","part.3mf",2),)
        with patch("printer_files.socket.create_connection"),patch.object(Implicit,"getresp"),patch.object(
                Implicit,"login",side_effect=error_perm("530 denied")):
            self.assertEqual(inspect_job(Mock(),path,225),dict(reason="login"))
        with patch("printer_files.Implicit.open"),patch.object(Implicit,"cwd",side_effect=error_perm("530 restricted")):
            self.assertEqual(inspect_job(Mock(),path,225),dict(reason="access"))
        with patch("printer_files.inspect_job",return_value=dict(reason="login")) as read:
            for self.now in (0,100,200):
                self.view.update(dict(print=self.report))
                self.assertEqual(self.get(),dict(reason="login"))
            read.assert_called_once()
            self.view.connection("disabled")
            self.view.update(dict(print=self.report))
            self.get()
            self.assertEqual(read.call_count,2)
