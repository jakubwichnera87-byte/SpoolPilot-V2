"""Read-only slicer metadata from one toolpath. Never execute machine commands."""
from decimal import Decimal
from io import BytesIO
import re
from math import hypot
from hashlib import sha256
from zipfile import ZipFile, BadZipFile, ZIP_STORED, ZIP_DEFLATED
import zlib

LIMIT = 64 * 1024 * 1024
PLATE = re.compile(r"(?:Metadata/)?plate_([0-9]{1,6})\.gcode", re.I)
MASS = re.compile(r";\s*(total )?filament used \[g\]\s*[:=]\s*(.*)", re.I)
LAYER = re.compile(r";\s*(?:layer num/total_layer_(?:count|num)|layer)\s*[:=]\s*(\d{1,7})(?:/(\d{1,7}))?",re.I)
LAYER_COUNT = re.compile(r";\s*(?:total layer number|total layer count|layer_count)\s*[:=]\s*(\d{1,7})",re.I)
TOOL = re.compile(r"T(\d{1,5})(?:\s|;|$)",re.I)


MOTION = re.compile(r"([GM])0*(\d{1,4})(?=[A-Z\s]|$)",re.I)
AXIS = re.compile(r"E\s*([+-]?(?:\d{1,9}(?:\.\d{0,8})?|\.\d{1,8}))(?=[A-Z\s]|$)",re.I)
MATERIAL = re.compile(r";\s*filament_type\s*[:=]\s*(.*)",re.I)
DENSITY = re.compile(r";\s*filament_density\s*=\s*(.+)",re.I)


COORD=re.compile(r"([XYIJ])\s*([+-]?(?:\d{1,6}(?:\.\d{0,8})?|\.\d{1,8}))(?=[A-Z\s]|$)",re.I)


class Toolpath:
    """Bound the drawing independently of material totals for the whole plate."""
    LIMIT=12000

    def __init__(self,target):
        self.target=target
        self.xy=[None,None]
        self.relative=False
        self.enabled=True
        self.segments=[]
        self.omitted=0

    def move(self,command,op,layer,tool,extruding):
        if op in ("G90","G91"):
            self.relative=op=="G91"
            return
        if op in ("G20","G18","G19","G90.1","G91.1"):
            self.enabled=False
            return
        if op=="G28":
            self.xy=[None,None]
            return
        if op not in ("G0","G1","G2","G3","G92"):
            return
        arc=op in ("G2","G3")
        if not arc and "X" not in command and "Y" not in command:
            return
        if not self.enabled:
            if layer==self.target:
                self.omitted+=1
            return
        coords=dict(COORD.findall(command))
        start=self.xy.copy()
        for i,k in enumerate("XY"):
            if k not in command:
                continue
            if k not in coords:
                self.xy[i]=None
            elif self.relative and op!="G92":
                if self.xy[i] is not None:
                    self.xy[i]+=float(coords[k])
            else:
                self.xy[i]=float(coords[k])
        if op=="G92" or layer!=self.target:
            return
        if not arc and start==self.xy:
            return
        if len(self.segments)>=self.LIMIT or None in start+self.xy or any(abs(v)>10000 for v in start+self.xy):
            self.omitted+=1
            return
        segment=[tool if extruding else -1,*start,*self.xy]
        if arc:
            # Standard G17 arcs with start-relative centre offsets.
            dx,dy=(float(coords.get(k,0)) for k in "IJ")
            cx,cy=start[0]+dx,start[1]+dy
            radius=hypot(dx,dy)
            if ("R" in command or not 0<radius<=10000 or
                    abs(hypot(self.xy[0]-cx,self.xy[1]-cy)-radius)>.05):
                self.omitted+=1
                return
            segment.extend([cx,cy,op=="G2"])
        self.segments.append(segment)

    def report(self):
        return dict(layer=self.target,segments=self.segments,omitted=self.omitted)


OBJECT_COMMENT=re.compile(r";\s*(?:(start|stop)\s+)?printing object(?:,?\s*)(.{0,180})",re.I)
OBJECT_COMMAND=re.compile(r"EXCLUDE_OBJECT_(START|END)(?:\s+NAME=([^\s;]{1,180}))?",re.I)


class ObjectTracker:
    """Keep ambiguous object annotations out of the accounting model."""
    def __init__(self):
        self.open=None
        self.entries={}
        self.count=0
        self.invalid=False

    def marker(self,line):
        if self.invalid:
            return
        comment=line.startswith(";")
        match=(OBJECT_COMMENT.fullmatch(line) if comment else
               OBJECT_COMMAND.fullmatch(line.partition(";")[0].strip()))
        if not match:
            self.invalid=True
            return
        end=(match[1] or "").lower() in ("end","stop")
        name=(match[2] or "").strip()
        if end:
            if not self.open or (name and name!=self.open):
                self.invalid=True
            self.open=None
        elif not name or self.open or len(self.entries)>=128 and name not in self.entries:
            self.invalid=True
        else:
            self.open=name
            self.entries.setdefault(name,{})

    def add(self,key,amount):
        if self.invalid or not self.open:
            return
        records=self.entries[self.open]
        if key not in records:
            self.count+=1
            if self.count>100000:
                self.invalid=True
                return
        records[key]=records.get(key,0)+amount

    def report(self):
        if self.invalid or self.open:
            return []
        return [dict(name=name,moves=[[t,n,round(mm,6)] for (t,n),mm in sorted(rows.items())])
                for name,rows in self.entries.items() if rows]


class AuxiliaryMoves:
    """Divide feed into a preamble and classified on-plate motion.

    Nesting is legal. Only the innermost section owns a move. Even while
    printing an object, shared maintenance paths survive its omission.
    """
    regions={"FLUSH": "flush", "WIPE_TOWER": "tower", "FILAMENTCHANGEGCODE": "change"}

    def __init__(self):
        self.before={}
        self.sections={}
        self.stack=[]
        self.incomplete=False
        self.flow=False

    def marker(self,comment):
        marker=comment.upper()
        for key,kind in self.regions.items():
            separator="" if kind=="change" else "_"
            if marker==key+separator+"START":
                if kind in self.stack:
                    self.incomplete=True
                else:
                    self.stack.append(kind)
                return
            if marker==key+separator+"END":
                if not self.stack or self.stack[-1]!=kind:
                    self.incomplete=True
                else:
                    self.stack.pop()
                return

    def record(self,tool,layer,length):
        if layer is None:
            self.before[tool]=self.before.get(tool,0)+length
        elif self.stack and not self.incomplete:
            key=(tool,layer,self.stack[-1])
            if key not in self.sections and len(self.sections)>=100000:
                self.incomplete=True
            else:
                self.sections[key]=self.sections.get(key,0)+length

    def report(self,valid):
        complete=not self.incomplete and not self.stack and valid
        return dict(start=[[t,round(n,6)] for t,n in sorted(self.before.items())] if valid else [],
                    flowCommand=self.flow,
                    shared=[[t,l,k,round(n,6)] for (t,l,k),n in sorted(self.sections.items())] if complete else [],
                    uncertain=bool(not complete and (self.before or self.sections or self.stack or self.incomplete)))


class Extrusion:
    """Track net forward movement in mm. Never credit an unretraction twice."""
    def __init__(self):
        self.relative=None
        self.position=0.0
        self.debt={}
        self.weights={}
        self.objects=ObjectTracker()
        self.aux=AuxiliaryMoves()
        self.invalid=False
        self.last=0

    def mark(self,layer):
        if layer<self.last or layer>self.last+1 or layer>100000 or layer<1:
            self.invalid=True
        self.last=layer

    def move(self,command,op,tool,layer):
        if self.invalid:
            return
        if op in ("M82","M83","G90","G91"):
            self.relative=op in ("M83","G91")
            return
        if op in ("M200","G20","G10","G11"):
            self.invalid=True
            return
        if op not in ("G0","G1","G2","G3","G92") or "E" not in command:
            return
        axis=AXIS.search(command)
        if not axis:
            self.invalid=True
            return
        value=float(axis[1])
        if op=="G92":
            self.position=value
            return
        if self.relative is None:
            self.invalid=True
            return
        delta=value if self.relative else value-self.position
        self.position=self.position+delta if self.relative else value
        if abs(delta)>100000:
            self.invalid=True
            return
        amount=delta-self.debt.get(tool,0)
        self.debt[tool]=max(0,-amount)
        if amount<=0:
            return
        self.aux.record(tool,layer,amount)
        if layer is None:
            return
        key=(tool,layer)
        if len(self.weights)>=100000 and key not in self.weights:
            self.invalid=True
            return
        self.weights[key]=self.weights.get(key,0)+amount
        if not self.aux.stack:
            self.objects.add(key,amount)
        return True

    def report(self,layers,tools):
        if self.invalid or not self.weights or not layers or self.last!=layers:
            return []
        if any(tool>=len(tools) or not tools[tool] for tool,_ in self.weights):
            return []
        present={t for t,_ in self.weights}
        if any(g>0 and i not in present for i,g in enumerate(tools)):
            return []
        return [[tool,layer,round(mm,6)] for (tool,layer),mm in sorted(self.weights.items())]


def analyze(stream,target=1):
    if type(target) is not int or not 1<=target<=100000:
        raise ValueError("Sprawdź numer warstwy podglądu")
    drawing=Toolpath(target)
    digest=sha256()
    per_tool = total = None
    layer = layers = previous = None
    changes = []
    motion = Extrusion()
    densities = []
    materials=None
    count = size = 0
    numbered=False
    pending_boundary=False
    while raw := stream.readline(65537):
        size += len(raw)
        digest.update(raw)
        if len(raw)>65536 or size>LIMIT or b"\0" in raw:
            raise ValueError("Przekroczony limit lub binarny G-code")
        line = raw.decode("utf-8","replace").strip()
        if line.startswith(("M","m","G","g")):
            command=line.partition(";")[0].strip().upper()
            if layer is None and re.match(r"M983(?:\.\d+)?(?:\s|$)",command):
                motion.aux.flow=True
            if match:=MOTION.match(command):
                op=match[1]+str(int(match[2]))
                forward=motion.move(command,op,previous or 0,layer)
                if layer is None or layer<=target:
                    drawing.move(command,op,layer,previous or 0,forward)
            elif command.startswith(("G90.1","G91.1")):
                drawing.enabled=False
            continue
        if line.startswith((";","E","e")) and re.match(
                r"(?:;\s*(?:(?:start|stop)\s+)?printing object\b|EXCLUDE_OBJECT_(?:START|END)\b)",line,re.I):
            motion.objects.marker(line)
            continue
        if not line.startswith((";","T","t")):
            continue
        if line.startswith(";"):
            tag=line[1:].strip()
            if tag.upper() in ("CHANGE_LAYER","LAYER_CHANGE"):
                # Some slicers write both a boundary and an explicit index.
                if not numbered:
                    layer=(layer or 0)+1
                    motion.mark(layer)
                pending_boundary=True
                continue
            if len(tag)<40:
                motion.aux.marker(tag)
        if match := MATERIAL.fullmatch(line):
            names=[v.strip().strip('"') for v in re.split("[,;]",match[1])]
            if len(names)>64 or any(len(v)>64 for v in names) or materials is not None and names!=materials:
                materials=[]
            else:
                materials=names
        elif match := DENSITY.fullmatch(line):
            values=re.split("[,;]",match[1])
            if len(values)<=64 and all(re.fullmatch(r"[0-9]{1,2}(?:\.[0-9]{1,6})?",v.strip()) for v in values):
                densities=[float(v) for v in values]
        elif match := MASS.fullmatch(line):
            values = [v.strip() for v in match[2].split(",")]
            if len(values)>64 or not all(re.fullmatch(r"[0-9]{1,7}(?:\.[0-9]{1,6})?",v) for v in values):
                raise ValueError("Niepoprawna masa filamentu")
            grams = [Decimal(v) for v in values]
            if match[1]:
                if len(grams)!=1 or total not in (None,grams[0]):
                    raise ValueError("Niejednoznaczna masa całkowita")
                total = grams[0]
            elif per_tool is not None and per_tool!=grams:
                raise ValueError("Sprzeczne masy narzędzi")
            else:
                per_tool = grams
        elif match := LAYER_COUNT.fullmatch(line):
            layers = int(match[1])
        elif match := LAYER.fullmatch(line):
            index = int(match[1]) + (1 if "/" not in line else 0)
            if pending_boundary and not numbered and index!=layer:
                motion.invalid=True
            numbered=True
            pending_boundary=False
            layer=index
            motion.mark(layer)
            if match[2]:
                layers = int(match[2])
        elif match := TOOL.match(line):
            tool = int(match[1])
            if tool<64 and tool!=previous:
                if previous is not None:
                    count += 1
                    if count<=100:
                        changes.append(dict(layer=layer,tool=tool))
                previous = tool
    if not per_tool and total is None and not layers and previous is None:
        raise ValueError("Brak rozpoznanych metadanych slicera")
    if per_tool and total is not None and abs(sum(per_tool)-total)>Decimal("0.05"):
        raise ValueError("Masy narzędzi nie zgadzają się z sumą")
    mass = total if total is not None else sum(per_tool) if per_tool else None
    tools=[float(g) for g in per_tool or []]
    if not tools and mass and not count and previous in (None,0):
        tools=[float(mass)]
    extrusion=motion.report(layers,tools)
    aux=motion.aux.report(bool(extrusion))
    return dict(auxiliary=aux,objects=motion.objects.report() if extrusion and not aux["uncertain"] else [],
                objectWarning=bool(motion.objects.invalid or motion.objects.open or (aux["uncertain"] and motion.objects.entries)),
                path=dict(drawing.report(),uncertain=motion.invalid),digest=digest.hexdigest(),grams=float(mass) if mass is not None else None,
                tools=[float(g) for g in per_tool or []],layers=layers,
                changes=changes,count=count,extrusion=extrusion,densities=densities,
                **({"materials":materials} if materials is not None else {}))


def inspect_file(payload, selected=None,target=1):
    return inspect_stream(BytesIO(payload),selected,target)


def inspect_stream(stream, selected=None,target=1):
    if not 0<stream.seek(0,2)<=LIMIT:
        raise ValueError("Pusty lub zbyt duży plik")
    stream.seek(0)
    zipped=stream.read(2)==b"PK"
    stream.seek(0)
    if not zipped:
        if selected is not None:
            raise ValueError("Plik nie zawiera płyt")
        return analyze(stream,target)
    try:
        with ZipFile(stream) as archive:
            if len(archive.infolist())>4096:
                raise ValueError("Zbyt wiele wpisów w 3MF")
            plates = {}
            for entry in archive.infolist():
                match = PLATE.fullmatch(entry.filename)
                if not match:
                    continue
                number = int(match[1])
                if number in plates:
                    raise ValueError("Powtórzony numer płyty")
                plates[number] = entry
            if not plates:
                raise ValueError("Brak G-code w 3MF. Najpierw potnij model w slicerze.")
            if selected is None and len(plates)>1:
                return dict(plates=sorted(plates))
            if selected is None:
                selected = next(iter(plates))
            if selected not in plates:
                raise ValueError("Nie znaleziono płyty")
            info = plates[selected]
            if (info.file_size>LIMIT or info.compress_type not in (ZIP_DEFLATED,ZIP_STORED)
                    or info.flag_bits & 1):
                raise ValueError("Płyta za duża, zaszyfrowana lub nieobsługiwana")
            with archive.open(info) as stream:
                return dict(plate=selected,**analyze(stream,target))
    except (BadZipFile,EOFError,RuntimeError,zlib.error,NotImplementedError) as exc:
        raise ValueError("Uszkodzony lub nieobsługiwany plik 3MF") from exc


def plate_curve(summary):
    """Cumulative centigrams at each layer boundary, normalized per material."""
    from collections import defaultdict
    from math import isfinite, fsum
    points=summary.get("extrusion")
    layers=summary.get("layers")
    total=summary.get("grams")
    if not points or not layers or not total or not 1<=layers<=100000 or not 0<total<=100000:
        return ()
    supplies=summary.get("tools") or [total]
    if (any(not isfinite(g) or g<0 for g in supplies) or
            abs(fsum(supplies)-total)>.005):
        return ()
    # Filter unknown, incomplete and duplicate per-feed records. This estimate
    # cannot locate startup waste in time or account for arbitrary object skips.
    seen=set()
    lengths=defaultdict(float)
    for tool,layer,mm in points:
        if ((tool,layer) in seen or not 0<=tool<len(supplies) or not supplies[tool]
                or not 1<=layer<=layers or not isfinite(mm) or mm<=0):
            return ()
        seen.add((tool,layer))
        lengths[tool]+=mm
    if any(grams>0 and not lengths[i] for i,grams in enumerate(supplies)):
        return ()
    delta=[0.]*(layers+1)
    for tool,layer,mm in points:
        delta[layer]+=mm/lengths[tool]*supplies[tool]
    cumulative=[0]
    running=0.
    for amount in delta[1:]:
        running+=amount
        cumulative.append(round(100*running))
    return tuple(cumulative) if cumulative[-1]==round(total*100) else ()
