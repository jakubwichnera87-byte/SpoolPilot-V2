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


def start(monitor, host, serial, code, cert, port=8883, on_report=None):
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
            if monitor.update(json.loads(msg.payload)) and on_report:
                on_report(monitor.read(private=True)["values"])
        except (ValueError,RecursionError):
            return

    def disconnected(*args):
        if monitor.read()["status"]!="denied":
            monitor.connection("offline")

    def refresh():
        while not stop.wait(30):
            if client.is_connected() and monitor.read()["status"] in ("waiting","stale"):
                request()

    client.on_connect = connected
    client.on_subscribe = subscribed
    client.on_message = message
    client.on_disconnect = disconnected
    client.on_connect_fail = disconnected
    monitor.connection("connecting")
    client.connect_async(host,port,keepalive=30)
    client.loop_start()
    Thread(target=refresh,daemon=True).start()

    def shutdown():
        stop.set()
        client.disconnect()
        client.loop_stop()
        monitor.connection("disabled")

    return shutdown
