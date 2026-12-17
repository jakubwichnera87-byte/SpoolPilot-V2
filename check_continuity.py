"""Repeat simulated LAN job lifecycles against a disposable V2 database."""
from argparse import ArgumentParser
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep

from capture import Recorder, pending
from inventory import change, connect, snapshot
from recovery import export, recover
from telemetry import Monitor


def exercise(path, cycles, interval):
    def fresh():
        monitor = Monitor()
        monitor.connection("waiting", "unit-test-device")
        return monitor, Recorder(path, "unit-test-device")

    def report(phase, layer):
        packet = dict(gcode_state=phase, subtask_id=f"job-sim-{cycle}",
                      subtask_name="Test", layer_num=layer, total_layer_num=64,
                      mc_percent=int(100*layer/64), ams={"tray_now": str((layer-1)//32)})
        assert source.update({"print": packet})
        record(source.read(private=True)["values"])
        assert not record.error

    with closing(connect(path)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        for slot, material in (("A1", "PLA"), ("A2", "PETG")):
            change(db, "add", dict(name=slot, material=material, slot=slot,
                                   grams=1000, color="#111111", price=65, tare=180))
        source, record = fresh()
        started = monotonic()
        for cycle in range(cycles):
            for layer in range(1, 65):
                if layer == 25:
                    source.connection("offline")
                    assert not source.read()["values"]
                    source, record = fresh()
                if layer == 34:
                    report("PAUSE", layer)
                report("RUNNING", layer)
                report("RUNNING", layer)
                run, = pending(db)
                assert run["layer"] == layer
                assert len(run["events"]) == (1 if layer <= 32 else 2)
                if interval:
                    sleep(max(0, started + (cycle*64+layer)*interval - monotonic()))
            report("FINISH", 64)
            run, = pending(db)
            assert [event["reel_id"] for event in run["events"]] == [1, 2]
            usage = [dict(id=r["id"],version=r["version"],grams=1.07 if r["id"]==1 else 2.16)
                     for r in snapshot(db)["reels"]]
            data = dict(run=run["id"],runRevision=run["revision"],title="Test",rate=1,wh=100,usage=usage)
            for _ in range(2):
                change(db, "job", data)
                report("FINISH", 64)
            saved = export(db)
            assert "unit-test-device" not in saved and "job-sim-" not in saved
            with closing(connect(":memory:")) as copy:
                recover(copy, saved, True)
                state = snapshot(copy)
                assert not state["runs"] and len(state["jobs"]) == cycle+1
                assert {r["slot"]:round(r["grams"]*100) for r in state["reels"]} == {
                    "A1":100000-(cycle+1)*107, "A2":100000-(cycle+1)*216}
                assert copy.execute("PRAGMA integrity_check").fetchone()[0]=="ok"
            print(f"Restored and verified {cycle+1}/{cycles} in {monotonic()-started:.1f}s",flush=True)


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("--cycles",type=int,default=3)
    parser.add_argument("--interval",type=float,default=0)
    args = parser.parse_args()
    if not 1<=args.cycles<=400 or not 0<=args.interval<=60:
        parser.error("Check cycle count and interval")
    with TemporaryDirectory() as tmp:
        exercise(Path(tmp)/"continuity.sqlite",args.cycles,args.interval)
