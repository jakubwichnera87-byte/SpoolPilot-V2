"""Loopback-only implicit FTPS fixture with independent data TLS negotiation."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import socket
import ssl
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase, main

import lan
from printer_files import PrinterFiles, request, valid
from test_slices import project


def serve(listener,control,data,content,size,commands,reverse=None,duplicate=False):
    with listener.accept()[0] as raw:
        raw.settimeout(6)
        try:
            sock=control.wrap_socket(raw,server_side=True)
        except ssl.SSLError:
            return
    with sock, sock.makefile("rb") as stream, socket.create_server(("127.0.0.1",0)) as passive:
        passive.settimeout(6)
        port=passive.getsockname()[1]
        if reverse:
            port=reverse(port)
        sock.sendall(b"220 Ready\r\n")
        while line:=stream.readline():
            command=line.decode().strip()
            commands.append(command)
            if command in ("NLST","RETR part.3mf"):
                sock.sendall(b"150 Opening\r\n")
                with passive.accept()[0] as raw:
                    raw.settimeout(6)
                    try:
                        with data.wrap_socket(raw,server_side=True) as channel:
                            channel.sendall(content)
                    except ssl.SSLError:
                        return
                sock.sendall(b"226 Complete\r\n")
                return
            response={"USER bblp":"331 Password","PASS test-code":"230 Logged in",
                      "PBSZ 0":"200 Buffer","PROT P":"200 Private","CWD /cache":"250 Ready",
                      "PASV":f"227 Entering Passive Mode (192,0,2,1,{port//256},{port%256})",
                      "SIZE part.gcode.3mf":f"213 {size}" if duplicate else "550 Missing",
                      "TYPE I":"200 Binary","TYPE A":"200 ASCII","SIZE part.3mf":f"213 {size}"}
            sock.sendall((response[command]+"\r\n").encode())


class Transfer(TestCase):
    @classmethod
    def setUpClass(cls):
        temp=TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root=Path(temp.name)
        cls.cert=[]
        for i in ("device","other"):
            subprocess.run(["openssl","req","-newkey","rsa:2048","-nodes","-x509","-days","1",
                            "-subj","/CN=test","-keyout",i+".key","-out",i+".pem"],
                           cwd=cls.root,capture_output=True,check=True)
            ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(cls.root/(i+".pem"),cls.root/(i+".key"))
            cls.cert.append(ctx)

    def transfer(self,content,action="open",control=0,data=0,size=None):
        with socket.create_server(("127.0.0.1",0)) as listener, ThreadPoolExecutor(1) as pool:
            listener.settimeout(6)
            self.commands=[]
            server=pool.submit(serve,listener,self.cert[control],self.cert[data],content,
                               size if size is not None else len(content),self.commands)
            self.source=PrinterFiles("127.0.0.1","test-code",lan.printer_tls(self.root/"device.pem"),
                                     listener.getsockname()[1])
            self.addCleanup(self.source.close)
            result=json.loads(request(self.source,json.dumps(dict(action=action,folder="/cache",name="part.3mf"))))
            server.result()
            return result

    def test_task_file_in_separate_stream(self):
        from printer_files import locate_job,inspect_job
        payload=project({"Metadata/plate_2.gcode":"; total layer number: 4\n; filament used [g] = 0, 45.12\n; filament_type = PLA;PETG",
                         "Metadata/plate_3.gcode":"; total layer number: 4\n; filament used [g] = 12"})
        with socket.create_server(("127.0.0.1",0)) as server, ThreadPoolExecutor(1) as pool:
            server.settimeout(5)
            commands=[]
            job=pool.submit(serve,server,self.cert[0],self.cert[0],payload,len(payload),commands)
            client=PrinterFiles("127.0.0.1","test-code",lan.printer_tls(self.root/"device.pem"),server.getsockname()[1])
            self.addCleanup(client.close)
            choices=locate_job("part","Metadata/plate_2.gcode",2)
            self.assertEqual(inspect_job(client,choices,4),dict(grams=45.12,plate=2,layers=4,single=True,material="PETG"))
            self.assertIsNone(client.token)
            job.result()
        self.assertEqual(commands[-1],"RETR part.3mf")
        self.assertFalse(locate_job("part","/tmp/part.3mf",2))
        self.assertFalse(locate_job("part","Metadata/plate_2.gcode",1))
        self.assertFalse(locate_job("../part","",1))

    def test_two_cache_entries_never_select_an_arbitrary_plate(self):
        from printer_files import locate_job,inspect_job
        with socket.create_server(("127.0.0.1",0)) as server, ThreadPoolExecutor(1) as pool:
            server.settimeout(5)
            commands=[]
            job=pool.submit(serve,server,self.cert[0],self.cert[0],b"",400,commands,duplicate=True)
            client=PrinterFiles("127.0.0.1","test-code",lan.printer_tls(self.root/"device.pem"),server.getsockname()[1])
            self.addCleanup(client.close)
            self.assertEqual(inspect_job(client,locate_job("part","Metadata/plate_2.gcode","2"),4),dict(reason="ambiguous"))
            job.result()
            self.assertFalse(any(c.startswith("RETR ") for c in commands))

    def test_wrong_archive_checksum(self):
        from printer_files import inspect_job
        payload=project({"Metadata/plate_2.gcode":"; total layer number: 4\n; filament used [g] = 45.12"})
        with socket.create_server(("127.0.0.1",0)) as server, ThreadPoolExecutor(1) as pool:
            server.settimeout(5)
            waiter=pool.submit(serve,server,self.cert[0],self.cert[0],payload,len(payload),[])
            client=PrinterFiles("127.0.0.1","test-code",lan.printer_tls(self.root/"device.pem"),server.getsockname()[1])
            self.addCleanup(client.close)
            self.assertEqual(inspect_job(client,(("/cache","part.3mf",2),),4,"a"*32),dict(reason="identity"))
            waiter.result()

    def test_listing(self):
        result=self.transfer(b"file.txt\r\n/cache/part.3mf\r\n../bad.gcode\r\nA B.GCODE\r\n","list")
        self.assertEqual(result,dict(files=["A B.GCODE","part.3mf"]))
        self.assertIn("PROT P",self.commands)
        for name in ("../file.3mf","x\r\nDELE y.gcode","x\\y.gcode","-l.gcode","*.3mf"):
            self.assertFalse(valid(name))

    def test_cached_plate(self):
        content=project({"Metadata/plate_1.gcode":"; filament used [g] = 4",
                         "Metadata/plate_2.gcode":"; filament used [g] = 5"})
        result=self.transfer(content)
        self.assertEqual(result["plates"],[1,2])
        args=dict(action="inspect",token=result["token"],plate=2)
        first=self.source.started
        self.assertEqual(self.source.perform(args)["grams"],5)
        self.source.expire(result["token"],first-1)
        self.assertIsNotNone(self.source.stream)
        self.source.perform(dict(args,action="release"))
        with self.assertRaises(ValueError):
            self.source.perform(args)

    def test_expiry(self):
        result=self.transfer(b"; filament used [g] = 4")
        self.source.expire(result["token"],self.source.started)
        self.assertIsNone(self.source.stream)
        self.assertIsNone(self.source.timer)

    def test_wrong_certificates_and_truncation(self):
        self.assertIn("error",self.transfer(b"abc",control=1))
        self.assertFalse(self.commands)
        self.assertIn("error",self.transfer(b"abc",data=1))
        self.assertIn("Niepełny",self.transfer(b"abc",size=5)["error"])
        self.assertIn("64 MiB",self.transfer(b"abc",size=67108865)["error"])
        self.assertNotIn("RETR part.3mf",self.commands)


if __name__=="__main__":
    main()
