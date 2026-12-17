from tempfile import TemporaryDirectory
from unittest import TestCase
from inventory import snapshot
from migrate import migrate, connect, closing, json, Path


class Migration(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.source = Path(tmp.name)/"export.json"
        self.target = self.source.with_suffix(".sqlite")
        old = dict(id=14, archived=True, material="ABS", remaining_g=5)
        self.data = dict(spools=[dict(id=-5, brand="Fil", material="PLA", rgba="aa2211ff",
                                      remaining_g=934.15, cost_per_kg=72.50),old],
                         archived_spools=[old],slots=[dict(title="A2",spool_id=-5)],
                         prints=[dict(id=100,status="finished",title="Projekt",filament_grams=65.85,
                                      completed_at="invalid",slot_breakdown=[dict(spool_id=-5)],
                                      energy_pln=0.25,cost_pln=4.77)],
                         cloud=dict(token="do-not-store-this-secret"))
        self.write()

    def write(self):
        self.source.write_text(json.dumps(self.data),encoding="utf-8")

    def test_preview_restore_and_protection(self):
        original = self.source.read_bytes()
        preview = migrate(self.source)
        self.assertFalse(self.target.exists())
        self.assertEqual(preview,migrate(self.source,self.target))
        self.assertEqual(self.source.read_bytes(),original)
        self.assertEqual((preview["active"],preview["archived"],preview["undated"]),(1,1,1))
        self.assertNotIn(b"do-not-store-this-secret",self.target.read_bytes())
        with closing(connect(self.target)) as db:
            state = snapshot(db)
            archived,active = state["reels"]
            self.assertTrue(archived["archived"])
            self.assertEqual((active["slot"],active["grams"],active["price"]),("A2",934.15,7250))
            job = state["jobs"][0]
            self.assertEqual((job["grams"],job["failed"],job["power_cost"]),(65.85,0,25))
            self.assertIsNone(job["created"])
        saved = self.target.read_bytes()
        with self.assertRaises(FileExistsError):
            migrate(self.source,self.target)
        self.assertEqual(saved,self.target.read_bytes())

    def test_conflict_never_creates_database(self):
        self.data["archived_spools"]=[dict(self.data["archived_spools"][0],remaining_g=4)]
        self.write()
        with self.assertRaises(ValueError):
            migrate(self.source,self.target)
        self.assertFalse(self.target.exists())

    def test_supply_links(self):
        self.data["drying_logs"] = [dict(spool_id=-5,dried_at="2025-01-03T00:00:00Z",
                                         duration_hours=2.5,temp_c=45)]
        self.data["shopping_items"] = [dict(source_spool_id=-5,qty=3),dict(source_spool_id=456,qty=4)]
        self.write()
        report=migrate(self.source,self.target)
        self.assertEqual((report["drying"],report["shopping"],report["skipped_supply"]),(1,1,1))
        with closing(connect(self.target)) as db:
            state=snapshot(db)
            self.assertEqual(state["drying"][0]["minutes"],150)
            self.assertEqual(state["shopping"][0]["quantity"],3)
            self.assertEqual(state["shopping"][0]["source"],state["drying"][0]["reel_id"])

    def test_profile_and_derived_net(self):
        reel=self.data["spools"][0]
        del reel["remaining_g"]
        reel.update(label_weight=750,weight_used=20.12,ean_barcode="0012345678905",
                    notes="Próbka koloru",flow_ratio=.98452,pa_k=0,diameter_mm=1.75,density_g_cm3=1.24)
        self.write()
        self.assertEqual(migrate(self.source,self.target)["derived_mass"],1)
        with closing(connect(self.target)) as db:
            r=snapshot(db)["reels"][-1]
            self.assertEqual((r["barcode"],r["memo"],r["nominal"]),("0012345678905","Próbka koloru",750))
            self.assertEqual((r["grams"],r["pa"],r["flow"],r["diameter"],r["density"]),
                             (729.88,0,.98452,1.75,1.24))

    def test_derived_mass_rejects_missing_or_excess_usage(self):
        self.data["spools"]=[dict(id=1,material="PLA",label_weight=500)]
        for used in (None,501):
            self.data["spools"][0]["weight_used"]=used
            self.write()
            with self.assertRaises(ValueError):
                migrate(self.source,self.target)
            self.assertFalse(self.target.exists())
