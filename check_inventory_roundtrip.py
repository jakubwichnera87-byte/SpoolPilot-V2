"""Reproduce the two-reel reference scenario with disposable SQLite files."""
from contextlib import closing
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from inventory import connect, change, snapshot
from recovery import preview_legacy, recover, export, fingerprint


def run(tmp):
    check = TestCase()
    source = dict(spools=[
        dict(id=-11, brand="A", material="PLA", remaining_g=500, core_weight=180, cost_per_kg=80),
        dict(id=29, brand="B", material="PETG", remaining_g=500, core_weight=200, cost_per_kg=100)],
        slots=[dict(title="A1", spool_id=-11), dict(title="A2", spool_id=29)])
    path = tmp/"stock.sqlite"
    job = dict(title="A+B", wh=250, rate=1.2, request_id="reference-001",
               usage=[dict(id=1,version=1,grams=30),dict(id=2,version=1,grams=15)])
    correction = dict(id=1,usage=[dict(id=1,revision=1,grams=32),dict(id=2,revision=1,grams=12)])

    def verify(db, a, b):
        state = snapshot(db)
        check.assertEqual({r["slot"]:r["grams"] for r in state["reels"]},{"A1":a,"A2":b})
        return state
    with closing(connect(path)) as db:
        preview = preview_legacy(db,json.dumps(source))
        check.assertEqual(snapshot(db)["reels"],[])
        recover(db, preview["document"], True)
        verify(db,500,500)
        change(db,"job",job)
        verify(db,470,485)
        change(db,"weigh",dict(id=1,version=2,gross=651))
        verify(db,471,485)
    with closing(connect(path)) as db:
        verify(db,471,485)
        change(db,"correct",correction)
        state=verify(db,471,488)
        record,=state["jobs"]
        check.assertEqual((record["grams"],record["material_cost"],record["power_cost"]),(44,376,30))
        copy=export(db)
        before=fingerprint(db)
    with closing(connect(tmp/"replica.sqlite")) as db:
        recover(db,copy,True)
        check.assertEqual(fingerprint(db),before)
        change(db,"job",job)
        with check.assertRaises(ValueError):
            change(db,"correct",correction)
        check.assertEqual(verify(db,471,488),state)
        check.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0],"ok")
        check.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(),[])
        print("A1=471 g A2=488 g job=44 g material=3.76 PLN energy=0.30 PLN")
        print("Restart, restore, duplicate and stale correction checks passed")


if __name__=="__main__":
    with TemporaryDirectory() as folder:
        run(Path(folder))
