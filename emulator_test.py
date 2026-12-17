"""Run Android tests against an isolated TLS fixture on the CI runner."""
from contextlib import closing
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from pairing import PhoneServer
from inventory import connect, change


def run(*args):
    subprocess.run(args,check=True)


if __name__=="__main__":
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        db = root/"test.sqlite"
        with closing(connect(db)) as conn:
            change(conn,"add",dict(name="Serwer testowy",material="PLA",grams=410,
                                   price=80,color="#123456",tare=10))
        subprocess.run(["openssl","req","-newkey","rsa:2048","-nodes","-x509","-days","1",
                        "-subj","/CN=test","-keyout","test.key","-out","test.pem"],
                       cwd=root,capture_output=True,check=True)
        with PhoneServer("127.0.0.1",0,root/"test.pem",root/"test.key",db) as server:
            channel = f"tcp:{server.server_port}"
            run("adb","reverse",channel,channel)
            server.start()
            try:
                link = server.access.invite(writable=True,weighing=True)
                run("gradle","-p","android","connectedDebugAndroidTest",
                    "-Pandroid.testInstrumentationRunnerArguments.pairLink="+link)
                with closing(connect(db)) as conn:
                    assert conn.execute("SELECT shelf FROM reels WHERE id=1").fetchone()[0]=="Półka 7"
                    assert conn.execute("SELECT grams FROM reels WHERE id=1").fetchone()[0]==387.25
                    assert conn.execute("SELECT COUNT(*) FROM measurements WHERE reel_id=1").fetchone()[0]==1
                assert server.access.pending is None, "Emulator did not claim pairing link"
            finally:
                server.shutdown()
                run("adb","reverse","--remove",channel)
