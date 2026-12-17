from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from inventory import connect, change, snapshot


class Storage(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "dane szpul – żółty.sqlite"
        self.reel = dict(name="Żółty", material="PLA", color="#ffd700", grams=1000,
                         price="79.99", tare=125, density="1.24", diameter="1.75")
        self.job = dict(id=1, version=1, title="Część", grams=100, wh=150, rate="1.20",
                        request_id="job-1", printer="Drukarka", note="Próba")
        with closing(connect(self.path)) as db:
            change(db, "add", self.reel)

    def test_restart_after_commit_and_lost_response(self):
        with closing(connect(self.path)) as db:
            change(db, "job", self.job)
            saved = snapshot(db)
        with closing(connect(self.path)) as db:
            change(db, "job", self.job)
            self.assertEqual(saved, snapshot(db))
            self.assertEqual(saved["reels"][0]["grams"], 900)
            self.assertEqual(saved["jobs"][0]["note"], "Próba")
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_stale_second_connection_cannot_overwrite_usage(self):
        with closing(connect(self.path)) as writer, closing(connect(self.path)) as editor:
            version = snapshot(editor)["reels"][0]["version"]
            change(writer, "job", self.job)
            with self.assertRaises(ValueError):
                change(editor, "edit", dict(self.reel, id=1, version=version, shelf="A"))
            self.assertEqual(snapshot(editor), snapshot(writer))
            self.assertEqual(snapshot(editor)["reels"][0]["grams"], 900)

    def test_rollback_on_invalid_annotation_survives_restart(self):
        with closing(connect(self.path)) as db:
            before = snapshot(db)
            with self.assertRaises(ValueError):
                change(db, "job", dict(self.job, note="x"*1001))
        with closing(connect(self.path)) as db:
            self.assertEqual(snapshot(db), before)
            change(db, "job", self.job)
            self.assertEqual(len(snapshot(db)["jobs"]), 1)
