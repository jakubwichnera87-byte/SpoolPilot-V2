"""Read-only slicer metadata from one toolpath. Never execute machine commands."""
from decimal import Decimal
from io import BytesIO
import re
from zipfile import ZipFile, BadZipFile, ZIP_STORED, ZIP_DEFLATED
import zlib

LIMIT = 64 * 1024 * 1024
PLATE = re.compile(r"(?:Metadata/)?plate_([0-9]{1,6})\.gcode", re.I)
MASS = re.compile(r";\s*(total )?filament used \[g\]\s*[:=]\s*(.*)", re.I)
LAYER = re.compile(r";\s*(?:layer num/total_layer_count|layer)\s*[:=]\s*(\d{1,7})(?:/(\d{1,7}))?",re.I)
LAYER_COUNT = re.compile(r";\s*(?:total layer number|total layer count|layer_count)\s*[:=]\s*(\d{1,7})",re.I)
TOOL = re.compile(r"T(\d{1,5})(?:\s|;|$)",re.I)


def analyze(stream):
    per_tool = total = None
    layer = layers = previous = None
    changes = []
    count = size = 0
    while raw := stream.readline(65537):
        size += len(raw)
        if len(raw)>65536 or size>LIMIT or b"\0" in raw:
            raise ValueError("Przekroczony limit lub binarny G-code")
        line = raw.decode("utf-8","replace").strip()
        if not line.startswith((";","T","t")):
            continue
        if match := MASS.fullmatch(line):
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
            layer = int(match[1]) + (1 if "/" not in line else 0)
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
    return dict(grams=float(mass) if mass is not None else None,
                tools=[float(g) for g in per_tool or []],layers=layers,
                changes=changes,count=count)


def inspect_file(payload, selected=None):
    if not payload or len(payload)>LIMIT:
        raise ValueError("Pusty lub zbyt duży plik")
    if not payload.startswith(b"PK"):
        if selected is not None:
            raise ValueError("Plik nie zawiera płyt")
        return analyze(BytesIO(payload))
    try:
        with ZipFile(BytesIO(payload)) as archive:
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
                return dict(plate=selected,**analyze(stream))
    except (BadZipFile,EOFError,RuntimeError,zlib.error,NotImplementedError) as exc:
        raise ValueError("Uszkodzony lub nieobsługiwany plik 3MF") from exc
