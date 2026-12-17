from unittest import TestCase
from inventory import connect, change, snapshot


class Inventory(TestCase):
    def setUp(self):
        self.db = connect(':memory:')
        self.addCleanup(self.db.close)
        self.reel = dict(name='A', material='PLA', grams=608, color='#000000',
                         slot='A1', tare=184, price='80.00')
        change(self.db,'add',self.reel)
        self.job = dict(id=1,version=1,title='Wydruk',grams=125,wh=250,rate='1.20',request_id='j1')

    def test_disjoint_text_edits_after_weighing_and_retry(self):
        def patch(**fields):
            change(self.db, "edit", dict(id=1,patch=fields))
        patch(shelf=dict(before="",after="B2"))
        change(self.db,"weigh",dict(id=1,version=2,gross=700))
        for _ in range(2):
            patch(memo=dict(before="",after="Nowa"),barcode=dict(before="",after="123"))
        item,=snapshot(self.db)["reels"]
        self.assertEqual((item["shelf"],item["memo"],item["barcode"]),("B2","Nowa","123"))
        self.assertEqual((item["version"],item["grams"],item["reference"]["grams"]),(4,516,516))
        with self.assertRaisesRegex(ValueError,"Konflikt"):
            patch(name=dict(before="A",after="B"),memo=dict(before="",after="Inna"))
        self.assertEqual(snapshot(self.db)["reels"],[item])

    def test_partial_profile_units_conflict_and_clear(self):
        def patch(**fields):
            changes={k:dict(before=a,after=b) for k,(a,b) in fields.items()}
            change(self.db,"edit",dict(id=1,patch=changes))
        def read():
            return snapshot(self.db)["reels"][0]
        patch(density=("",1.24),color=("#000000","#FFEEDD"),flow=("",0.984567))
        patch(diameter=(None,1.75),pa=("",0),nominal=("",721.25),
              material=("PLA","PETG"),subtype=("","HF"),price=("80.00","88.15"))
        stored=read()
        self.assertEqual((stored["density"],stored["diameter"],stored["pa"],stored["flow"]),
                         (1.24,1.75,0,0.984567))
        self.assertEqual((stored["nominal"],stored["material"],stored["subtype"],stored["price"]),
                         (721.25,"PETG","HF",8815))
        patch(price=(80,88.15),color=("#000000","#Ffeedd"))
        self.assertEqual(stored,read())
        with self.assertRaisesRegex(ValueError,"Konflikt"):
            patch(memo=("","New"),density=(1.24,1.05),flow=("",1.01))
        self.assertEqual(stored,read())
        patch(pa=("0",""),flow=("0.984567",""),color=("#Ffeedd","#123456"),diameter=(1.75,""))
        row=read()
        self.assertEqual((row["pa"],row["flow"],row["diameter"],row["density"]),(None,None,None,1.24))
        self.assertEqual(row["color"],"#123456")

    def test_bad_partial_profile_never_changes_other_fields(self):
        original=snapshot(self.db)
        for key,before,after in [("flow","",0),("diameter","",31),("density","",1.00001),
                                 ("price",80,"11.001"),("color","#000000","blue"),
                                 ("subtype","","X"*65),("material","PLA"," ")]:
            with self.subTest(key=key),self.assertRaises(ValueError):
                change(self.db,"edit",dict(id=1,patch={"shelf":dict(before="",after="R"),
                                                      key:dict(before=before,after=after)}))
            self.assertEqual(original,snapshot(self.db))

    def test_partial_edit_rejects_archive_invalid_and_missing_fields(self):
        for patch in [{}, {"grams":dict(before=608,after=10)}, {"memo":{"before":""}},
                      {"name":dict(before="A",after=" ")}, {"shelf":"B2"}]:
            with self.assertRaises(ValueError):
                change(self.db,"edit",dict(id=1,patch=patch))
        change(self.db,"archive",dict(id=1,version=1))
        with self.assertRaisesRegex(ValueError,"aktywnej"):
            change(self.db,"edit",dict(id=1,patch=dict(memo=dict(before="",after="A"))))

    def test_initial_weighing_reference(self):
        change(self.db,"add",dict(self.reel,slot="A2",weighed=True,tare=171.2,grams=750.03))
        change(self.db,"job",dict(self.job,id=2,grams=12.5))
        new,old=snapshot(self.db)["reels"]
        self.assertIsNone(old["reference"])
        self.assertEqual((new["reference"]["grams"],new["reference"]["used"],new["grams"]),
                         (750.03,12.5,737.53))

    def test_retry(self):
        for _ in range(2):
            change(self.db,'job',self.job)
        state = snapshot(self.db)
        self.assertEqual(len(state['jobs']),1)
        self.assertEqual(state['reels'][0]['grams'],483)
        self.assertEqual(state['jobs'][0]['material_cost'],1000)
        self.assertEqual(state['jobs'][0]['power_cost'],30)

    def test_occupied(self):
        with self.assertRaises(ValueError):
            change(self.db,'add',self.reel)

    def test_insufficient(self):
        with self.assertRaises(ValueError):
            change(self.db,'job',dict(self.job,grams=609))
        self.assertFalse(snapshot(self.db)['jobs'])

    def test_concurrent(self):
        change(self.db,'job',self.job)
        with self.assertRaises(ValueError):
            change(self.db,'edit',dict(self.reel,id=1,version=1))

    def test_bad_values(self):
        for x in [-1,0.005,'NaN','Infinity','1e999999999']:
            with self.assertRaises(ValueError):
                change(self.db,'job',dict(self.job,grams=x))

    def multi(self):
        change(self.db,'add',dict(self.reel,slot='A2',name='B',price='100'))
        change(self.db,'job',dict(self.job,usage=[
            dict(id=1,version=1,grams=30),dict(id=2,version=1,grams=15)]))
        return dict(id=1,usage=[dict(id=1,revision=1,grams=32),dict(id=2,revision=1,grams=12)])

    def test_correct_after_weighing(self):
        correction = self.multi()
        change(self.db,'edit',dict(self.reel,id=1,version=2,grams=570,price=10))
        change(self.db,'correct',correction)
        state = snapshot(self.db)
        self.assertEqual([x['grams'] for x in state['reels']],[596,570])
        job = state['jobs'][0]
        self.assertEqual((job['grams'],job['material_cost'],job['power_cost']),(44,376,30))
        self.assertEqual([u['weighed'] for u in job['usage']],[1,0])
        with self.assertRaises(ValueError):
            change(self.db,'correct',correction)

    def test_atomic_correction(self):
        correction = self.multi()
        before = snapshot(self.db)
        correction['usage'][1]['grams']=700
        with self.assertRaises(ValueError):
            change(self.db,'correct',correction)
        self.assertEqual(before,snapshot(self.db))

    def test_matching_measurement_and_later_job(self):
        correction = self.multi()
        change(self.db,'edit',dict(self.reel,id=1,version=2,grams=578,weighed=True))
        change(self.db,'job',dict(self.job,version=3,request_id='j2'))
        change(self.db,'correct',correction)
        change(self.db,'correct',dict(id=2,usage=[dict(id=1,revision=1,grams=100)]))
        self.assertEqual(snapshot(self.db)['reels'][1]['grams'],478)

    def test_duplicate_reels(self):
        with self.assertRaises(ValueError):
            change(self.db,'job',dict(self.job,usage=[self.job,self.job]))
        self.assertEqual(snapshot(self.db)['reels'][0]['grams'],608)

    def test_annotations_have_separate_revisions(self):
        change(self.db,'job',dict(self.job,printer='P1S',favorite='on'))
        first=snapshot(self.db)['jobs'][0]
        self.assertEqual((first['printer'],first['favorite']),('P1S',1))
        draft=dict(id=1,revision=1,note='Próbka',printer='A1')
        change(self.db,'annotate',draft)
        with self.assertRaises(ValueError):
            change(self.db,'annotate',draft)
        final=snapshot(self.db)['jobs'][0]
        self.assertEqual((final['note'],final['favorite']),('Próbka',0))
        self.assertEqual(final['usage'],first['usage'])

    def test_profile(self):
        change(self.db,'edit',dict(self.reel,id=1,version=1,diameter='1.75',density='1.24'))
        reel=snapshot(self.db)['reels'][0]
        self.assertEqual((reel['diameter'],reel['density']),(1.75,1.24))
        with self.assertRaises(ValueError):
            change(self.db,'edit',dict(self.reel,id=1,version=2,density=-1,grams=30))
        self.assertEqual(snapshot(self.db)['reels'][0],reel)
        change(self.db,'delete',dict(id=1,version=2))
        self.assertIsNone(self.db.execute("SELECT * FROM profiles").fetchone())

    def test_archive_and_fractional_usage(self):
        change(self.db,"archive",dict(id=1,version=1))
        self.assertIsNone(snapshot(self.db)["reels"][0]["slot"])
        with self.assertRaises(ValueError):
            change(self.db,"job",dict(self.job,version=2))
        change(self.db,"restore",dict(id=1,version=2))
        change(self.db,"job",dict(self.job,version=3,grams=12.34))
        change(self.db,"correct",dict(id=1,usage=[dict(id=1,revision=1,grams=10.19)]))
        state=snapshot(self.db)
        self.assertEqual(state["reels"][0]["grams"],597.81)
        self.assertEqual(state["jobs"][0]["material_cost"],82)

    def test_scale_precision_and_version(self):
        change(self.db,'job',self.job)
        payload=dict(id=1,version=2,gross='667.00',tare=1)
        change(self.db,'weigh',payload)
        state=snapshot(self.db)
        self.assertEqual(state['reels'][0]['grams'],483)
        self.assertTrue(state['jobs'][0]['usage'][0]['weighed'])
        with self.assertRaises(ValueError):
            change(self.db,'weigh',payload)
        for gross in ['183.99','184.001','NaN',None]:
            with self.assertRaises(ValueError):
                change(self.db,'weigh',dict(payload,version=3,gross=gross))
        self.assertEqual(state,snapshot(self.db))
        change(self.db,'weigh',dict(payload,version=3,gross='184.01'))
        self.assertEqual(snapshot(self.db)['reels'][0]['grams'],0.01)
        change(self.db,'archive',dict(id=1,version=4))
        with self.assertRaises(ValueError):
            change(self.db,'weigh',dict(payload,version=5))

    def test_reference_tracks_only_new_usage(self):
        def reference():
            return snapshot(self.db)['reels'][0]['reference']
        self.assertIsNone(reference())
        change(self.db,'job',self.job)
        change(self.db,'weigh',dict(id=1,version=2,gross=664))
        change(self.db,'job',dict(self.job,version=3,grams=11.11,request_id='j2'))
        self.assertEqual(reference()['grams'],480)
        self.assertEqual(reference()['used'],11.11)
        for job in (1,2):
            change(self.db,'correct',dict(id=job,usage=[dict(id=1,revision=1,grams=23.45)]))
        self.assertEqual(reference()['used'],23.45)
        change(self.db,'weigh',dict(id=1,version=5,gross=640))
        self.assertEqual(snapshot(self.db)['reels'][0]['drift'],-0.55)
        self.db.execute("INSERT INTO imported_usage VALUES(2,1,1,1)")
        self.assertIsNone(snapshot(self.db)['reels'][0]['drift'])
        self.db.execute("DELETE FROM imported_usage WHERE job_id=2")
        self.db.commit()
        change(self.db,'weigh',dict(id=1,version=6,gross=640))
        self.assertIsNone(snapshot(self.db)['reels'][0]['drift'])
        self.assertEqual(reference()['grams'],456)
        self.assertEqual(reference()['used'],0)

    def test_profile_limits_are_atomic(self):
        for extra in [dict(pa=-1),dict(flow=0),dict(flow=1.0000001),dict(nominal=-1),
                      dict(barcode=123),dict(memo="a"*1001)]:
            with self.assertRaises(ValueError):
                change(self.db,'edit',dict(self.reel,id=1,version=1,grams=500,**extra))
        r=snapshot(self.db)["reels"][0]
        self.assertEqual(r["version"],1)
        self.assertIsNone(r["reference"])

    def test_tariff_and_usage_correction(self):
        change(self.db,'job',dict(self.job,minutes=120,tariff='G12',lowMinutes=60,
                                  reduced='.4',watts=100,estimatePower='on'))
        job=snapshot(self.db)['jobs'][0]
        self.assertEqual(job['power_cost'],16)
        self.assertEqual(job['energy']['mwh'],200000)
        self.assertEqual(job['energy']['offpeak'],3600)
        change(self.db,'correct',dict(id=1,usage=[dict(id=1,revision=1,grams=100)]))
        self.assertEqual(snapshot(self.db)['jobs'][0]['energy'],job['energy'])

    def test_meter_rate_and_bad_split(self):
        for extra in [dict(tariff="G12",minutes=10,lowMinutes=11,reduced=.3),
                      dict(tariff="G12w",minutes=0),dict(estimatePower="on",watts=50),
                      dict(tariff="x"),dict(wh=-1)]:
            with self.assertRaises(ValueError):
                change(self.db,'job',dict(self.job,**extra))
        change(self.db,'job',dict(self.job,rate='1.2345',wh='200.5'))
        self.assertEqual(snapshot(self.db)['jobs'][0]['power_cost'],25)
