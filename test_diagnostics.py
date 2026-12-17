from contextlib import closing
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase

from capture import observe
from diagnostics import LIMIT,TOOL,report,serve
from inventory import change,connect


def rpc(method,key=1,**params):
    obj=dict(jsonrpc="2.0",method=method,params=params)
    if key is not None:
        obj["id"]=key
    return json.dumps(obj).encode()+b"\n"


class Diagnostics(TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory()))
        self.path=self.root/"private-user.sqlite"
        self.env=dict(os.environ,SPOOL_DB=str(self.path))
        self.command=[sys.executable,str(Path(__file__).with_name("server.py"))]
        self.init=rpc("initialize",protocolVersion="2025-11-25")+rpc("notifications/initialized",None)
        self.call=rpc("tools/call",5,name=TOOL["name"],arguments={})

    def test_no_database_creation_or_disclosure(self):
        result=subprocess.check_output([*self.command,"--diagnostics"],env=self.env,timeout=10)
        self.assertEqual(json.loads(result),dict(status="unavailable"))
        self.assertFalse(self.path.exists())
        self.path.write_bytes(b"private-secret")
        self.assertEqual(report(self.path),dict(status="unavailable"))
        self.assertEqual(self.path.read_bytes(),b"private-secret")

    def test_local_stdio_only_exports_numbers(self):
        with closing(connect(self.path)) as db:
            change(db,"add",dict(name="private-note",material="PLA",slot="A2",grams=924,
                                   color="#111111",price=60,tare=180))
            observe(db,"private-serial",dict(task="private-job",state="RUNNING",layer_num=1,
                    name="private-title",active="A2",slots=dict(A2=dict(material="PETG"))))
        before=self.path.read_bytes()
        raw=subprocess.check_output([*self.command,"--mcp"],env=self.env,timeout=10,
                                    input=self.init+rpc("tools/list",2)+self.call)
        self.assertNotIn(b"private",raw)
        init,tools,result=map(json.loads,raw.splitlines())
        self.assertEqual(init["result"]["capabilities"],dict(tools={}))
        self.assertEqual(tools["result"]["tools"],[TOOL])
        data=json.loads(result["result"]["content"][0]["text"])
        self.assertEqual(data["activeReels"],1)
        self.assertEqual(data["openRuns"],1)
        self.assertEqual(data["materialConflicts"],1)
        self.assertTrue(all(type(v) is int for k,v in data.items() if k!="status"))
        self.assertEqual(before,self.path.read_bytes())
        self.assertEqual(list(self.root.iterdir()),[self.path])

    def test_invalid_args_and_size_limits(self):
        out=BytesIO()
        body=(self.call+self.init+rpc("resources/read",2,uri="file:///private")+
              rpc("tools/call",3,name=TOOL["name"],arguments=dict(database="private"))+
              rpc("tools/call",4,name="private")+b"x"*(LIMIT+20)+b"\n{bad\n"+rpc("ping",9))
        serve(self.path,BytesIO(body),out)
        self.assertNotIn(b"private",out.getvalue())
        replies=list(map(json.loads,out.getvalue().splitlines()))
        self.assertEqual([r["error"]["code"] for r in replies if "error" in r],
                         [-32600,-32601,-32602,-32602,-32600,-32700])
        self.assertEqual(replies[-1]["result"],{})
        self.assertFalse(self.path.exists())
