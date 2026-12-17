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

    def test_first_open_is_atomic(self):
        import sqlite3
        from unittest.mock import patch
        from inventory import SCHEMA
        fresh=self.path.with_name("first.sqlite")
        with patch("inventory.SCHEMA",SCHEMA+"CREATE TABLE reels(id);"):
            with self.assertRaises(sqlite3.OperationalError):
                connect(fresh)
        with closing(sqlite3.connect(fresh)) as db:
            self.assertEqual(db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall(),[])
        with closing(connect(fresh)) as db:
            self.assertFalse(db.in_transaction)
            self.assertEqual(snapshot(db)["reels"],[])

    def test_parallel_initialization_and_open_during_write(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        fresh=self.path.with_name("concurrent.sqlite")
        gate=Barrier(6,timeout=15)
        def read(_):
            gate.wait()
            with closing(connect(fresh)) as db:
                return snapshot(db)["reels"]
        with ThreadPoolExecutor(max_workers=6) as pool:
            self.assertEqual(list(pool.map(read,range(6))),[[]]*6)
        with closing(connect(fresh)) as writer:
            writer.execute("BEGIN IMMEDIATE")
            with closing(connect(fresh)) as reader:
                self.assertEqual(snapshot(reader)["reels"],[])
            writer.rollback()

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

    def test_snapshot_with_wal_and_uncommitted_writes(self):
        from recovery import sqlite_snapshot
        from hashlib import sha256
        import sqlite3
        dest=self.path.with_name("kopia żółta #1.sqlite")
        with closing(connect(self.path)) as writer:
            writer.execute("PRAGMA journal_mode=WAL")
            change(writer,"add",dict(self.reel,grams=425.25))
            writer.execute("UPDATE reels SET grams=0")
            checksum=sqlite_snapshot(self.path,dest)
            self.assertEqual(checksum,sha256(dest.read_bytes()).hexdigest())
            with closing(sqlite3.connect(dest.as_uri()+"?mode=ro&immutable=1",uri=True)) as copy:
                self.assertEqual(copy.execute("SELECT grams FROM reels ORDER BY id").fetchall(),[(1000,),(425.25,)])
                self.assertEqual(copy.execute("PRAGMA integrity_check").fetchone()[0],"ok")
            with self.assertRaises(FileExistsError):
                sqlite_snapshot(self.path,dest)
            self.assertEqual(checksum,sha256(dest.read_bytes()).hexdigest())

    def test_snapshot_rejects_bad_source(self):
        from recovery import sqlite_snapshot
        import sqlite3
        dest=self.path.with_name("copy.sqlite")
        with self.assertRaises(FileNotFoundError):
            sqlite_snapshot(self.path.with_name("absent.db"),dest)
        self.path.write_bytes(b"not sqlite")
        with self.assertRaises(sqlite3.Error):
            sqlite_snapshot(self.path,dest)
        self.assertFalse(dest.exists())
