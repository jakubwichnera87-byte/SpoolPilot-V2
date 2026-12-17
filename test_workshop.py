from unittest import TestCase
from inventory import connect, change, snapshot


class Supplies(TestCase):
    def setUp(self):
        self.db = connect(":memory:")
        self.addCleanup(self.db.close)
        change(self.db,"add",dict(name="Niebieski",material="PLA",grams=30,price=65,
                                  color="#0286ff",slot="A1",tare=200,density=1.24,diameter=1.75,
                                  flow=.97,pa=.023,barcode="001234",memo="private"))
        self.order = dict(id=1,version=1,quantity=3,grams=500,refill="on",request_id="plan")
        self.receipt = dict(id=1,version=1,quantity=2,grams=500,price=60,tare=180,request_id="delivery")

    def test_partial_and_retry(self):
        for _ in range(2):
            change(self.db,"order",self.order)
            change(self.db,"receive",self.receipt)
        state = snapshot(self.db)
        self.assertEqual(len(state["reels"]),3)
        self.assertEqual(state["shopping"][0]["quantity"],1)
        self.assertEqual(state["reels"][0]["density"],1.24)
        self.assertIsNone(state["reels"][0]["slot"])
        self.assertEqual(state["reels"][0]["tare"],180)
        received=state["reels"][0]
        self.assertEqual((received["nominal"],received["flow"],received["pa"]),(500,.97,.023))
        self.assertEqual((received["barcode"],received["memo"]),("",""))
        self.assertEqual(state["reels"][-1]["grams"],30)
        with self.assertRaises(ValueError):
            change(self.db,"receive",dict(self.receipt,version=2,request_id="over"))
        self.assertEqual(snapshot(self.db),state)
        change(self.db,"receive",dict(self.receipt,version=2,quantity=1,request_id="end"))
        self.assertFalse(snapshot(self.db)["shopping"])

    def test_cancel_does_not_remove_reels(self):
        change(self.db,"order",self.order)
        change(self.db,"receive",self.receipt)
        change(self.db,"cancel_order",dict(id=1,version=2,request_id="cancel"))
        self.assertEqual(len(snapshot(self.db)["reels"]),3)

    def test_timer(self):
        data = dict(id=1,version=1,temperature=42.5,minutes=60,request_id="start")
        change(self.db,"dry",data)
        with self.assertRaisesRegex(ValueError,"Trwa suszenie"):
            change(self.db,"weigh",dict(data,gross=220))
        with self.assertRaises(ValueError):
            change(self.db,"dry",dict(data,request_id="other"))
        with self.assertRaises(ValueError):
            change(self.db,"archive",data)
        change(self.db,"cancel_dry",dict(id=1,request_id="stop"))
        self.assertEqual(snapshot(self.db)["drying"][0]["status"],"cancelled")
        change(self.db,"dry",dict(data,request_id="again"))
        change(self.db,"finish_dry",dict(id=2,request_id="finish"))
        self.assertEqual(snapshot(self.db)["drying"][0]["status"],"finished")

    def test_mixed_delivery_and_restore(self):
        from contextlib import closing
        from recovery import export, recover
        change(self.db,"order",dict(self.order,quantity=5,refills=3,note="Sklep"))
        order,=snapshot(self.db)["shopping"]
        self.assertEqual((order["refills"],order["quantity"],order["note"]),(3,5,"Sklep"))
        for bad in [dict(refills=3),dict(refills=-1),dict(quantity=3,refills=0),{}]:
            with self.assertRaises(ValueError):
                change(self.db,"receive",dict(self.receipt,**bad))
        self.assertEqual(len(snapshot(self.db)["reels"]),1)
        for _ in range(2):
            change(self.db,"receive",dict(self.receipt,refills=1,refill_tare=143.25))
        state=snapshot(self.db)
        order,=state["shopping"]
        self.assertEqual((order["quantity"],order["refills"]),(3,2))
        self.assertEqual([(x["refill"],x["tare"]) for x in state["reels"][:2]],[(False,180),(True,143.25)])
        with closing(connect(":memory:")) as target:
            recover(target,export(self.db),True)
            self.assertEqual(snapshot(target),state)
            change(target,"receive",dict(self.receipt,version=2,request_id="rest",refills=2))
            last,=snapshot(target)["shopping"]
            self.assertEqual((last["quantity"],last["refills"]),(1,0))
            change(target,"receive",dict(self.receipt,version=3,request_id="final",quantity=1))
            self.assertFalse(snapshot(target)["shopping"])
            self.assertEqual(sum(r["refill"] for r in snapshot(target)["reels"]),3)

    def test_migrated_thresholds_and_mixed_order(self):
        from contextlib import closing
        from migrate import build
        from recovery import export, recover
        sample=dict(spools=[dict(id=13,material="PLA",remaining_g=149.51,is_refill=True)],
                    settings=dict(low_spool_threshold_g=100,material_reserves_g=dict(PLA=300,PETG=0),language="pl"),
                    shopping_items=[dict(material="PLA",color_name="Sunrise",note="Sklep",
                                         qty=5,spool_qty=2,refill_qty=3,label_weight=1000)])
        with closing(connect(":memory:")) as target:
            report=build(target,sample)
            self.assertEqual((report["refills"],report["reserves"],report["skipped_settings"]),(1,3,1))
            s=snapshot(target)
            self.assertTrue(s["reels"][0]["refill"])
            self.assertEqual({r["material"]:r["grams"] for r in s["reserves"]},{"":100,"PLA":300,"PETG":0})
            self.assertEqual(s["shopping"][0]["refills"],3)
            change(target,"receive",dict(self.receipt,refills=1,refill_tare=130))
            change(target,"reserve",dict(scope="material",material="pla",grams=0,version=1,request_id="limit"))
            with self.assertRaisesRegex(ValueError,"Próg"):
                change(target,"reserve",dict(scope="material",material="PLA",grams=10,version=1,request_id="stale"))
            with closing(connect(":memory:")) as restored:
                recover(restored,export(target),True)
                self.assertEqual(snapshot(restored),snapshot(target))
        sample["shopping_items"][0]["qty"]=6
        with closing(connect(":memory:")) as target:
            with self.assertRaisesRegex(ValueError,"sumie szpul"):
                build(target,sample)

    def test_import_only_shopping(self):
        import json
        from recovery import handle
        from contextlib import closing
        body=json.dumps(dict(shopping_items=[dict(material="PLA",qty=4,refill_qty=2)]))
        with closing(connect(":memory:")) as target:
            staged=handle(target,"/legacy-preview",body)
            self.assertEqual(staged["report"]["shopping"],1)
            handle(target,"/recover",staged["document"])
            row,=snapshot(target)["shopping"]
            self.assertIsNone(row["price"])
            self.assertEqual(row["refills"],2)

    def test_planned_time_caps_elapsed_and_cancelled_does_not_count(self):
        from unittest.mock import patch
        data=dict(id=1,version=1,minutes=120,temperature=48)
        for i,(start,minutes,action) in enumerate([(1000,160,"finish_dry"),(15000,75,"finish_dry"),
                                                  (23000,150,"cancel_dry")]):
            with patch("workshop.time.time",return_value=start):
                change(self.db,"dry",dict(data,request_id=f"timer-{i}"))
            with patch("workshop.time.time",return_value=start+minutes*60):
                change(self.db,action,dict(id=i+1,request_id=f"end-{i}"))
        state=snapshot(self.db)
        self.assertEqual([(d["logged"],d["remaining"]) for d in state["drying"]],[(0,120),(75,45),(120,0)])
        info=state["reels"][0]["drying"]
        self.assertEqual(info["last"],8200)
        self.assertEqual(info["due"],8200+30*86400)
        change(self.db,"dry_interval",dict(category="pla",version=0,days=0,request_id="off"))
        self.assertIsNone(snapshot(self.db)["reels"][0]["drying"]["due"])
        with self.assertRaisesRegex(ValueError,"odstęp"):
            change(self.db,"dry_interval",dict(category="pla",version=0,days=30,request_id="stale"))

    def test_migrated_dry_history_and_preferences(self):
        from contextlib import closing
        from migrate import build
        from recovery import export, recover
        from datetime import datetime
        sample=dict(spools=[dict(id=13,material="PA6-GF",remaining_g=51)],
                    settings=dict(dry_days_pla=30,dry_days_pa_tpu=4,dry_days_petg_abs=7),
                    drying_logs=[dict(spool_id=13,dried_at="2026-03-28T02:00:00+01:00",duration_hours=12,temp_c=80)])
        with closing(connect(":memory:")) as target:
            report=build(target,sample)
            self.assertEqual((report["dry_intervals"],report["skipped_settings"]),(3,0))
            state=snapshot(target)
            self.assertEqual(state["drying"][0]["logged"],720)
            self.assertEqual(state["reels"][0]["drying"]["due"],
                             datetime.fromisoformat("2026-04-01T01:00:00+00:00").timestamp())
            with closing(connect(":memory:")) as restored:
                recover(restored,export(target),True)
                self.assertEqual(snapshot(restored),state)

    def test_drying_material_groups_and_time_bounds(self):
        from workshop import cycle_minutes,dry_profile
        self.assertEqual(dry_profile("pet-g"),("petg_abs",65,8))
        self.assertEqual(dry_profile("PAPER"),("pla",55,6))
        self.assertEqual(dry_profile("PPA-CF"),("pa_tpu",100,12))
        self.assertEqual(dry_profile("TPU 95A"),("pa_tpu",70,8))
        self.assertEqual(cycle_minutes(15,35*60),(15,0))
        self.assertEqual(cycle_minutes(360,19*60+59),(19,341))
        self.assertEqual(cycle_minutes(90,90*60),(90,0))
        self.assertEqual(cycle_minutes(20,-60),(0,20))
