from contextlib import closing
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import patch
from android.src.main.python.phone import fetch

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
                    session = json.loads((root/"phone-session").read_text())["session"]
                    self.assertFalse(state["writable"])
                    with self.assertRaises(ValueError):
                        fetch(session,"shelf",dict(id=1,database=server.identity,
                                                   operation="test",before="",after="N"))
                    edit_link = server.access.invite(writable=True)
                    state = json.loads(remote(tmp,"pair",edit_link))
                    self.assertTrue(state["writable"])
                    with patch("android.src.main.python.phone.fetch",side_effect=OSError):
                        self.assertTrue(json.loads(remote(tmp,"refresh",""))["cached"])
                        queue = json.loads(remote(tmp,"queue",json.dumps(dict(id=1,after="A1"))))
                        self.assertEqual(len(queue["pending"]),1)
                        self.assertTrue(json.loads(remote(tmp,"sync",""))["cached"])
                    def lose_response(*args):
                        fetch(*args)
                        raise OSError("dropped")
                    with patch("android.src.main.python.phone.fetch",side_effect=lose_response):
                        self.assertTrue(json.loads(remote(tmp,"sync",""))["cached"])
                    synced = json.loads(remote(tmp,"sync",""))
                    self.assertEqual(synced["summary"],{"duplicate":1})
                    self.assertEqual(synced["reels"][0]["shelf"],"A1")
                    self.assertEqual(synced["pending"],[])
                    with closing(connect(db)) as conn:
                        self.assertEqual(conn.execute("SELECT version FROM reels WHERE id=1").fetchone()[0],2)
                    server.access.revoke()
                    self.assertIn("error",json.loads(remote(tmp,"refresh","")))
                    self.assertFalse(json.loads(remote(tmp,"forget",""))["paired"])
                    self.assertFalse((root/"phone-session").exists())
                finally:
                    server.shutdown()


if __name__=="__main__":
    main()
