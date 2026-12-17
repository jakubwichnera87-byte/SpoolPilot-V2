"""One device's most recent measurements, independent of MQTT transport."""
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
    return dict(material=material.strip()[:48], remain=numeric(value.get("remain"), high=100),
                color=color[:6] if isinstance(color,str) and re.fullmatch(r"[a-fA-F0-9]{6,8}",color) else None)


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
            for unit in units:
                if not isinstance(unit,dict) or not isinstance(unit.get("tray"),list):
                    continue
                bank = numeric(unit.get("id"),high=3)
                for entry in unit["tray"]:
                    info = tray(entry)
                    if info and bank is not None:
                        pos = numeric(entry.get("id"),high=3)
                        if pos is not None:
                            slots[chr(65+bank)+str(pos+1)] = info
            if slots or not units or "active" in result:
                result["slots"] = slots
    external = tray(report.get("vt_tray"))
    if external:
        result["external"] = external
    return result


class Monitor:
    def __init__(self, clock=monotonic):
        self.clock = clock
        self.lock = Lock()
        self.status = "disabled"
        self.last = None
        self.values = {}
        self.job = None
        self.phase = None

    def connection(self, status):
        with self.lock:
            self.status = status
            if status == "waiting":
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
            if not patch:
                return False
            task = data.get("subtask_id")
            if type(task) not in (int,str) or str(task).strip() in ("","0","-1"):
                task = None
            else:
                task = str(task)
            state = patch.get("state",self.phase)
            if ((task and self.job and task!=self.job) or
                (state in ("PREPARE","RUNNING") and self.phase in ("IDLE","FAILED","FINISH")) or
                (state=="PREPARE" and self.phase!="PREPARE")):
                self.values.pop("name",None)
                for key in progress:
                    patch.setdefault(key,0)
                self.job = None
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
            self.values.update({key:(value,now) for key,value in patch.items()})
            self.last = now
            self.status = "receiving"
            return True

    def read(self):
        with self.lock:
            now = self.clock()
            age = None if self.last is None else int(now-self.last)
            state = self.status
            if state=="receiving" and age>=30:
                state = "stale"
            values = {k:v for k,(v,t) in self.values.items() if now-t<30}
            return dict(status=state,age=age,values=values if state=="receiving" else {})
