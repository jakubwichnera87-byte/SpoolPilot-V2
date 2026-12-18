"""Optional read-only Bambu LAN connection."""
import json
import re
import ssl
import socket
import hashlib
import printer_profile
from pathlib import Path
from threading import Event, Thread


def printer_tls(cert_file):
    pem = Path(cert_file).read_text(encoding="ascii").strip()
    return pem_tls(pem)


def pem_tls(pem):
    if pem.count("-----BEGIN CERTIFICATE-----") != 1:
        raise ValueError("Oczekiwano jednego certyfikatu drukarki")
    expected = ssl.PEM_cert_to_DER_cert(pem)

    class DeviceSocket(ssl.SSLSocket):
        def do_handshake(self, *args, **kwargs):
            try:
                super().do_handshake(*args, **kwargs)
                if self.getpeercert(binary_form=True) != expected:
                    raise ssl.SSLCertVerificationError("Nieznany certyfikat drukarki")
            except (ssl.SSLWantReadError, ssl.SSLWantWriteError):
                raise
            except OSError:
                self.close()
                raise

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.sslsocket_class = DeviceSocket
    context.check_hostname = False  # Exact device certificate, including when connected by IP.
    if hasattr(ssl,"VERIFY_X509_PARTIAL_CHAIN"):
        context.load_verify_locations(cadata=pem)
        context.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
    else:
        # DeviceSocket verifies the exact DER before any application bytes.
        context.verify_mode = ssl.CERT_NONE
    return context


def certificate(host,port=8883):
    """First contact only. No MQTT credentials or application messages on this socket."""
    import stations
    host=stations.address(host)
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version=ssl.TLSVersion.TLSv1_2
    ctx.check_hostname=False
    ctx.verify_mode=ssl.CERT_NONE
    try:
        with socket.create_connection((host,port),timeout=6) as sock:
            with ctx.wrap_socket(sock,server_hostname=host) as stream:
                raw=stream.getpeercert(binary_form=True)
                stream.settimeout(0.5)
                try:
                    stream.unwrap().close()
                except OSError:
                    pass
        if not raw or len(raw)>8000:
            raise ValueError()
        return dict(pem=ssl.DER_cert_to_PEM_cert(raw),
                    fingerprint=hashlib.sha256(raw).digest().hex(":").upper())
    except (ValueError,OSError) as exc:
        raise ValueError("Nie udało się odczytać certyfikatu drukarki na porcie 8883.") from exc


def settings(path,db,data):
    import stations
    if data.get("mode")=="certificate":
        host=stations.address(data.get("host"))
        stations.check_device(db,data.get("serial"),host)
        return certificate(host)
    if data.get("mode")=="forget":
        try:
            printer_profile.forget(path)
        except OSError as exc:
            raise ValueError("Nie można usunąć zapisanego połączenia.") from exc
        return dict(forgotten=True)
    return None


def local_readings(monitor,recorder,*,binding=None):
    import sqlite3
    projection={}
    report=monitor.read(projection=projection)
    if recorder and projection:
        try:
            estimate=recorder.forecast(**projection,binding=binding)
        except (sqlite3.Error,ValueError,OSError):
            estimate=dict(reason="verify")
        if estimate:
            report["values"]["forecast"]=estimate
            if binding is not None and "after" in estimate:
                from capture import identity
                binding["identity"]=identity(recorder.device,projection["task"])
    return report


def start(monitor, host, serial, code, cert, port=8883, on_report=None, files=None,
          username="bblp",remember=None):
    from paho.mqtt import client as mqtt
    if not host or not re.fullmatch(r"[a-zA-Z0-9]{5,40}",serial) or not code:
        raise ValueError("Sprawdź adres, numer seryjny i kod LAN")
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.tls_set_context(cert if isinstance(cert,ssl.SSLContext) else printer_tls(cert))
    client.username_pw_set(username,code)
    client.reconnect_delay_set(2,60)
    topic = f"device/{serial}/report"
    stop = Event()

    def request():
        client.publish(f"device/{serial}/request",
                       json.dumps({"pushing":{"sequence_id":"0","command":"pushall"}}))

    def connected(c, userdata, flags, reason, properties):
        if reason.is_failure:
            monitor.connection("denied")
            return
        monitor.connection("waiting")
        c.subscribe(topic)

    def subscribed(c, userdata, mid, reasons, properties):
        nonlocal remember
        if stop.is_set():
            return
        if not reasons or any(reason.is_failure for reason in reasons):
            monitor.connection("denied")
        else:
            if remember:
                try:
                    remember()
                except Exception:
                    monitor.save_error=True
                remember=None
            request()

    def message(c, userdata, msg):
        if stop.is_set() or msg.topic != topic or msg.retain or len(msg.payload)>1048576:
            return
        try:
            envelope=json.loads(msg.payload)
            if files and isinstance(envelope,dict) and monitor.announce(envelope.get("print")):
                monitor.track_file(files)
                return
            if monitor.update(envelope):
                if on_report:
                    on_report(monitor.read(private=True,capture=True)["values"])
                if files:
                    monitor.track_file(files)
        except (ValueError,RecursionError):
            return

    def disconnected(*args):
        if monitor.read()["status"]!="denied":
            monitor.connection("offline")

    def refresh():
        while not stop.wait(30):
            if client.is_connected() and monitor.needs_full_report():
                request()

    client.on_connect = connected
    client.on_subscribe = subscribed
    client.on_message = message
    client.on_disconnect = disconnected
    client.on_connect_fail = disconnected
    monitor.source="cloud" if username!="bblp" else "lan"
    monitor.save_error=False
    monitor.connection("connecting",serial=serial)
    client.connect_async(host,port,keepalive=30)
    client.loop_start()
    Thread(target=refresh,daemon=True).start()

    def shutdown():
        stop.set()
        client.disconnect()
        client.loop_stop()
        monitor.connection("disabled")

    return shutdown


def session(monitor,path,db,data,listener=None):
    """Start a manually confirmed LAN session from local settings."""
    from capture import Recorder
    from printer_files import PrinterFiles
    import stations
    if data.get("mode")=="cloud":
        import bambu
        from http.client import HTTPException
        from http.cookies import CookieError
        serial=data.get("serial")
        stations.check_device(db,serial)
        try:
            broker,user,token=bambu.account.broker(data.get("session"),serial)
            recorder=Recorder(path,serial)
            region=next(key for key,host in bambu.BROKERS.items() if host==broker)
            def consume(values):
                recorder(values)
                monitor.track_cloud(lambda ids:bambu.active_plan(region,serial,token,ids))
                if listener:
                    listener(values)
            shutdown=start(monitor,broker,serial,token,ssl.create_default_context(),
                           on_report=consume,username=user)
            return shutdown,recorder,None
        except (ImportError,TypeError,OSError,HTTPException,CookieError,RuntimeError,
                ValueError,bambu.CloudError,RecursionError) as exc:
            monitor.connection("disabled")
            raise ValueError("Sprawdź sesję Bambu Cloud, wybór drukarki i połączenie MQTT.") from exc
    if data.get("mode")=="saved":
        data=printer_profile.load(path)
    host=stations.address(data.get("host"))
    try:
        code,serial,pem=(data[k] for k in ("code","serial","pem"))
        if not re.fullmatch(r"[!-~]{4,64}",code) or not re.fullmatch(r"[a-zA-Z0-9]{5,40}",serial):
            raise ValueError()
        if (len(pem.encode("utf-8"))>12000 or "PRIVATE KEY" in pem
                or not pem.strip().startswith("-----BEGIN CERTIFICATE-----")
                or not pem.strip().endswith("-----END CERTIFICATE-----")):
            raise ValueError()
        tls=pem_tls(pem.strip())
    except (ValueError,KeyError,TypeError,AttributeError,OSError) as exc:
        raise ValueError("Sprawdź numer seryjny, kod i certyfikat PEM.") from exc
    stations.check_device(db,serial,host)
    recorder=Recorder(path,serial)
    files=PrinterFiles(host,code,tls)
    try:
        def recorded(values):
            recorder(values)
            if listener:
                listener(values)
        remember=None
        if data.get("remember") is True:
            remember=lambda:printer_profile.save(path,host,serial,code,pem.strip())
        shutdown=start(monitor,host,serial,code,tls,on_report=recorded,files=files,remember=remember)
    except (ImportError,OSError,ValueError,RuntimeError) as exc:
        files.close()
        monitor.connection("disabled")
        raise ValueError("Nie udało się uruchomić MQTT. Sprawdź instalację modułu LAN.") from exc
    return shutdown,recorder,files
