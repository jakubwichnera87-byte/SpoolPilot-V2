import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from android.src.main.python.mobile import request


class MobileStore(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = str(Path(tmp.name)/"inventory.sqlite")

    def call(self,action,**kw):
        return json.loads(request(self.path,action,json.dumps(kw)))

    def test_mobile_job(self):
        self.assertTrue(self.call("/add",name="Rolka",material="PLA",grams=1000,
                                  color="#112233",price="65",tare=170)["ok"])
        self.assertTrue(self.call("/job",id=1,version=1,title="Uchwyt",grams=125,
                                  wh=0,rate=1,request_id="mobile-test")["ok"])
        saved = self.call("/state")
        self.assertEqual(saved["reels"][0]["grams"],875)
        self.assertEqual(saved["jobs"][0]["title"],"Uchwyt")
        self.assertIn("error",self.call("/edit",id=1,version=1))
        self.assertTrue(self.call("/weigh",id=1,version=2,gross=170)["ok"])
        self.assertEqual(self.call("/state")["reels"][0]["grams"],0)

    def test_only_local_operations(self):
        for action in ("/slice","/telemetry","/read","/pair"):
            self.assertIn("error",self.call(action))
        self.assertIn("error",self.call("/add",name="x"*20000))
        self.assertFalse(self.call("/state")["reels"])

    def test_mobile_recovery(self):
        self.call("/add",name="Rolka",material="PLA",grams=1000,
                  color="#112233",price="65",tare=170)
        doc=self.call("/backup")["document"]
        new_path=self.path+"-new"
        self.assertTrue(json.loads(request(new_path,"/preview",doc))["empty"])
        self.assertTrue(json.loads(request(new_path,"/recover",doc))["restored"])
        self.assertEqual(self.call("/state"),json.loads(request(new_path,"/state","{}")))
