"""Check downloaded development packages against their build manifests."""
from hashlib import file_digest
from pathlib import Path
import re
import shutil
import sys

ROOT=Path(__file__).resolve().parents[1]
PACKAGES={
    "SpoolPilot-V2-dev-windows-2022":"SpoolPilot-V2-Dev-Windows-x64.exe",
    "SpoolPilot-V2-dev-ubuntu-24.04-arm":"SpoolPilot-V2-Dev-Pi-arm64.tar.gz",
    "SpoolPilot-V2-Android-dev":"SpoolPilot-V2-Dev.apk",
}
DOCS=("README.md","ANDROID.md","PARITY.md","DESIGN.md","DEVICE_TESTS.md")


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream,"sha256").hexdigest()


def verify(folder,expected=None,manifest=None):
    if folder.is_symlink() or any(p.is_symlink() or not p.is_file() for p in folder.iterdir()):
        raise ValueError("Unexpected link or directory")
    raw=(folder/"SHA256SUMS.txt").read_bytes()
    if manifest is not None and raw!=manifest:
        raise ValueError("Manifest changed during transfer")
    match=re.fullmatch(rb"([0-9a-f]{64})  ([a-zA-Z0-9.-]+)\r?\n?",raw)
    if not match:
        raise ValueError("Expected one SHA-256 entry")
    checksum,name=(part.decode("ascii") for part in match.groups())
    if name not in PACKAGES.values() or (expected and name!=expected):
        raise ValueError("Unexpected package name")
    if set(p.name for p in folder.iterdir())!={name,"SHA256SUMS.txt"}:
        raise ValueError("Unexpected package contents")
    if (folder/name).stat().st_size==0 or digest(folder/name)!=checksum:
        raise ValueError("Downloaded package checksum mismatch")
    print("Downloaded package verified",name,checksum)
    return checksum


def bundle(downloads,out,commit,run):
    if not re.fullmatch("[0-9a-f]{40}",commit) or not re.fullmatch("[1-9][0-9]*",run):
        raise ValueError("Invalid source revision or run")
    if {p.name for p in downloads.iterdir()}!=set(PACKAGES):
        raise ValueError("Expected exactly three platform artifacts")
    hashes={name:verify(downloads/artifact,name) for artifact,name in PACKAGES.items()}
    out.mkdir()
    for artifact,name in PACKAGES.items():
        shutil.copyfile(downloads/artifact/name,out/name)
        if digest(out/name)!=hashes[name]:
            raise ValueError("Package changed during assembly")
    for doc in DOCS:
        shutil.copyfile(ROOT/doc,out/doc)
    (out/"BUILD.txt").write_text(
        f"SpoolPilot V2 DEV\nCommit {commit}\n"
        f"https://github.com/jakubwichnera87-byte/SpoolPilot-V2/actions/runs/{run}\n"
        "Pakiety testowe. Użyj danych testowych i sprawdź DEVICE_TESTS.md.\n",encoding="utf-8")
    lines=[f"{digest(p)}  {p.name}\n" for p in sorted(out.iterdir())]
    (out/"SHA256SUMS.txt").write_text("".join(lines),encoding="ascii",newline="\n")


if __name__=="__main__":
    if len(sys.argv)==1:
        verify(ROOT/"verified",manifest=(ROOT/"dist"/"SHA256SUMS.txt").read_bytes())
    else:
        _,commit,run=sys.argv
        bundle(ROOT/"downloads",ROOT/"test-kit",commit,run)
