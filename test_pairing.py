from concurrent.futures import ThreadPoolExecutor
from unittest import TestCase

from pairing import Access


class Tickets(TestCase):
    def setUp(self):
        self.now = 1
        self.access = Access("127.0.0.1:8443","a"*64,lambda:self.now)

    def invite(self):
        return self.access.invite().split("/")[-1]

    def test_expiry_and_replacement(self):
        first = self.invite()
        second = self.invite()
        self.assertIsNone(self.access.exchange(first))
        self.now += 300
        self.assertIsNone(self.access.exchange(second))

    def test_one_winner_and_revoke(self):
        ticket = self.invite()
        with ThreadPoolExecutor(max_workers=4) as pool:
            tokens = [x for x in pool.map(self.access.exchange,[ticket]*8) if x]
        self.assertEqual(len(tokens),1)
        self.assertTrue(self.access.valid(tokens[0]))
        self.assertFalse(self.access.valid(ticket))
        pending = self.invite()
        self.access.revoke()
        self.assertFalse(self.access.valid(tokens[0]))
        self.assertIsNone(self.access.exchange(pending))


class MobileChanges(TestCase):
    def setUp(self):
        from pairing import prepare
        from inventory import connect, change
        self.db = connect(":memory:")
        self.addCleanup(self.db.close)
        database = prepare(self.db)
        self.op = dict(database=database,operation="new",id=1,before="A",after="B")
        change(self.db,"add",dict(name="PLA",material="PLA",color="#abcdef",shelf="A",
                                  price=99,grams=755,tare=100))

    def test_edit_other_field_and_retry(self):
        from pairing import apply_shelf
        with self.db:
            self.db.execute("UPDATE reels SET grams=500,version=2")
        self.assertEqual(apply_shelf(self.db,self.op),"applied")
        self.assertEqual(apply_shelf(self.db,self.op),"duplicate")
        self.assertEqual(apply_shelf(self.db,dict(self.op,after="C")),"rejected")
        self.assertEqual(tuple(self.db.execute("SELECT grams,shelf,version FROM reels").fetchone()),
                         (500,"B",3))

    def test_conflict_and_rejected(self):
        from pairing import apply_shelf
        self.assertEqual(apply_shelf(self.db,dict(self.op,before="X")),"conflict")
        for patch in (dict(database="other"),dict(id=77)):
            self.assertEqual(apply_shelf(self.db,dict(self.op,**patch)),"rejected")
        with self.assertRaises(ValueError):
            apply_shelf(self.db,dict(self.op,grams=9))
        with self.db:
            self.db.execute("INSERT INTO archive VALUES(1)")
        self.assertEqual(apply_shelf(self.db,self.op),"rejected")

    def test_note_and_weight_are_independent_but_not_interchangeable(self):
        from pairing import apply_change, apply_shelf
        from inventory import snapshot, change
        def guard():
            return self.db.execute("SELECT token FROM scale_tokens").fetchone()[0]
        token = guard()
        note = dict(self.op,memo=True,before="",after="Żółta")
        with self.assertRaises(ValueError):
            apply_shelf(self.db,note)
        with self.assertRaises(ValueError):
            apply_change(self.db,self.op,"memo")
        with self.assertRaises(ValueError):
            apply_change(self.db,dict(note,after="a"*1001),"memo")
        self.assertEqual(apply_change(self.db,note,"memo"),"applied")
        self.assertEqual(apply_change(self.db,note,"memo"),"duplicate")
        self.assertEqual(apply_shelf(self.db,self.op),"rejected")
        self.assertEqual(apply_change(self.db,dict(note,operation="other",after="C"),"memo"),"conflict")
        change(self.db,"edit",dict(id=1,patch=dict(memo=dict(before="Żółta",after="Nowa"))))
        self.assertEqual(guard(),token)
        op=dict(id=1,version=1,gross="855",database=self.op["database"],operation="reading",scaleToken=token)
        self.assertEqual(apply_change(self.db,op,"weigh"),"applied")
        self.assertNotEqual(guard(),token)
        item,=snapshot(self.db)["reels"]
        self.assertEqual((item["memo"],item["shelf"],item["version"]),("Nowa","A",4))

    def test_scoped_weighing(self):
        from pairing import apply_change
        op=dict(id=1,version=1,gross="700.45",database=self.op["database"],operation="m")
        self.assertEqual(apply_change(self.db,op,"weigh"),"applied")
        self.assertEqual(apply_change(self.db,op,"weigh"),"duplicate")
        self.assertEqual(apply_change(self.db,dict(op,gross=701),"weigh"),"rejected")
        self.assertEqual(apply_change(self.db,dict(op,operation="other"),"weigh"),"conflict")
        with self.assertRaises(ValueError):
            apply_change(self.db,dict(op,version=2,operation="small",gross=50),"weigh")
        self.assertEqual(tuple(self.db.execute("SELECT grams,version FROM reels").fetchone()),(600.45,2))
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM measurements").fetchone()[0],1)

    def test_identical_shelf_change_converges(self):
        from pairing import apply_shelf
        self.assertEqual(apply_shelf(self.db,self.op),"applied")
        self.assertEqual(apply_shelf(self.db,dict(self.op,operation="second")),"applied")
        self.assertEqual(self.db.execute("SELECT version FROM reels").fetchone()[0],2)

    def test_delayed_scale_against_finished_lan(self):
        from capture import observe,pending
        from inventory import change,snapshot
        from pairing import apply_change
        from datetime import datetime,timezone
        for phase in ["RUNNING","FINISH"]:
            observe(self.db,"test",dict(task="a",state=phase))
        with self.db:
            self.db.execute("UPDATE runs SET finished='2025-03-16 14:00:00.500'")
        # Newer row in SQLite, but weighed a millisecond before the print ended.
        stamp=int(datetime(2025,3,16,14,tzinfo=timezone.utc).timestamp()*1000)+499
        op=dict(id=1,version=1,gross="240.01",database=self.op["database"],operation="offline",measuredMs=stamp)
        self.assertEqual(apply_change(self.db,op,"weigh"),"applied")
        run,=pending(self.db)
        self.assertEqual(run["protected"],[])
        change(self.db,"job",dict(id=1,version=2,run=run["id"],runRevision=run["revision"],
               grams=12.5,title="Test",wh=10,rate=1))
        reel=snapshot(self.db)["reels"][0]
        self.assertEqual(reel["grams"],127.51)
        self.assertEqual(reel["reference"]["created"],"2025-03-16 14:00:00.499")
        self.assertEqual(reel["reference"]["used"],12.5)
        self.assertEqual(apply_change(self.db,op,"weigh"),"duplicate")

    def test_post_print_offline_scale_and_clock_errors(self):
        from capture import observe,pending
        from inventory import change,snapshot
        from pairing import apply_change
        from datetime import datetime,timezone
        for phase in ["RUNNING","FINISH"]:
            observe(self.db,"test",dict(task="a",state=phase))
        with self.db:
            self.db.execute("UPDATE runs SET finished='2025-03-16 14:00:00.500'")
        stamp=int(datetime(2025,3,16,14,tzinfo=timezone.utc).timestamp()*1000)+501
        op=dict(id=1,version=1,gross=240,database=self.op["database"],operation="offline",measuredMs=stamp)
        for bad in [None,True,-1,2**62]:
            self.assertEqual(apply_change(self.db,dict(op,measuredMs=bad),"weigh"),"clock")
        self.assertEqual(apply_change(self.db,op,"weigh"),"applied")
        self.assertEqual(apply_change(self.db,dict(op,operation="old",version=2,measuredMs=stamp-1),"weigh"),"clock")
        run,=pending(self.db)
        self.assertEqual(run["protected"],[1])
        change(self.db,"job",dict(id=1,version=2,run=run["id"],runRevision=run["revision"],
               grams=12.5,title="Test",wh=10,rate=1))
        self.assertEqual(snapshot(self.db)["reels"][0]["grams"],140)

    def test_scale_token_survives_shelf_only_and_not_same_weight_measurement(self):
        from pairing import apply_change, apply_shelf, prepare
        from inventory import change
        def guard():
            return self.db.execute("SELECT token FROM scale_tokens WHERE reel_id=1").fetchone()[0]
        token=guard()
        op=dict(id=1,version=1,gross="855",database=self.op["database"],operation="reading",scaleToken=token)
        self.assertEqual(apply_shelf(self.db,self.op),"applied")
        prepare(self.db)
        self.assertEqual(guard(),token)
        self.assertEqual(apply_change(self.db,op,"weigh"),"applied")
        self.assertNotEqual(token,guard())
        self.assertEqual(apply_change(self.db,op,"weigh"),"duplicate")
        self.assertEqual(apply_change(self.db,dict(op,operation="other"),"weigh"),"conflict")
        self.assertEqual(self.db.execute("SELECT shelf FROM reels").fetchone()[0],"B")
        old=guard()
        change(self.db,"edit",dict(name="PLA",material="PLA",color="#abcdef",shelf="C",
                                   tare=120,grams=755,price=99,id=1,version=3))
        self.assertNotEqual(old,guard())
        self.assertEqual(apply_change(self.db,dict(op,version=3,operation="stale",scaleToken=old),"weigh"),"conflict")

    def test_mobile_guard_does_not_follow_portable_backup(self):
        from inventory import change
        from recovery import export
        token=self.db.execute("SELECT token FROM scale_tokens").fetchone()[0]
        self.assertNotIn(token,export(self.db))
        change(self.db,"archive",dict(id=1,version=1))
        change(self.db,"restore",dict(id=1,version=2))
        self.assertNotEqual(token,self.db.execute("SELECT token FROM scale_tokens").fetchone()[0])
