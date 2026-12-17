import sqlite3
from decimal import Decimal, DecimalException
import re


def connect(path):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    db.executescript("""
    CREATE TABLE IF NOT EXISTS reels(
      id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, material TEXT, color TEXT,
      shelf TEXT, slot TEXT UNIQUE, grams INTEGER CHECK(grams>=0), price INTEGER,
      tare INTEGER, version INTEGER DEFAULT 1);
    CREATE TABLE IF NOT EXISTS jobs(
      id INTEGER PRIMARY KEY AUTOINCREMENT, created TEXT DEFAULT CURRENT_TIMESTAMP,
      title TEXT, reel TEXT, grams INTEGER, material_cost INTEGER,
      power_cost INTEGER, failed INTEGER, request_id TEXT UNIQUE);
    """)
    return db


def field(data, key, required=True):
    value = data.get(key, "")
    if not isinstance(value, str) or len(value) > 80 or (required and not value.strip()):
        raise ValueError(f"Sprawdź pole {key}")
    return value.strip()


def number(data, key, scale=1, minimum=0):
    try:
        n = Decimal(str(data[key])) * scale
        if n.is_finite() and minimum <= n <= 10000000 and n == int(n):
            return int(n)
    except (DecimalException, KeyError, OverflowError):
        pass
    raise ValueError(f"Sprawdź wartość {key}")


def snapshot(db):
    return {table: [dict(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY id DESC")]
            for table in ("reels", "jobs")}


def change(db, action, data):
    with db:
        db.execute("BEGIN IMMEDIATE")
        if action == "job":
            token = field(data, "request_id")
            if db.execute("SELECT 1 FROM jobs WHERE request_id=?", (token,)).fetchone():
                return
        if action != "add":
            item = db.execute("SELECT * FROM reels WHERE id=? AND version=?",
                              (number(data, "id"), number(data, "version"))).fetchone()
            if not item:
                raise ValueError("Stan szpuli zmienił się. Odśwież stronę.")
        if action in ("add", "edit"):
            slot = field(data, "slot", False) or None
            color = field(data, "color")
            if slot and not re.fullmatch(r"[A-D][1-4]|EXT", slot):
                raise ValueError("Nieznany slot")
            if not re.fullmatch(r"#[a-fA-F0-9]{6}", color):
                raise ValueError("Nieprawidłowy kolor")
            fields = (field(data, "name"), field(data, "material"), color,
                      field(data, "shelf", False), slot, number(data, "grams"),
                      number(data, "price", 100), number(data, "tare"))
            try:
                if action == "add":
                    db.execute("INSERT INTO reels(name,material,color,shelf,slot,grams,price,tare) VALUES(?,?,?,?,?,?,?,?)", fields)
                else:
                    db.execute("""UPDATE reels SET name=?,material=?,color=?,shelf=?,slot=?,
                               grams=?,price=?,tare=?,version=version+1 WHERE id=?""", (*fields, item["id"]))
            except sqlite3.IntegrityError:
                raise ValueError("Slot jest zajęty. Zwolnij go na poprzedniej szpuli.")
        elif action == "delete":
            db.execute("DELETE FROM reels WHERE id=?", (item["id"],))
        elif action == "job":
            grams = number(data, "grams", minimum=1)
            if grams > item["grams"]:
                raise ValueError("Za mało filamentu")
            cost = (item["price"] * grams + 500) // 1000
            electricity = number(data, "wh") * number(data, "rate", 100)
            db.execute("""INSERT INTO jobs(title,reel,grams,material_cost,power_cost,failed,request_id)
                       VALUES(?,?,?,?,?,?,?)""",
                       (field(data, "title"), item["name"] + " · " + item["material"],
                        grams, cost, (electricity + 500)//1000, data.get("failed") == "on", token))
            db.execute("UPDATE reels SET grams=grams-?,version=version+1 WHERE id=?", (grams,item["id"]))
        else:
            raise ValueError("Nieznane działanie")
