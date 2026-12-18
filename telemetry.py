"""One device's most recent measurements, independent of MQTT transport."""
from feeders import fingerprint, variant, shade, LINES
from contextlib import contextmanager
from hashlib import sha256
import secrets
import math
import re
from threading import Lock
from time import monotonic, time_ns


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
                    if not isinstance(entry,dict):
                        continue
                    pos = numeric(entry.get("id"),high=3)
                    if pos is not None:
                        name=chr(65+bank)+str(pos+1)
                        info=tray(entry)
                        if name in slots or info is None:
                            ambiguous.add(name)
                        else:
                            slots[name] = info
            for name in ambiguous:
                # Empty AMS Lite positions can contain only an id. Keep the
                # other trays and status fields from this same MQTT packet.
                slots.pop(name,None)
            result["units"]=units_info
            result["unverified_slots"]=sorted(ambiguous)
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
        self.source = "lan"
        self.last = None
        self.stamp = 0
        self.eta = None
        self.values = {}
        self.feed_generation = 0
        self.job = None
        self.phase = None
        self.restore_epoch = secrets.token_bytes(32)
        # A manual disconnect or reconnect to a different device is not a
        # terminal print report. Never send these session identities to clients.
        self.device = None
        self.open_devices = set()
        self.plan_busy=False
        self.cloud_busy=False
        self.archive_hint=None
        self.transfer_denial=None
        self.reset_file()

    def reset_cloud(self):
        self.cloud_alt=None
        self.cloud_epoch=object()
        self.cloud_plan=None
        self.final_cloud=None
        self.cloud_attempts=0
        self.cloud_after=0

    def track_cloud(self,fetch):
        from cloud import task_digest
        from threading import Thread
        with self.lock:
            if self.source!="cloud" or self.phase not in ("RUNNING","PAUSE"):
                return
            ids=frozenset(v for v in (self.job,self.cloud_alt) if task_digest(v))
            if (not ids or self.cloud_busy or self.clock()<self.cloud_after or self.cloud_attempts>=5
                    or self.cloud_plan and self.cloud_plan.get("grams")):
                return
            epoch=self.cloud_epoch
            self.cloud_busy=True
            self.cloud_attempts+=1
            self.cloud_plan=dict(reason="reading")

        def worker():
            result=dict(reason="unavailable")
            try:
                result=fetch(ids)
            finally:
                with self.lock:
                    self.cloud_busy=False
                    if epoch is self.cloud_epoch:
                        self.cloud_plan=result
                        self.cloud_after=self.clock()+(15,45,90,180,300)[self.cloud_attempts-1]

        Thread(target=worker,daemon=True,name="read-cloud-plan").start()

    def reset_file(self):
        self.reset_cloud()
        self.file_revision=object()
        self.file_key=()
        self.file_info=None
        self.file_next=0
        self.file_labels={}
        self.skipped=False
        self.final_plan=None

    def announce(self,command):
        from printer_files import announced_file
        archive=announced_file(command)
        if not archive:
            return False
        with self.lock:
            self.archive_hint=(*archive,self.clock()+300)
            return True

    def track_file(self,source):
        from printer_files import inspect_job,locate_job
        from threading import Thread
        with self.lock:
            if not self.job or self.phase not in ("RUNNING","PAUSE"):
                return
            layers=self.values.get("total_layer_num",(0,))[0]
            labels=self.file_labels
            paths=locate_job(labels.get("subtask_name",""),labels.get("gcode_file",""),labels.get("plate_idx"))
            digest=None
            blocked=self.transfer_denial
            if (not paths and labels.get("plate_idx") is not None
                    and locate_job("plate",labels.get("gcode_file",""),None)
                    and not locate_job("plate",labels.get("gcode_file",""),labels["plate_idx"])):
                blocked="plate"
            if self.archive_hint:
                task,path,checksum,expires=self.archive_hint
                if task==self.job:
                    # An accepted hint remains scoped to this job until its end.
                    if expires is None or self.clock()<=expires:
                        self.archive_hint=(task,path,checksum,None)
                        selected=locate_job("hint",labels.get("gcode_file",""),None)
                        if (selected and selected[0][2] and selected[0][2]!=path[2]
                                or labels.get("plate_idx") and str(labels["plate_idx"])!=str(path[2])):
                            blocked="plate"
                        else:
                            paths=(path,)
                            digest=checksum
                    else:
                        self.archive_hint=None
                elif expires is None or self.clock()>expires:
                    self.archive_hint=None
            key=(self.job,paths,digest,layers)
            if self.file_key!=key:
                self.file_key=key
                self.file_revision=object()
                self.file_info=None
                self.file_next=0
            if blocked:
                self.file_revision=object()
                self.file_info={"reason":blocked}
                return
            if (self.plan_busy or not paths or not layers or self.clock()<self.file_next
                    or (self.file_info and self.file_info.get("grams"))):
                return
            revision=self.file_revision
            self.plan_busy=True
            self.file_info={"reason":"reading"}

        def worker():
            result={"reason":"transfer"}
            try:
                result=inspect_job(source,paths,layers,digest)
            finally:
                with self.lock:
                    self.plan_busy=False
                    if revision is self.file_revision:
                        self.file_info=result
                        if result.get("reason") in ("login","certificate"):
                            self.transfer_denial=result["reason"]
                        self.file_next=self.clock()+90

        Thread(target=worker,daemon=True,name="read-plate-plan").start()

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
                self.archive_hint=None
                if status in ("disabled","connecting"):
                    self.transfer_denial=None
                self.last = self.job = self.phase = None
                self.stamp = 0
                self.eta = None
                self.values.clear()
                self.reset_file()

    def update(self, message):
        data = message.get("print") if isinstance(message,dict) else None
        if not isinstance(data,dict):
            return False
        # A reply to a print command can echo job IDs and target values.
        # Only a status report may change measurements or job ownership.
        if data.get("command") not in (None,"push_status") or (
                "result" in data and data.get("command")!="push_status"):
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
            settings = ("nozzle_target_temper","bed_target_temper")
            for key in settings:
                if key in data:
                    goal = numeric(data[key],high=600,integer=False)
                    if goal is None:
                        self.values.pop(key,None)
                    else:
                        patch[key] = goal
            progress = ("mc_percent","layer_num","total_layer_num")
            for key in (*progress,"mc_remaining_time"):
                value = numeric(data.get(key),high=100 if key=="mc_percent" else 1000000)
                if value is not None:
                    patch[key] = value
            skip=bool(data.get("s_obj") or data.get("skipped_objects"))
            if (not patch and skip and self.job and self.phase in ("RUNNING","PAUSE")
                    and str(data.get("subtask_id",self.job)).strip()==self.job):
                # A skip delta can be the last packet before a disconnect.
                # Persist it without extending the lifetime of any sensor.
                self.skipped=True
                return True
            # A second ID is only a hint for reading a plan. Never start a second
            # inventory event when an older printer sends both IDs for one job.
            if not patch and "subtask_id" not in data:
                return False
            task = data.get("subtask_id")
            if type(task) not in (int,str) or str(task).strip() in ("","0","-1"):
                task = None
            else:
                task = str(task).strip()
            changed = "subtask_id" in data and self.job and task!=self.job
            if changed or (task and not self.job) or patch.get("state") in ("PREPARE","IDLE","FINISH","FAILED"):
                for key in settings:
                    self.values.pop(key,None)
            if changed or (task and not self.job):
                self.reset_file()
            if not patch:
                # Identity changes invalidate the old job even before the
                # first reading arrives. Never synthesize a fresh measurement.
                if changed:
                    for key in (*progress,"state","name","active","mc_remaining_time"):
                        self.values.pop(key,None)
                    self.phase=self.eta=None
                    self.restore_epoch=secrets.token_bytes(32)
                self.job=task
                return False
            if changed and "state" not in patch:
                self.values.pop("state",None)
                self.phase=None
            state = patch.get("state",self.phase)
            if (changed or
                (state in ("PREPARE","RUNNING") and self.phase in ("IDLE","FAILED","FINISH")) or
                (state=="PREPARE" and self.phase!="PREPARE")):
                self.reset_file()
                for key in settings:
                    self.values.pop(key,None)
                self.values.pop("name",None)
                self.values.pop("active",None)
                self.values.pop("mc_remaining_time",None)
                self.eta=None
                for key in progress:
                    if "state" in patch:
                        patch.setdefault(key,0)
                    else:
                        self.values.pop(key,None)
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
                patch["mc_percent"]=100
            self.stamp=time_ns()//1000000
            if state!="RUNNING":
                self.eta=None
                self.values.pop("mc_remaining_time",None)
                patch.pop("mc_remaining_time",None)
            elif "mc_remaining_time" in patch:
                self.eta=self.stamp+patch["mc_remaining_time"]*60000
            if state not in ("RUNNING","PAUSE","PREPARE"):
                if self.archive_hint and self.archive_hint[-1] is None:
                    self.archive_hint=None
                # FINISH may arrive immediately after a background FTPS read.
                last=None
                cloud=None
                omitted=False
                if state in ("FINISH","FAILED") and self.job and not changed:
                    omitted=self.skipped or skip
                    cloud=self.cloud_plan if self.source=="cloud" else None
                    if self.file_info and self.file_info.get("reason") in ("identity","plate","layers","ambiguous"):
                        last={"reason":self.file_info["reason"]}
                    if self.file_info and self.file_info.get("grams"):
                        last={k:v for k,v in self.file_info.items() if k in ("plate","grams","layers","single","material")}
                self.reset_file()
                self.final_plan=last
                self.final_cloud=cloud
                self.skipped=omitted
            elif self.job:
                for field in ("subtask_name","gcode_file","plate_idx"):
                    if field in data and self.file_labels.get(field)!=data[field]:
                        self.file_labels[field]=data[field]
                        self.file_revision=object()
                        self.file_info=None
                        self.file_next=0
            if state in ("RUNNING","PAUSE") and "task_id" in data and task==self.job:
                other=data["task_id"]
                alternate=str(other) if type(other) in (str,int) and str(other) not in ("0","-1","",task) else None
                if alternate!=self.cloud_alt:
                    self.reset_cloud()
                    self.cloud_alt=alternate
            if self.job and skip:
                self.skipped=True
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

    def matching_job(self,serial,task):
        """Compare within one locked sample, without returning printer or job IDs."""
        with self.lock:
            if (not isinstance(serial,str) or not serial or self.device!=sha256(serial.encode()).digest()
                    or self.status!="receiving" or not self.job or str(task)!=self.job):
                return {}
            now=self.clock()
            return {k:v for k,(v,t) in self.values.items()
                    if k in ("state","mc_percent","active") and now-t<30}

    def read(self, private=False, *, projection=None,capture=False):
        with self.lock:
            now = self.clock()
            age = None if self.last is None else int(now-self.last)
            state = self.status
            if state=="receiving" and age>=30:
                state = "stale"
            values = {k:v for k,(v,t) in self.values.items() if now-t<30}
            # Interpret only current sensor samples. Keep the raw state for the ledger,
            # restore interlock and notifications until a terminal report arrives.
            targets = [values.pop(k,None) for k in ("bed_target_temper","nozzle_target_temper")]
            if (values.get("state")=="RUNNING" and targets==[0,0]
                    and values.get("layer_num",0)>0 and values["layer_num"]==values.get("total_layer_num")
                    and 0<values.get("nozzle_temper",0)<160 and values.get("bed_temper",0)>0):
                values["cooling"]=True
            if values.get("state")!="RUNNING" or values.get("cooling"):
                values.pop("mc_remaining_time",None)
            if (self.file_info and values.get("state") in ("RUNNING","PAUSE")
                    and self.file_key and values.get("total_layer_num")==self.file_key[-1]):
                plan={k:v for k,v in self.file_info.items() if k in ("plate","grams","layers","reason")}
                curve=self.file_info.get("curve")
                layer=values.get("layer_num")
                if self.skipped:
                    plan["skipped"]=True
                elif curve and layer and 0<layer<len(curve):
                    plan["startGrams"]=curve[layer-1]/100
                    plan["endGrams"]=curve[layer]/100
                values["platePlan"]=plan
            if self.source=="cloud" and self.cloud_plan and values.get("state") in ("RUNNING","PAUSE"):
                values["cloudPlan"]=dict(self.cloud_plan)
                if self.skipped:
                    values["cloudPlan"]["skipped"]=True
            if projection is not None and state=="receiving" and self.job and values.get("state") in ("RUNNING","PAUSE"):
                proposal=values.get("cloudPlan")
                if not proposal and "platePlan" in values and self.file_info and self.file_info.get("single"):
                    proposal=dict(values["platePlan"],slot=values.get("active"),material=self.file_info.get("material"))
                if proposal and proposal.get("grams") and not self.skipped:
                    projection.update(task=self.job,device=self.device,plan=proposal,readings=dict(values))
                elif (not self.skipped and values.get("active") and values.get("total_layer_num")
                      and not (proposal or {}).get("grams")):
                    existing=values.get("cloudPlan") or values.get("platePlan") or {}
                    if not existing.get("grams") and existing.get("reason") in (
                            None,"login","access","missing","transfer","unavailable","weight"):
                        from printer_files import locate_job
                        labels=self.file_labels
                        paths=locate_job("plate",labels.get("gcode_file",""),labels.get("plate_idx"))
                        if paths:
                            fallback=dict(studio=True,slot=values["active"],plate=paths[0][2])
                            projection.update(task=self.job,device=self.device,plan=fallback,readings=dict(values))
            if private:
                if self.skipped:
                    values["omitted"]=True
                if self.final_cloud and values.get("state") in ("FINISH","FAILED"):
                    values["cloudPlan"]=dict(self.final_cloud)
                if self.final_plan and values.get("state") in ("FINISH","FAILED"):
                    values["platePlan"]=dict(self.final_plan)
                elif "platePlan" in values and self.file_info:
                    values["platePlan"]["single"]=self.file_info.get("single",False)
                    if self.file_info.get("material"):
                        values["platePlan"]["material"]=self.file_info["material"]
                values["feed_generation"]=self.feed_generation
                if self.job:
                    values["task"]=self.job
            else:
                values.pop("unverified_slots",None)
                if "cloudPlan" in values:
                    values["cloudPlan"]={k:v for k,v in values["cloudPlan"].items() if k!="material"}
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
            eta=self.eta if state=="receiving" and "mc_remaining_time" in values else None
            if state!="receiving":
                values={}
            if (private and capture and self.job and self.skipped and self.phase in ("RUNNING","PAUSE")
                    and "state" not in values):
                values=dict(task=self.job,omitted=True)
            return dict(status=state,source=self.source,age=age,time=self.stamp,etaMs=eta,unconfirmedPrint=unknown,
                        values=values)
