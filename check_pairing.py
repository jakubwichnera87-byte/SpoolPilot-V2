from contextlib import closing
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase, main

from pairing import PhoneServer
from inventory import connect, change
from android.src.main.python.phone import remote


class ReadOnly(TestCase):
    def test_pairing_round_trip(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = root/"test.sqlite"
            with closing(connect(db)) as conn:
                item = dict(name="Test",material="PLA",grams=100,price=80,color="#123456",tare=10)
                change(conn,"add",item)
                change(conn,"add",item)
                change(conn,"archive",dict(id=2,version=1))
            subprocess.run(["openssl","req","-newkey","rsa:2048","-nodes","-x509","-days","1",
                            "-subj","/CN=test","-keyout","test.key","-out","test.pem"],
                           cwd=root,capture_output=True,check=True)
            with PhoneServer("127.0.0.1",0,root/"test.pem",root/"test.key",db) as server:
                server.start()
                try:
                    link = server.access.invite()
                    fake = link.replace(server.access.fingerprint,"0"*64)
                    self.assertIn("error",json.loads(remote(tmp,"pair",fake)))
                    state = json.loads(remote(tmp,"pair",link))
                    self.assertEqual(len(state["reels"]),1)
                    self.assertNotIn("price",state["reels"][0])
                    self.assertIn("error",json.loads(remote(tmp,"pair",link)))
                    self.assertEqual(state,json.loads(remote(tmp,"refresh","")))
                    server.access.revoke()
                    self.assertIn("error",json.loads(remote(tmp,"refresh","")))
                    self.assertFalse(json.loads(remote(tmp,"forget",""))["paired"])
                    self.assertFalse((root/"phone-session").exists())
                finally:
                    server.shutdown()


if __name__=="__main__":
    main()
