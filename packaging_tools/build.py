"""Build unsigned development packages from explicit application inputs."""
from hashlib import sha256
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "dist"
MODULES = ["diagnostics.py","printer_profile.py","studio.py","stations.py","printer_files.py","bambu.py","capture.py","repair.py","combine.py","cloud.py","feeders.py","maintenance.py","inventory.py","recovery.py","workshop.py","pairing.py","lan.py","migrate.py","server.py","slices.py","telemetry.py"]
DOCS = ["README.md","PARITY.md","DESIGN.md","requirements-lan.txt","requirements-pi.txt"]


def run(*args):
    subprocess.run(args,cwd=ROOT,check=True)


def windows(work):
    run(sys.executable,"-m","PyInstaller","--noconfirm","--clean","--onedir",
        "--specpath",work,"--workpath",work/"build","--distpath",OUT,
        "--name","SpoolPilot-V2","--add-data",str(ROOT/"web")+":web",
        "--copy-metadata","paho-mqtt",ROOT/"server.py")
    run("dotnet","build",ROOT/"desktop/SpoolPilotDesktop.csproj","-c","Release",
        "-o",OUT/"SpoolPilot-V2")
    compiler = shutil.which("iscc") or Path(os.environ["ProgramFiles(x86)"])/"Inno Setup 6"/"ISCC.exe"
    run(compiler,"/Qp",ROOT/"packaging_tools/windows.iss")
    return OUT/"SpoolPilot-V2-Dev-Windows-x64.exe"


def pi(work):
    folder = work/"SpoolPilot-V2"
    folder.mkdir()
    for name in MODULES+DOCS:
        shutil.copyfile(ROOT/name,folder/name)
    (folder/"web").mkdir()
    for item in (ROOT/"web").iterdir():
        if item.suffix in {".js",".mjs",".css",".html"} and not item.is_symlink():
            shutil.copyfile(item,folder/"web"/item.name)
    run(sys.executable,"-m","pip","install","--no-compile","--no-deps","--only-binary=:all:",
        "--target",folder,"-r","requirements-pi.txt")
    target = OUT/"SpoolPilot-V2-Dev-Pi-arm64.tar.gz"
    with tarfile.open(target,"w:gz") as archive:
        archive.add(folder,arcname=folder.name)
    return target


if __name__=="__main__":
    OUT.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        package = (windows if os.name=="nt" else pi)(Path(tmp))
    digest = sha256(package.read_bytes()).hexdigest()
    (OUT/"SHA256SUMS.txt").write_text(f"{digest}  {package.name}\n",encoding="ascii")
    print(package.name,digest)
