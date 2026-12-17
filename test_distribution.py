from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from packaging_tools.verify_download import PACKAGES, DOCS, bundle, digest, verify


class Distribution(TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.downloads=self.root/"downloads"
        self.out=self.root/"out"
        for key,name in PACKAGES.items():
            folder=self.downloads/key
            folder.mkdir(parents=True)
            (folder/name).write_bytes(name.encode())
            (folder/"SHA256SUMS.txt").write_bytes(f"{digest(folder/name)}  {name}\r\n".encode())
        self.folder=self.downloads/key
        self.package=folder/name
        self.manifest=folder/"SHA256SUMS.txt"
        self.enterContext(redirect_stdout(StringIO()))

    def test_exact_package_set_and_final_manifest(self):
        verify(self.folder,manifest=self.manifest.read_bytes())
        bundle(self.downloads,self.out,"a"*40,"123")
        lines=(self.out/"SHA256SUMS.txt").read_text().splitlines()
        checked=set()
        for line in lines:
            checksum,name=line.split("  ")
            self.assertEqual(digest(self.out/name),checksum)
            checked.add(name)
        self.assertEqual(checked,{*PACKAGES.values(),*DOCS,"BUILD.txt"})
        self.assertIn("a"*40,(self.out/"BUILD.txt").read_text())

    def test_no_extra_files_wrong_platform_or_corrupted_bytes(self):
        with self.assertRaises(ValueError):
            verify(self.folder,manifest=b"another build")
        with self.assertRaises(ValueError):
            verify(self.folder,expected="other")
        other=self.folder/"unlisted"
        other.write_bytes(b"unexpected")
        with self.assertRaises(ValueError):
            verify(self.folder)
        other.unlink()
        self.package.write_bytes(b"edited")
        with self.assertRaises(ValueError):
            bundle(self.downloads,self.out,"a"*40,"123")
        self.assertFalse(self.out.exists())

    def test_manifest_cannot_select_another_path(self):
        self.manifest.write_text("0"*64+"  ../secret\n")
        with self.assertRaises(ValueError):
            verify(self.folder)
