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
