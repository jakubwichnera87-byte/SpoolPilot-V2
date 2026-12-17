"""One device's most recent measurements, independent of MQTT transport."""
from feeders import fingerprint, variant, shade, LINES
from contextlib import contextmanager
from hashlib import sha256
import secrets
import math
import re
from threading import Lock
from time import monotonic


def numeric(value, low=0, high=1000000, integer=True):
    if isinstance(value, bool):
        return None
    try:
        n = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    if math.isfinite(n) and low <= n <= high and (not integer or n.is_integer()):
        return int(n) if integer else n


def tray(value):
    if not isinstance(value, dict):
        return None
    material = value.get("tray_type")
    color = value.get("tray_color")
    if not isinstance(material, str) or not material.strip():
        return None
    subtype=variant(material.strip(),value.get("tray_sub_brands"),value.get("tray_info_idx"))
    return dict(digest=fingerprint(value.get("tag_uid")),weight=numeric(value.get("tray_weight"),high=10000),
                variant=subtype,
                material=material.strip()[:48], remain=numeric(value.get("remain"), high=100),
                color=color[:6] if isinstance(color,str) and re.fullmatch(r"[a-fA-F0-9]{6}(?:[a-fA-F0-9]{2})?",color) else None)


def feeds(report):
    result = {}
    ams = report.get("ams")
    if isinstance(ams,dict):
        active = numeric(ams.get("tray_now"),high=255)
        if active is not None:
            result["active"] = (chr(65+active//4)+str(1+active%4) if active<16
                                else "EXT" if active==254 else "—")
        units = ams.get("ams")
        if isinstance(units,list):
            slots = {}
            units_info = {}
            ambiguous = set()
            for unit in units:
                if not isinstance(unit,dict) or not isinstance(unit.get("tray"),list):
                    continue
                bank = numeric(unit.get("id"),high=3)
                if bank is None:
                    continue
                temp=numeric(unit.get("temp"),-50,150,False)
                humidity=numeric(unit.get("humidity"),1,5)
                if temp is not None or humidity is not None:
                    units_info[chr(65+bank)]=dict(temp=temp,humidity=humidity)
                for entry in unit["tray"]:
                    info = tray(entry)
                    if info and bank is not None:
                        pos = numeric(entry.get("id"),high=3)
                        if pos is not None:
                            name=chr(65+bank)+str(pos+1)
                            if name in slots:
                                ambiguous.add(name)
                            slots[name] = info
            for name in ambiguous:
                slots.pop(name)
            result["units"]=units_info
            result["slots"] = slots
    external = tray(report.get("vt_tray"))
    if "vt_tray" in report:
        result["external"] = external
    return result


class Monitor:
    def __init__(self, clock=monotonic):
        self.clock = clock
        self.lock = Lock()
        self.status = "disabled"
        self.last = None
        self.values = {}
        self.feed_generation = 0
        self.job = None
        self.phase = None
        self.restore_epoch = secrets.token_bytes(32)
        # A manual disconnect or reconnect to a different device is not a
        # terminal print report. Never send these session identities to clients.
        self.device = None
        self.open_devices = set()

    @contextmanager
    def restore_window(self,document,expected=None,apply=False):
        """Keep the LAN state stable during the final SQLite commit."""
        digest=sha256(document.encode()).digest()
        with self.lock:
            reason=None
            if self.open_devices:
                reason="Druk w toku lub brak potwierdzenia zakończenia. Połącz drukarkę i ponów podgląd po zakończeniu."
            elif self.status!="disabled":
                state,seen=self.values.get("state",(None,0))
                if (self.status!="receiving" or self.clock()-seen>=30
                        or state not in ("IDLE","FINISH","FAILED")):
                    reason="Brak aktualnego potwierdzenia stanu drukarki. Odśwież połączenie i ponów podgląd."
            ticket=sha256(self.restore_epoch+digest).hexdigest() if not reason else None
            if apply:
                if reason:
                    raise ValueError(reason)
                if expected!=ticket:
                    raise ValueError("Zmienił się stan drukarki lub plik. Ponów podgląd kopii.")
            yield dict(blocked=reason,ticket=ticket)
            if apply:
                self.restore_epoch=secrets.token_bytes(32)

    def needs_full_report(self):
        with self.lock:
            if self.status=="waiting":
                return True
            if self.status!="receiving":
                return False
            state=self.values.get("state")
            return not state or self.clock()-state[1]>=30

    def connection(self, status, serial=None):
        with self.lock:
            if serial is not None:
                self.device=sha256(serial.encode()).digest()
            if status!=self.status or serial is not None:
                self.restore_epoch=secrets.token_bytes(32)
            self.status = status
            if status in ("waiting","disabled","connecting"):
                self.last = self.job = self.phase = None
                self.values.clear()

    def update(self, message):
        data = message.get("print") if isinstance(message,dict) else None
        if not isinstance(data,dict):
            return False
        with self.lock:
            now = self.clock()
            patch = feeds(data)
            phase = data.get("gcode_state")
            if isinstance(phase,str) and phase.strip():
                patch["state"] = phase.strip().upper()[:32]
            for key in ("nozzle_temper","bed_temper","chamber_temper"):
                value = numeric(data.get(key),-50,600,False)
                if value is not None:
                    patch[key] = value
            progress = ("mc_percent","layer_num","total_layer_num","mc_remaining_time")
            for key in progress:
                value = numeric(data.get(key),high=100 if key=="mc_percent" else 1000000)
                if value is not None:
                    patch[key] = value
            if not patch and "subtask_id" not in data:
                return False
            task = data.get("subtask_id")
            if type(task) not in (int,str) or str(task).strip() in ("","0","-1"):
                task = None
            else:
                task = str(task).strip()
            changed = "subtask_id" in data and self.job and task!=self.job
            if changed and "state" not in patch:
                self.values.pop("state",None)
                self.phase=None
            state = patch.get("state",self.phase)
            if (changed or
                (state in ("PREPARE","RUNNING") and self.phase in ("IDLE","FAILED","FINISH")) or
                (state=="PREPARE" and self.phase!="PREPARE")):
                self.values.pop("name",None)
                self.values.pop("active",None)
                for key in progress:
                    patch.setdefault(key,0)
                self.job = None
            if "state" in patch:
                if state!=self.phase or changed:
                    self.restore_epoch=secrets.token_bytes(32)
                if state in ("PREPARE","RUNNING","PAUSE"):
                    self.open_devices.add(self.device)
                elif state in ("FINISH","FAILED","IDLE"):
                    self.open_devices.discard(self.device)
            self.job = task or self.job
            self.phase = state
            if state in ("IDLE","PREPARE"):
                for key in progress:
                    if key in patch or "state" in patch:
                        patch[key] = 0
                if state=="IDLE":
                    self.values.pop("name",None)
                    self.job = None
            elif state=="FINISH" and "state" in patch:
                patch.update(mc_percent=100,mc_remaining_time=0)
            name = data.get("subtask_name")
            if state!="IDLE" and isinstance(name,str) and name.strip():
                patch["name"] = name[:160]
            if "slots" in patch:
                prior,seen=self.values.get("slots",(None,0))
                if prior!=patch["slots"] or now-seen>=30:
                    self.feed_generation+=1
            self.values.update({key:(value,now) for key,value in patch.items()})
            self.last = now
            self.status = "receiving"
            return True

    def read(self, private=False):
        with self.lock:
            now = self.clock()
            age = None if self.last is None else int(now-self.last)
            state = self.status
            if state=="receiving" and age>=30:
                state = "stale"
            values = {k:v for k,(v,t) in self.values.items() if now-t<30}
            if private:
                values["feed_generation"]=self.feed_generation
                if self.job:
                    values["task"]=self.job
            else:
                def public(info):
                    result={k:v for k,v in info.items() if k in ("material","color","remain")}
                    # Expose only recognized product lines on the shared channel.
                    line=next((line for base,line in LINES.values() if
                               base==info["material"].upper() and line.upper()==info["variant"].upper()),"")
                    label,exact=shade(info["material"],line,info["color"])
                    if line:
                        result["variant"]=line
                    if label:
                        result.update(colorName=label,exactColor=exact)
                    return result
                if "slots" in values:
                    values["slots"]={s:public(t) for s,t in values["slots"].items()}
                if values.get("external"):
                    values["external"]=public(values["external"])
            unknown = bool(self.open_devices - {self.device}) or (
                self.device in self.open_devices and (state!="receiving" or "state" not in values))
            return dict(status=state,age=age,unconfirmedPrint=unknown,
                        values=values if state=="receiving" else {})
