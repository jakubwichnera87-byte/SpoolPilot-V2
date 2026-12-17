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

    def test_cost_settings_are_defaults_only(self):
        self.data["settings"]=dict(energy_cost_per_kwh=1.2,printer_avg_watts=100,default_cost_per_kg=60)
        self.write()
        report=migrate(self.source,self.target)
        self.assertEqual((report["cost_defaults"],report["skipped_settings"]),(3,0))
        with closing(connect(self.target)) as db:
            state=snapshot(db)
            self.assertEqual(state["defaults"],dict(rate=1.2,watts=100,price=60,revision=1))
            self.assertEqual(state["jobs"][0]["power_cost"],25)
            self.assertEqual(state["reels"][1]["price"],7250)
            self.assertEqual(state["reels"][0]["price"],0)

    def test_invalid_settings_are_isolated(self):
        self.data["settings"]=dict(energy_cost_per_kwh=0,printer_avg_watts=-5,default_cost_per_kg="12.345",
                                   api_key="private")
        self.write()
        report=migrate(self.source,self.target)
        self.assertEqual((report["cost_defaults"],report["skipped_settings"]),(1,3))
        with closing(connect(self.target)) as db:
            self.assertEqual(snapshot(db)["defaults"],dict(rate=0,watts=None,price=None,revision=1))
        self.assertNotIn(b"private",self.target.read_bytes())

    def test_reconciliation_separates_archived_stock_and_missing_costs(self):
        from migrate import reconcile
        self.data["prints"].append(dict(id=105,title="Test",status="cancelled",filament_grams=0.01,
                                        energy_cost_pln=0))
        self.write()
        totals=migrate(self.source,self.target)["verified"]
        self.assertEqual(totals,dict(active_g=934.15,archived_g=5,printed_g=65.86,
                                    material_pln=4.77,energy_pln=0.25,missing_material=1,missing_energy=0))
        with closing(connect(self.target)) as db:
            db.execute("UPDATE reels SET grams=grams+CASE id WHEN 1 THEN 1 ELSE -1 END")
            with self.assertRaisesRegex(ValueError,"szpuli"):
                reconcile(db,self.data,{-5:1,14:2})
            db.rollback()
            db.execute("UPDATE jobs SET material_cost=0 WHERE material_cost IS NULL")
            with self.assertRaisesRegex(ValueError,"koszt"):
                reconcile(db,self.data,{-5:1,14:2})

    def test_foreign_keys_never_alias_boolean_or_float_to_integer(self):
        for invalid in [True, 1.0, "1"]:
            for section, key in [("drying_logs", "spool_id"), ("shopping_items", "source_spool_id"),
                                 ("prints", "printer_id"), ("maintenance_logs", "maintenance_item_id")]:
                with self.subTest(section=section, invalid=invalid):
                    row = dict(self.data["prints"][0], printer_id=1)
                    row[key] = invalid
                    sample = {"spools":[dict(id=1,material="PLA",remaining_g=55)],section:[row]}
                    self.source.write_text(json.dumps(sample))
                    with self.assertRaisesRegex(ValueError,"Identyfikator"):
                        migrate(self.source,self.target)
                    self.assertFalse(self.target.exists())

    def test_printer_name_from_config_only_and_missing_link(self):
        self.data["printer_config"]=dict(id=7,name="Studio",access_code="omit-secret")
        self.data["prints"][0]["printer_id"]=7
        self.data["prints"].append(dict(id=101,title="Brak",status="finished",filament_grams=1,printer_id=8))
        self.write()
        report=migrate(self.source,self.target)
        self.assertEqual(report["missing_links"],1)
        self.assertNotIn(b"omit-secret",self.target.read_bytes())
        with closing(connect(self.target)) as db:
            jobs=snapshot(db)["jobs"]
            self.assertEqual({j["title"]:j["printer"] for j in jobs},{"Projekt":"Studio","Brak":""})

    def test_duplicate_printer_prevents_ambiguous_import(self):
        self.data["printers_list"]=[dict(id=1,name="A"),dict(id=1,name="B")]
        self.write()
        with self.assertRaisesRegex(ValueError,"identyfikator drukarki"):
            migrate(self.source,self.target)
        self.assertFalse(self.target.exists())

    def test_archive_only_export_and_long_offline_id(self):
        key = -9007199254740993
        self.data = {"archived_spools": [dict(id=key, brand="Fil", material="PLA", remaining_g=5)]}
        self.write()
        preview = migrate(self.source)
        self.assertEqual(preview, migrate(self.source, self.target))
        self.assertEqual(preview["spool_ids"], {str(key): 1})
        self.assertEqual(preview["renumbered"], 1)
        self.assertEqual(preview["verified"]["archived_g"], 5)
        with closing(connect(self.target)) as db:
            self.assertTrue(snapshot(db)["reels"][0]["archived"])

    def test_id_map_includes_unchanged_and_deduplicated_archive(self):
        self.data["spools"].insert(0,dict(id=1,material="PETG",remaining_g=1))
        self.write()
        report = migrate(self.source)
        self.assertEqual(report["spool_ids"], {"1": 1, "-5": 2, "14": 3})
        self.assertEqual(report["renumbered"], 2)

    def test_conflict_never_creates_database(self):
        self.data["archived_spools"]=[dict(self.data["archived_spools"][0],remaining_g=4)]
        self.write()
        with self.assertRaises(ValueError):
            migrate(self.source,self.target)
        self.assertFalse(self.target.exists())

    def test_energy_import(self):
        self.data["prints"][0].update(energy_kwh=0.095,duration_seconds=3600)
        self.write()
        migrate(self.source,self.target)
        with closing(connect(self.target)) as db:
            job=snapshot(db)["jobs"][0]
            self.assertEqual((job["energy"]["mwh"],job["energy"]["seconds"]),(95000,3600))
            self.assertEqual(job["power_cost"],25)
            self.assertIsNone(job["energy"]["tariff"])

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

    def test_prior_cloud_record_and_weigh_dates(self):
        from cloud import parse
        from test_cloud import task
        from recovery import export, recover
        self.data["prints"][0]["cloud_task_id"]="99998888777"
        self.data["spools"][0]["last_weighed_at"]="2026-01-01T14:00:00.501+01:00"
        self.write()
        report=migrate(self.source,self.target)
        self.assertEqual((report["cloud_ids"],report["weigh_dates"]),(1,1))
        with closing(connect(self.target)) as source,closing(connect(":memory:")) as db:
            document=export(source)
            self.assertNotIn("99998888777",document)
            recover(db,document,True)
            with self.assertRaisesRegex(ValueError,"20.0.3"):
                parse(db,dict(task(),id=99998888777))
            self.assertEqual(parse(db,task())["protected"],[1])
            self.assertIsNone(snapshot(db)["reels"][-1]["reference"])

    def test_migrated_cloud_replay_via_lan(self):
        from capture import observe
        from recovery import export, recover
        from inventory import change
        self.data["prints"][0]["cloud_task_id"]=801
        self.write()
        migrate(self.source,self.target)
        with closing(connect(self.target)) as source,closing(connect(":memory:")) as db:
            recover(db,export(source),True)
            original=snapshot(db)
            for phase in ("RUNNING","PAUSE","FINISH"):
                observe(db,"SERIAL",dict(task="801",state=phase,active="A2",layer_num=1))
            self.assertEqual(snapshot(db),original)
            observe(db,"SERIAL",dict(task="802",state="RUNNING",layer_num=1,active="A2"))
            observe(db,"SERIAL",dict(task="802",state="FINISH"))
            run,=snapshot(db)["runs"]
            change(db,"job",dict(run=run["id"],runRevision=run["revision"],id=1,version=1,
                                 grams=13.12,title="Next",wh=10,rate=1))
            state=snapshot(db)
            self.assertEqual(state["reels"][-1]["grams"],921.03)
            self.assertEqual(len(state["jobs"]),2)

    def test_repeated_cloud_ids_warn_without_discarding_history(self):
        self.data["prints"][0]["cloud_task_id"]=801
        self.data["prints"].append(dict(self.data["prints"][0],id=101,cloud_task_id="801"))
        self.write()
        report=migrate(self.source,self.target)
        self.assertEqual((report["prints"],report["cloud_ids"],report["repeated_cloud_ids"]),(2,2,1))
        with closing(connect(self.target)) as db:
            self.assertEqual(snapshot(db)["reels"][-1]["grams"],934.15)

    def test_replay_closes_pending_run_from_older_v2_without_debit(self):
        from capture import observe
        from cloud import task_digest
        from inventory import change
        from recovery import export, recover, obstacle
        self.write()
        migrate(self.source,self.target)
        with closing(connect(self.target)) as source,closing(connect(":memory:")) as db:
            observe(source,"DEVICE",dict(state="RUNNING",task="801",layer_num=1,active="A2"))
            observe(source,"DEVICE",dict(state="FINISH",task="801"))
            run,=snapshot(source)["runs"]
            with source:
                source.execute("INSERT INTO legacy_cloud VALUES(1,?)",(task_digest(801),))
            recover(db,export(source),True)
            observe(db,"DEVICE",dict(state="FINISH",task="801"))
            self.assertFalse(snapshot(db)["runs"])
            self.assertIsNone(obstacle(db))
            with self.assertRaisesRegex(ValueError,"20.0.3"):
                change(db,"job",dict(run=run["id"],runRevision=run["revision"]))
            self.assertEqual(snapshot(db)["reels"][-1]["grams"],934.15)

    def test_invalid_exported_weighing_keeps_old_debits_out_of_stock(self):
        from inventory import change
        from recovery import export, recover
        from cloud import parse
        from test_cloud import task
        self.data["prints"][0].update(completed_at="2025-03-29T23:15:00Z",slot_breakdown=[])
        self.data["spools"][0]["last_weighed_at"]="broken-private-value"
        self.write()
        result=migrate(self.source,self.target)
        self.assertEqual(result["invalid_weigh_dates"],1)
        with closing(connect(self.target)) as source,closing(connect(":memory:")) as db:
            document=export(source)
            self.assertNotIn("broken-private-value",document)
            recover(db,document,True)
            self.assertIsNone(snapshot(db)["reels"][-1]["legacyWeighed"])
            old=dict(task(),startTime=None,endTime="2020-01-01T10:00:00Z")
            self.assertEqual(parse(db,old)["protected"],[1])
            self.assertEqual(parse(db,dict(old,endTime="2099-01-01T00:00:00Z"))["protected"],[])
            entry=dict(id=1,version=1,grams=65.85,mode="debit",prior=0)
            with self.assertRaisesRegex(ValueError,"ważeniu"):
                change(db,"link-usage",dict(id=1,usage=[entry]))
            change(db,"link-usage",dict(id=1,usage=[dict(entry,mode="history")]))
            self.assertEqual(snapshot(db)["reels"][-1]["grams"],934.15)

    def test_usage_rules_survive_backup(self):
        from inventory import change
        from recovery import export, recover
        self.data["spools"]=[
            dict(id=14,brand="A",material="PLA",remaining_g=102,cost_per_kg=80,
                 last_weighed_at="2025-03-30 11:10:00"),
            dict(id=-5,brand="B",material="PLA",remaining_g=67,cost_per_kg=50)]
        self.data["archived_spools"]=[]
        self.data["prints"][0].update(completed_at="2025-03-29T23:15:00Z",filament_grams=45,
            cost_pln=3.15,slot_breakdown=[dict(spool_id=14,grams=30),
                dict(spool_id=-5,grams=10.12),dict(spool_id=-5,grams=4.88)])
        self.write()
        report=migrate(self.source,self.target)
        self.assertEqual((report["editable_jobs"],report["history_only_lines"]),(1,1))
        with closing(connect(self.target)) as source,closing(connect(":memory:")) as db:
            recover(db,export(source),True)
            state=snapshot(db)
            self.assertEqual([r["grams"] for r in state["reels"]],[67,102])
            self.assertEqual([u["grams"] for u in state["jobs"][0]["usage"]],[30,15])
            change(db,"correct",dict(id=1,usage=[dict(id=1,revision=1,grams=32),
                                                  dict(id=2,revision=1,grams=12)]))
            state=snapshot(db)
            self.assertEqual([r["grams"] for r in state["reels"]],[70,102])
            self.assertEqual(state["jobs"][0]["material_cost"],316)
            self.assertEqual(state["jobs"][0]["power_cost"],25)
            change(db,"weigh",dict(id=2,version=2,gross=71))
            change(db,"correct",dict(id=1,usage=[dict(id=1,revision=2,grams=34),
                                                  dict(id=2,revision=2,grams=15)]))
            self.assertEqual([r["grams"] for r in snapshot(db)["reels"]],[71,102])

    def test_incomplete_cost_and_mass(self):
        from inventory import change
        job=self.data["prints"][0]
        job.update(cost_pln=4.77,slot_breakdown=[dict(spool_id=-5,grams=65.85)])
        self.data["prints"].extend([
            dict(job,id=101,cost_pln=None),
            dict(job,id=102,cost_pln=3.21),
            dict(job,id=103,filament_grams=10)])
        self.write()
        report=migrate(self.source,self.target)
        self.assertEqual((report["editable_jobs"],report["readonly_jobs"],report["summary_only"]),(1,2,1))
        with closing(connect(self.target)) as db:
            for i in [2,3,4]:
                with self.assertRaises(ValueError):
                    change(db,"correct",dict(id=i,usage=[dict(id=1,revision=1,grams=20)]))
            change(db,"correct",dict(id=1,usage=[dict(id=1,revision=1,grams=12.50)]))
            self.assertEqual(snapshot(db)["reels"][-1]["grams"],934.15)

    def test_single_and_history_references(self):
        from inventory import change
        base=dict(id=1,title="Bracket",status="success",spool_id=-5,filament_grams=10,
                  completed_at="2025-03-29T23:15:00Z",cost_pln=.73)
        self.data["prints"]=[
            base,dict(base,id=2,status="unfinished",slot_breakdown=[]),
            dict(base,id=3,slot_breakdown=[dict(spool_id=None,history_spool_id=-5,grams=10)]),
            dict(base,id=4,slot_breakdown=[dict(spool_id=None,grams=10)]),
            dict(base,id=5,slot_breakdown=[dict(spool_id=-5,grams=4),
                                           dict(history_spool_id=-5,grams=6)]),
            dict(base,id=6,spool_id=14,status="cancelled",cost_pln=None)]
        self.write()
        report=migrate(self.source,self.target)
        self.assertEqual((report["single_spool"],report["history_only_lines"]),(3,2))
        self.assertEqual((report["summary_only"],report["missing_links"]),(1,1))
        with closing(connect(self.target)) as db:
            state=snapshot(db)
            jobs=list(reversed(state["jobs"]))
            self.assertEqual([j["failed"] for j in jobs],[0,1,0,0,0,1])
            self.assertEqual(jobs[3]["usage"],[])
            self.assertEqual(jobs[5]["usage"][0]["reel_id"],2)
            self.assertEqual(state["reels"][-1]["grams"],934.15)
            for i in [3,5]:
                change(db,"correct",dict(id=i,usage=[dict(id=1,revision=1,grams=12)]))
                self.assertEqual(snapshot(db)["reels"][-1]["grams"],934.15)
            change(db,"correct",dict(id=1,usage=[dict(id=1,revision=1,grams=12)]))
            self.assertEqual(snapshot(db)["reels"][-1]["grams"],932.15)

    def test_link_unassigned_once_and_atomic(self):
        from inventory import change
        job=self.data["prints"][0]
        job.update(completed_at="2025-03-29T23:15:00Z",slot_breakdown=[],filament_grams=20)
        self.write()
        migrate(self.source,self.target)
        with closing(connect(self.target)) as db:
            first=dict(id=1,version=1,grams=15,mode="debit",prior=10)
            other=dict(id=2,version=2,grams=5,mode="debit",prior=0)
            payload=dict(id=1,usage=[first,other])
            with self.assertRaisesRegex(ValueError,"archiwum"):
                change(db,"link-usage",payload)
            self.assertEqual(snapshot(db)["reels"][-1]["grams"],934.15)
            self.assertFalse(snapshot(db)["jobs"][0]["usage"])
            other["mode"]="history"
            change(db,"link-usage",payload)
            with self.assertRaises(ValueError):
                change(db,"link-usage",payload)
            state=snapshot(db)
            self.assertEqual([r["grams"] for r in state["reels"]],[5,929.15])
            self.assertEqual([u["history_only"] for u in state["jobs"][0]["usage"]],[0,1])
            self.assertEqual(state["jobs"][0]["material_cost"],477)
            self.assertFalse(state["jobs"][0]["usage"][0]["editable"])

    def test_link_weighed_job_only_in_history(self):
        from inventory import change
        job=self.data["prints"][0]
        job.update(completed_at="2025-03-29T23:15:00Z",slot_breakdown=[])
        self.data["spools"][0]["last_weighed_at"]="2025-03-30 11:10:00"
        self.write()
        migrate(self.source,self.target)
        with closing(connect(self.target)) as db:
            entry=dict(id=1,version=1,grams=65.85,mode="debit",prior=0)
            with self.assertRaisesRegex(ValueError,"ważeniu"):
                change(db,"link-usage",dict(id=1,usage=[entry]))
            entry["mode"]="history"
            change(db,"link-usage",dict(id=1,usage=[entry]))
            self.assertEqual(snapshot(db)["reels"][-1]["grams"],934.15)

    def test_creation_date_for_display_only(self):
        from inventory import change
        from recovery import export, recover
        self.data["prints"][0].update(created_at="2026-03-29T03:30:25+02:00",
                                      slot_breakdown=[],energy_cost_pln=None)
        self.write()
        result=migrate(self.source,self.target)
        self.assertEqual((result["undated"],result["creation_dates"]),(0,1))
        with closing(connect(self.target)) as source,closing(connect(":memory:")) as db:
            recover(db,export(source),True)
            job,=snapshot(db)["jobs"]
            self.assertTrue(job["creationOnly"])
            self.assertEqual(job["created"],"2026-03-29T01:30:25+00:00")
            self.assertEqual(job["power_cost"],25)
            row=dict(id=1,version=1,grams=65.85,mode="debit",prior=0)
            with self.assertRaisesRegex(ValueError,"tylko historia"):
                change(db,"link-usage",dict(id=1,usage=[row]))
            self.assertEqual(snapshot(db)["reels"][-1]["grams"],934.15)

    def test_conflicting_material_keeps_numbers_but_cannot_charge_again_after_restore(self):
        from inventory import change
        from recovery import export, recover
        self.data["spools"]=[dict(id=11,material="PLA",remaining_g=804,cost_per_kg=50),
                             dict(id=12,material="PETG",remaining_g=305,cost_per_kg=50)]
        self.data["archived_spools"]=[]
        self.data["slots"]=[]
        base=dict(id=18,status="finished",title="Sample",filament_grams=20,cost_pln=1,energy_pln=.35,
                  completed_at="2025-01-01T10:00:00Z",filament_type="PETG",spool_id=11)
        mixed=[dict(spool_id=11,grams=8,filament_type="PLA Matte"),
               dict(spool_id=12,grams=12,filament_type="PETG-HF")]
        self.data["prints"]=[base,dict(base,id=19,slot_breakdown=mixed),
            dict(base,id=20,completed_at="",created_at=base["completed_at"],
                 slot_breakdown=[mixed[0],dict(mixed[1],filament_type="PLA")]),
            dict(base,id=21,spool_id=None,history_spool_id=12,filament_type="PLA")]
        self.write()
        preview=migrate(self.source)
        self.assertEqual(preview,migrate(self.source,self.target))
        self.assertEqual((preview["material_conflicts"],preview["summary_only"],preview["editable_jobs"]),(3,3,1))
        with closing(connect(self.target)) as source,closing(connect(":memory:")) as db:
            recover(db,export(source),True)
            state=snapshot(db)
            before=[(r["grams"],r["version"]) for r in state["reels"]]
            jobs=list(reversed(state["jobs"]))
            self.assertTrue(jobs[2]["creationOnly"])
            self.assertEqual(len(jobs[1]["usage"]),2)
            for i in (0,2,3):
                job=jobs[i]
                self.assertEqual((job["grams"],job["material_cost"],job["power_cost"]),(20,100,35))
                self.assertTrue(job["materialConflict"])
                self.assertEqual(job["usage"],[])
                self.assertNotIn("SP-",job["reel"])
                entry=dict(id=2 if not i else 1,version=1,grams=20,mode="debit",prior=0)
                with self.assertRaisesRegex(ValueError,"Niezgodne materiały"):
                    change(db,"link-usage",dict(id=job["id"],usage=[entry]))
                change(db,"link-usage",dict(id=job["id"],usage=[dict(entry,mode="history")]))
                with self.assertRaises(ValueError):
                    change(db,"link-usage",dict(id=job["id"],usage=[entry]))
            after=snapshot(db)
            self.assertEqual([(r["grams"],r["version"]) for r in after["reels"]],before)

    def test_plans_survive_without_paths_or_debits(self):
        from recovery import export, recover
        self.data["prints"]=[dict(id=i,title="test",status=status,filament_grams=12,
             planned_grams=planned,has_3mf=file,archive_3mf_path="private-path") for i,(status,planned,file) in enumerate([
                 ("completed",12.02,True),("completed",12.03,False),("failed",20,True),
                 ("completed",0,True),("completed","not-a-number",True)],1)]
        self.write()
        report=migrate(self.source,self.target)
        self.assertEqual([report[k] for k in ("with_plan","below_plan","file_without_plan","invalid_plan")],[3,1,2,1])
        with closing(connect(self.target)) as source, closing(connect(":memory:")) as target:
            document=export(source)
            self.assertNotIn("private-path",document)
            recover(target,document,True)
            state=snapshot(target)
            plans={r["request_id"]:r["legacyPlan"] for r in state["jobs"]}
            self.assertFalse(plans["legacy-1"]["below"])
            self.assertTrue(plans["legacy-2"]["below"])
            self.assertEqual(plans["legacy-2"]["grams"],12.03)
            self.assertFalse(plans["legacy-3"]["below"])
            self.assertIsNone(plans["legacy-4"]["grams"])
            self.assertEqual(sorted(r["grams"] for r in state["reels"]),[5,934.15])
