"""Reconcile local reel assignments with a fresh, read-only printer report."""
from collections import Counter
from colorsys import rgb_to_hls
import hashlib
import hmac
import json
import re
import secrets
import stations

_KEY=secrets.token_bytes(32)
SCHEMA="""
CREATE TABLE IF NOT EXISTS variants(
  reel_id INTEGER PRIMARY KEY REFERENCES reels(id) ON DELETE CASCADE,
  subtype TEXT NOT NULL CHECK(length(subtype)<=64));
CREATE TABLE IF NOT EXISTS feed_locks(
  reel_id INTEGER PRIMARY KEY REFERENCES reels(id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS reel_tags(
  reel_id INTEGER PRIMARY KEY REFERENCES reels(id) ON DELETE CASCADE,
  digest TEXT NOT NULL UNIQUE CHECK(length(digest)=64));
"""
TABLES=("feed_locks","reel_tags")


# Product identifiers and colour names checked against public compatibility examples.
LINES={"GFA00":("PLA","Basic"),"GFA01":("PLA","Matte"),
       "GFG00":("PETG","Basic"),"GFG02":("PETG","HF")}
COLORS={
    ("PLA","BASIC"):{"00AE42":"Bambu Green","161616":"Black","C12E1F":"Red","FEC600":"Sunflower Yellow"},
    ("PLA","MATTE"):{"9B9EA0":"Ash Gray","E8DBB7":"Desert Tan","F7D959":"Lemon Yellow"},
    ("PETG","HF"):{"000000":"Black"}
}


def variant(material,description,code):
    name=description.strip() if isinstance(description,str) else ""
    if name.upper().startswith(material.upper()+" "):
        name=name[len(material):].strip()
    if name and name.upper()!=material.upper():
        return name[:64]
    base,line=LINES.get(str(code).strip().upper(),("",""))
    return line if base==material.upper() else ""


def palette():
    return [dict(material=material,subtype=line,color="#"+rgb,label=label,
                 name=product_name(material,line,rgb))
            for material,line in LINES.values()
            for rgb,label in COLORS.get((material,line.upper()),{}).items()]


def shade(material,subtype,rgb):
    """Exact product label or a descriptive approximation, never an identity."""
    if not isinstance(rgb,str) or not re.fullmatch(r"[a-fA-F0-9]{6}",rgb):
        return None,False
    exact=COLORS.get((material.upper(),subtype.upper()),{}).get(rgb.upper())
    if exact:
        return exact,True
    hue,light,saturation=rgb_to_hls(*(channel/255 for channel in bytes.fromhex(rgb)))
    if light<.035:
        return "Black",False
    if light>.965:
        return "White",False
    depth="Dark " if light<.32 else "Light " if light>.7 else ""
    if saturation<.12:
        return depth+"Gray",False
    if 15<=hue*360<45 and light<.38:
        return "Brown",False
    for limit,name in ((15,"Red"),(45,"Orange"),(70,"Yellow"),(155,"Green"),(195,"Cyan"),
                       (255,"Blue"),(290,"Purple"),(335,"Pink"),(360,"Red")):
        if hue*360<limit:
            return depth+name,False


COLOR_FAMILIES = {
    "Black":"czarny", "White":"biały", "Gray":"szary", "Brown":"brązowy",
    "Red":"czerwony", "Orange":"pomarańczowy", "Yellow":"żółty", "Green":"zielony",
    "Cyan":"turkusowy", "Blue":"niebieski", "Purple":"fioletowy", "Pink":"różowy"
}


def color_terms(material,subtype,color):
    """Search hints only. Never use approximate color for reel identity."""
    rgb=color.lstrip("#")
    label,exact=shade(material,subtype,rgb)
    if not label:
        return ""
    family=shade("","",rgb)[0] if exact else label
    words=family.split()
    depth={"Light":"jasny","Dark":"ciemny"}.get(words[0],"")
    return " ".join(x for x in (label if exact else "",family,depth,COLOR_FAMILIES[words[-1]]) if x)


def product_name(material,subtype,rgb):
    label,exact=shade(material,subtype,rgb)
    color=("≈ "+label if label and not exact else label)
    return " · ".join(part for part in ("Bambu Lab",subtype,color) if part)[:80]


def fingerprint(value):
    if not isinstance(value,str):
        return None
    uid=value.strip().upper()
    if not re.fullmatch(r"[A-Z0-9]{6,64}",uid) or not uid.strip("0") or not uid.strip("F"):
        return None
    return hashlib.sha256(("SpoolPilot-V2/RFID/"+uid).encode()).hexdigest()


def estimate(remain,weight):
    capacity=weight if type(weight) is int and 1<=weight<=10000 else 1000
    return capacity,round(capacity*remain/100,2) if type(remain) is int and 0<remain<=100 else capacity


def describe(db,values):
    machine=stations.current(db)
    trays=values.get("slots",{})
    counts=Counter(t.get("digest") for t in trays.values())
    reels=[dict(r) for r in db.execute("""SELECT r.id,r.slot,r.material,r.color,r.name,r.version,
               v.subtype,t.digest,l.reel_id IS NOT NULL locked,a.reel_id IS NOT NULL archived,
               EXISTS(SELECT 1 FROM parked_feeds WHERE reel_id=r.id) parked,
               EXISTS(SELECT 1 FROM drying WHERE reel_id=r.id AND status='running') drying
               FROM reels r LEFT JOIN variants v ON v.reel_id=r.id LEFT JOIN reel_tags t ON r.id=t.reel_id
               LEFT JOIN feed_locks l ON r.id=l.reel_id LEFT JOIN archive a ON r.id=a.reel_id
               ORDER BY r.id""")]
    tags={r["digest"]:r for r in reels if r["digest"]}
    slots={r["slot"]:r for r in reels if r["slot"]}
    revision=hashlib.sha256(json.dumps([values.get("feed_generation"),trays,reels],sort_keys=True).encode()).hexdigest()
    result=[]
    for slot,tray in sorted(trays.items()):
        uid=tray.get("digest")
        current=slots.get(slot)
        known=tags.get(uid)
        row=dict(slot=slot,material=tray["material"],color=tray.get("color"),
                 current=current["id"] if current else None,action=None)
        row["colorName"],row["exactColor"]=shade(tray["material"],tray.get("variant",""),row["color"])
        result.append(row)
        if not stations.allowed(machine,slot):
            row["reason"]="Podajnik poza zakresem aktywnej drukarki"
        elif known and known["parked"]:
            row["reason"]="Szpula przypisana do innej drukarki"
        elif current and current["material"].casefold()!=tray["material"].casefold():
            row["reason"]="Niezgodny materiał w magazynie · "+current["material"]
        elif current and current["locked"]:
            row["reason"]="Przypisanie zablokowane"
        elif not uid:
            row["reason"]="Brak czytelnego RFID"
        elif counts[uid]!=1:
            row["reason"]="Ten sam RFID w kilku podajnikach"
        elif known and known["archived"]:
            row["reason"]="Szpula jest w archiwum"
        elif known and known["material"].casefold()!=tray["material"].casefold():
            row["reason"]="RFID wskazuje inny materiał. Sprawdź szpulę."
        elif known and known["subtype"] and tray.get("variant") and known["subtype"].casefold()!=tray["variant"].casefold():
            row["reason"]="Inny wariant materiału w magazynie"
        elif known and known["slot"]==slot:
            row["reason"]="Przypisanie zgodne z RFID"
        elif known and (known["locked"] or known["drying"]):
            row["reason"]="Szpula zablokowana lub w suszeniu"
        elif known and current:
            row["reason"]="Zwolnij zajęty podajnik w magazynie"
        elif known:
            row.update(action="match",id=known["id"],previous=known["slot"],name=known["name"])
        elif not tray.get("color"):
            row["reason"]="Brak prawidłowego koloru"
        elif current:
            if current["digest"] or current["drying"] or not compatible(current,tray):
                row["reason"]="Sprawdź przypisaną szpulę i jej kolor"
            else:
                row.update(action="bind",id=current["id"],name=current["name"])
        elif any(not r["archived"] and not r["digest"] and compatible(r,tray) for r in reels):
            row["reason"]="Możliwy duplikat. Przypisz pasującą szpulę ręcznie."
        else:
            capacity,grams=estimate(tray.get("remain"),tray.get("weight"))
            subtype=tray.get("variant") or ""
            row.update(action="create",name=product_name(tray["material"],subtype,tray["color"]),
                       subtype=subtype,grams=grams,capacity=capacity)
        if row["action"]:
            state=json.dumps([row,revision],sort_keys=True).encode()
            row["token"]=hmac.new(_KEY,state,"sha256").hexdigest()
    return result


def polymer(name):
    """Match common catalogue aliases. Keep reinforced and blended grades separate."""
    text=" ".join(name.upper().split())
    if text in ("PET-G","PETG HF","PETG BASIC","PET-G HF","PETG-HF","PET-G-HF"):
        return "PETG"
    if text in ("PLA+","PLA BASIC","PLA MATTE","PLA SILK"):
        return "PLA"
    return text


def compatible(reel,tray):
    return (polymer(reel["material"])==polymer(tray["material"])
            and (not reel["subtype"] or not tray.get("variant")
                 or reel["subtype"].casefold()==tray["variant"].casefold())
            and reel["color"].upper()=="#"+tray["color"].upper())


def sync(db,monitor,request=None):
    with db:
        db.execute("BEGIN" if request is None else "BEGIN IMMEDIATE")
        values=monitor.read(private=True)["values"]
        if not values.get("slots"):
            raise ValueError("Brak aktualnego odczytu AMS. Odśwież po połączeniu.")
        changes=describe(db,values)
        if request is None:
            return dict(changes=changes)
        row=next((x for x in changes if x["action"] and x["token"]==request.get("token")),None)
        if row is None:
            raise ValueError("Odczyt lub magazyn uległ zmianie. Odśwież propozycje.")
        slot=row["slot"]
        uid=values["slots"][slot]["digest"]
        if row["action"]=="create":
            from inventory import mass, number
            grams=mass(request)
            price=number(request,"price",100)
            tare=mass(request,"tare")
            rid=db.execute("""INSERT INTO reels(name,material,color,shelf,slot,grams,price,tare)
                           VALUES(?,?,?,'',?,?,?,?)""",
                           (row["name"],row["material"],"#"+row["color"],slot,grams,price,tare)).lastrowid
            db.execute("INSERT INTO material_details VALUES(?,?,NULL,NULL,'','')",(rid,row["capacity"]*100))
        else:
            rid=row["id"]
            db.execute("UPDATE reels SET slot=?,version=version+1 WHERE id=?",(slot,rid))
            if row["action"]=="bind":
                row["subtype"]=values["slots"][slot].get("variant")
        if row.get("subtype"):
            db.execute("INSERT OR IGNORE INTO variants VALUES(?,?)",(rid,row["subtype"]))
        if row["action"]!="match":
            db.execute("INSERT INTO reel_tags VALUES(?,?)",(rid,uid))
        return dict(id=rid,slot=slot)
