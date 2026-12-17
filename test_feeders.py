from contextlib import closing
import json
from unittest import TestCase
from feeders import sync,estimate
from inventory import connect,change,snapshot
from migrate import build
from recovery import export,recover
from telemetry import Monitor


class Assignments(TestCase):
    def setUp(self):
        self.db=connect(":memory:")
        self.addCleanup(self.db.close)
        self.now=0
        self.monitor=Monitor(lambda:self.now)
        self.tray=dict(id=0,tray_type="PLA",tray_color="00AE42FF",tag_uid="E5F60718",
                       tray_sub_brands="PLA Basic",remain=60,tray_weight=750)
        self.reel=dict(name="Green",material="PLA",color="#00ae42",grams=512,price=65,tare=185,slot="A1")
        self.send(self.tray)

    def send(self,*trays):
        self.monitor.update(dict(print=dict(ams=dict(ams=[dict(id=0,tray=list(trays))]))))

    def preview(self):
        return sync(self.db,self.monitor)["changes"][0]

    def test_color_search_uses_local_terms_without_rewriting_profile(self):
        from feeders import color_terms
        self.assertIn("Bambu Green", color_terms("PLA","Basic","#00AE42"))
        self.assertIn("zielony", color_terms("PLA","Basic","#00AE42"))
        self.assertNotIn("Bambu Green",color_terms("PETG","HF","#00AE42"))
        self.assertEqual(color_terms("PLA","","#ffffff"),"White biały")
        self.assertEqual(color_terms("PLA","","#001077"),"Dark Blue ciemny niebieski")
        self.assertEqual(color_terms("PLA","","bad"),"")
        change(self.db,"add",dict(self.reel,subtype="Basic",name="A"))
        reel,=snapshot(self.db)["reels"]
        self.assertEqual(reel["name"],"A")
        self.assertIn("zielony",reel["colorTerms"])
        self.assertNotIn("colorTerms",export(self.db))

    def test_create_once_move_and_manual_lock(self):
        row=self.preview()
        self.assertEqual((row["action"],row["grams"]),("create",450))
        self.assertEqual(row["subtype"],"Basic")
        self.assertIn("Bambu Green",row["name"])
        self.assertNotIn("digest",json.dumps(self.monitor.read()))
        self.assertNotIn("E5F60718",json.dumps(row))
        request=dict(token=row["token"],grams=448.25,tare=180,price=81)
        sync(self.db,self.monitor,request)
        with self.assertRaises(ValueError):
            sync(self.db,self.monitor,request)
        self.send(dict(self.tray,id=2))
        matched=self.preview()
        self.assertEqual(matched["action"],"match")
        sync(self.db,self.monitor,matched)
        reel,=snapshot(self.db)["reels"]
        self.assertEqual(reel["subtype"],"Basic")
        self.assertEqual((reel["slot"],reel["grams"],reel["nominal"]),("A3",448.25,750))
        change(self.db,"edit",dict(self.reel,slot="A3",id=1,version=2,locked=True))
        self.send(dict(self.tray,id=1))
        self.assertIsNone(self.preview()["action"])
        change(self.db,"archive",dict(id=1,version=3))
        self.assertIsNone(self.preview()["action"])
        self.assertFalse(snapshot(self.db)["reels"][0]["locked"])

    def test_manual_binding_and_privacy(self):
        change(self.db,"add",self.reel)
        row=self.preview()
        self.assertEqual(row["action"],"bind")
        sync(self.db,self.monitor,row)
        self.assertTrue(snapshot(self.db)["reels"][0]["tagged"])
        self.assertNotIn("E5F60718",export(self.db))
        self.assertNotIn("digest",json.dumps(snapshot(self.db)))
        change(self.db,"edit",dict(self.reel,id=1,version=2,forgetTag=True))
        self.assertFalse(snapshot(self.db)["reels"][0]["tagged"])

    def test_reject_ambiguous_stale_or_changed(self):
        row=dict(self.preview(),grams=450,tare=180,price=60)
        self.send(self.tray,dict(self.tray,id=1))
        self.assertIsNone(self.preview()["action"])
        for event in (lambda:None,lambda:self.send(dict(self.tray,tag_uid="12345678")),
                      lambda:self.send(),lambda:self.monitor.connection("offline")):
            event()
            with self.assertRaises(ValueError):
                sync(self.db,self.monitor,row)
        self.monitor.connection("waiting")
        self.send(self.tray)
        with self.assertRaises(ValueError):
            sync(self.db,self.monitor,row)
        row.update(token=self.preview()["token"])
        self.now=31
        self.monitor.update(dict(print=dict(bed_temper=45)))
        with self.assertRaises(ValueError):
            sync(self.db,self.monitor,row)
        self.assertEqual(snapshot(self.db)["reels"],[])

    def test_recheck_inventory(self):
        row=dict(self.preview(),grams=500,tare=0,price=65)
        change(self.db,"add",dict(self.reel,slot=""))
        self.assertIsNone(self.preview()["action"])
        with self.assertRaises(ValueError):
            sync(self.db,self.monitor,row)
        self.assertIsNone(snapshot(self.db)["reels"][0]["slot"])

    def test_restore_manual_lock_and_tag(self):
        report=build(self.db,dict(slots=[dict(title="A1",manual_lock=True,spool_id=43)],
                    spools=[dict(id=43,tag_uid="e5f60718",material="PLA",remaining_g=10)]))
        self.assertEqual((report["linked_tags"],report["locked_slots"]),(1,1))
        with closing(connect(":memory:")) as target:
            recover(target,export(self.db),True)
            reel=snapshot(target)["reels"][0]
            self.assertTrue(reel["tagged"] and reel["locked"])
            self.assertIsNone(sync(target,self.monitor)["changes"][0]["action"])

    def test_import_duplicate_tags(self):
        report=build(self.db,dict(spools=[dict(id=i,tag_uid="ABCDEF12",material="PLA",remaining_g=5)
                                          for i in [3,4]]))
        self.assertEqual((report["linked_tags"],report["skipped_tags"]),(0,2))

    def test_capacity_estimate(self):
        for remain,capacity,result in [(0,0,1000),(-1,750,750),(None,1000,1000),(60,750,450),(101,99999,1000)]:
            self.assertEqual(estimate(remain,capacity)[1],result)

    def test_conflicting_material_and_duplicate_address(self):
        change(self.db,"add",dict(self.reel,material="PETG"))
        self.assertIn("Niezgodny materiał",self.preview()["reason"])
        self.send(self.tray,dict(self.tray,tag_uid="11111111"))
        with self.assertRaises(ValueError):
            self.preview()


class Palette(TestCase):
    def test_exact_colors_are_specific_to_the_material_line(self):
        from feeders import palette, shade, variant
        colors=palette()
        self.assertEqual(len(colors),len({(r["material"],r["subtype"],r["color"]) for r in colors}))
        for r in colors:
            self.assertEqual(shade(r["material"],r["subtype"],r["color"][1:].lower()),(r["label"],True))
        self.assertEqual(variant("PLA","PLA"," gfa00 "),"Basic")
        self.assertEqual(variant("PETG","","GFA00"),"")
        self.assertEqual(shade("PLA","Basic","FEC600"),("Sunflower Yellow",True))
        self.assertEqual(shade("PLA","Matte","9B9EA0"),("Ash Gray",True))
        self.assertFalse(shade("PLA","Basic","9B9EA0")[1])
        self.assertEqual(shade("PLA","Basic","123456"),("Dark Blue",False))
        self.assertEqual(shade("PETG","HF","000000"),("Black",True))
        for value in (None,"#ffffff","zzzzzz","aa"):
            self.assertEqual(shade("PLA","Basic",value),(None,False))

    def test_approximation_never_matches_rfid_by_name(self):
        from feeders import compatible
        reel=dict(material="PLA",subtype="Basic",color="#123456")
        self.assertFalse(compatible(reel,dict(material="PLA",variant="Basic",color="123457")))
        monitor=Monitor()
        tray=dict(id=0,tray_type="PLA",tray_info_idx="GFA00",tray_color="123456FF",tag_uid="ABCDEF012")
        monitor.update(dict(print=dict(ams=dict(ams=[dict(id=0,tray=[tray])]),
                                       vt_tray=dict(tray,tray_sub_brands="Private lot"))))
        report=monitor.read()["values"]
        self.assertNotIn("Private lot",str(report))
        self.assertNotIn("ABCDEF012",str(report))
        self.assertEqual(report["slots"]["A1"]["colorName"],"Dark Blue")
        self.assertFalse(report["slots"]["A1"]["exactColor"])
        with closing(connect(":memory:")) as db:
            row=sync(db,monitor)["changes"][0]
            self.assertIn("≈ Dark Blue",row["name"])
            self.assertEqual(row["color"],"123456")
