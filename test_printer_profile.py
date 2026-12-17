import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from contextlib import closing

import printer_profile as profile
from inventory import connect
from recovery import export


class Profile(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.enterContext(patch.dict(os.environ,XDG_CONFIG_HOME=tmp.name))
        self.path=self.root/"station.sqlite"
        self.data=dict(host="192.168.10.2",serial="UNIT01",code="secret-lan",pem="example-certificate")

    def test_roundtrip_replacement_forget_and_no_backup(self):
        profile.save(self.path,**self.data)
        first=profile.location(self.path).read_bytes()
        for value in self.data.values():
            self.assertNotIn(value.encode(),first)
        self.assertEqual(profile.load(self.path),self.data)
        if os.name!="nt":
            self.assertEqual(profile.location(self.path).stat().st_mode & 0o777,0o600)
        profile.save(self.path,**dict(self.data,code="second-value"))
        self.assertNotEqual(profile.location(self.path).read_bytes(),first)
        self.assertEqual(profile.load(self.path)["code"],"second-value")
        with closing(connect(self.path)) as db:
            self.assertNotIn("second-value",export(db))
        profile.forget(self.path)
        self.assertFalse(profile.location(self.path).exists())
        with self.assertRaises(ValueError):
            profile.load(self.path)

    def test_tampering_and_permissions(self):
        profile.save(self.path,**self.data)
        file=profile.location(self.path)
        if os.name!="nt":
            file.chmod(0o644)
            with self.assertRaises(ValueError):
                profile.load(self.path)
            file.chmod(0o600)
        data=bytearray(file.read_bytes())
        data[len(data)//2]^=1
        file.write_bytes(data)
        with self.assertRaises(ValueError):
            profile.load(self.path)
