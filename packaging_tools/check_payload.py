"""Verify packaged application files against the checkout used by the test-kit job."""
from pathlib import Path
import sys
import tarfile
from zipfile import ZipFile

from packaging_tools.build import MODULES, ROOT


def compare(name, expected, actual):
    if actual != expected:
        raise ValueError(f"Package differs from checkout: {name}")


def check(folder, root=ROOT):
    web = {p.name: p.read_bytes() for p in (root/"web").iterdir()
           if p.suffix in {".js", ".mjs", ".css", ".html"}}
    if "index.html" not in web:
        raise ValueError("Missing web application")
    with ZipFile(folder/"SpoolPilot-V2-Dev.apk") as apk:
        names = apk.namelist()
        for name, content in web.items():
            path = "assets/"+name
            if names.count(path) != 1:
                raise ValueError(f"Missing or duplicate APK asset: {path}")
            compare(path, content, apk.read(path))
        for abi in ("arm64-v8a", "armeabi-v7a", "x86_64"):
            if not any(path.startswith(f"lib/{abi}/libpython") and path.endswith(".so")
                       for path in names):
                raise ValueError(f"Missing Python runtime for {abi}")
    expected = {"web/"+name: content for name, content in web.items()}
    expected.update({name: (root/name).read_bytes() for name in MODULES})
    with tarfile.open(folder/"SpoolPilot-V2-Dev-Pi-arm64.tar.gz", "r:gz") as archive:
        names = archive.getnames()
        for name, content in expected.items():
            path = "SpoolPilot-V2/"+name
            if names.count(path) != 1 or not archive.getmember(path).isfile():
                raise ValueError(f"Missing or duplicate Pi file: {path}")
            with archive.extractfile(path) as stream:
                compare(path, content, stream.read(len(content)+1))
    print(f"Verified {len(web)} web files in APK and Pi archive, {len(MODULES)} Pi modules and 3 Android ABIs")


if __name__ == "__main__":
    check(Path(sys.argv[1]))
