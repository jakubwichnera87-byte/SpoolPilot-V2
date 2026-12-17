"""Exercise a synthetic 20.0.3-shaped export in isolated disposable databases."""
from contextlib import closing
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest import TestCase

from inventory import connect
from migrate import migrate
from recovery import export, fingerprint, recover


def dataset():
    return dict(
        spools=[dict(id=i, brand="Próba", material="PLA", remaining_g=750.25,
                     cost_per_kg=80, archived=i > 900) for i in range(1, 1001)],
        prints=[dict(id=i, title=f"Próba {i}", status="finished",
                     completed_at="2025-01-02T03:04:05Z", filament_grams=20.5,
                     energy_pln=0.15, cost_pln=1.64,
                     slot_breakdown=[dict(spool_id=(i+j) % 1000 + 1, grams=10.25)
                                     for j in (0, 1)]) for i in range(1, 10001)])


def check(directory):
    verify = TestCase()
    source = directory / "inventory.json"
    target = directory / "first.sqlite"
    original = json.dumps(dataset(), ensure_ascii=False).encode()
    source.write_bytes(original)
    start = perf_counter()
    report = migrate(source)
    verify.assertFalse(target.exists())
    verify.assertEqual(report["verified"], dict(
        active_g=675225, archived_g=75025, printed_g=205000, material_pln=16400,
        energy_pln=1500, missing_material=0, missing_energy=0))
    verify.assertEqual(report["editable_jobs"], 10000)
    verify.assertEqual(report["history_only_lines"], 0)
    verify.assertEqual(migrate(source, target), report)
    verify.assertEqual(source.read_bytes(), original)
    with closing(connect(target)) as first:
        backup = export(first)
        digest = fingerprint(first)
    with closing(connect(directory / "second.sqlite")) as second:
        recover(second, backup, True)
        verify.assertEqual(fingerprint(second), digest)
        verify.assertEqual(second.execute("PRAGMA integrity_check").fetchall()[0][0], "ok")
        verify.assertFalse(second.execute("PRAGMA foreign_key_check").fetchall())
        verify.assertEqual(second.execute("SELECT COUNT(*) FROM usage").fetchone()[0], 20000)
        # Compare each job's participants independently of the aggregate weights.
        actual = second.execute("SELECT job_id,reel_id,grams FROM usage ORDER BY job_id,reel_id")
        expected = [(i, r, 10.25) for i in range(1, 10001)
                    for r in sorted((i % 1000 + 1, (i+1) % 1000 + 1))]
        verify.assertEqual(list(map(tuple, actual)), expected)
    print(report["verified"])
    print(f"1000 spools, 10000 jobs, 20000 usage lines verified in {perf_counter()-start:.2f}s")


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        check(Path(tmp))
