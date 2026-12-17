"""Optional read-only Bambu LAN connection."""
import json
import re
import ssl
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
    context.load_verify_locations(cadata=pem)
    context.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
    return context


def start(monitor, host, serial, code, cert, port=8883, on_report=None, files=None):
    from paho.mqtt import client as mqtt
    if not host or not re.fullmatch(r"[a-zA-Z0-9]{5,40}",serial) or not code:
        raise ValueError("Sprawdź adres, numer seryjny i kod LAN")
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.tls_set_context(cert if isinstance(cert,ssl.SSLContext) else printer_tls(cert))
    client.username_pw_set("bblp",code)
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
        if any(reason.is_failure for reason in reasons):
            monitor.connection("denied")
        else:
            request()

    def message(c, userdata, msg):
        if msg.topic != topic or msg.retain or len(msg.payload)>1048576:
            return
        try:
            if monitor.update(json.loads(msg.payload)):
                if on_report:
                    on_report(monitor.read(private=True)["values"])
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
        shutdown=start(monitor,host,serial,code,tls,on_report=recorded,files=files)
    except (ImportError,OSError,ValueError,RuntimeError) as exc:
        files.close()
        monitor.connection("disabled")
        raise ValueError("Nie udało się uruchomić MQTT. Sprawdź instalację modułu LAN.") from exc
    return shutdown,recorder,files
