"""Booking rules and storage. Chat, website form and staff dashboard all go
through this file, so the AI can never break a rule or invent a booking."""

import json
import os
import re
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).parent
BUSINESS = json.loads((ROOT / "business.json").read_text(encoding="utf-8"))
TZ = ZoneInfo(BUSINESS["timezone"])
SERVICES = {s["name"]: s for s in BUSINESS["services"]}
DOCTORS = {d["name"]: d for d in BUSINESS["doctors"]}
STEP = timedelta(minutes=BUSINESS["slot_step_minutes"])
CODE_LETTERS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O or 1/I/L


class BookingError(Exception):
    """The message is safe to show to a customer."""


def now():
    return datetime.now(TZ).replace(tzinfo=None)


@contextmanager
def database(write=False):
    db = sqlite3.connect(os.getenv("DB_PATH", str(ROOT / "clinic.db")), isolation_level=None, timeout=10)
    db.row_factory = sqlite3.Row
    try:
        db.execute("""CREATE TABLE IF NOT EXISTS bookings (
            id INTEGER PRIMARY KEY, code TEXT NOT NULL UNIQUE, name TEXT NOT NULL, phone TEXT NOT NULL,
            service TEXT NOT NULL, doctor TEXT NOT NULL, date TEXT NOT NULL, time TEXT NOT NULL,
            minutes INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'booked', created_at TEXT NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS days_off (
            doctor TEXT NOT NULL, date TEXT NOT NULL, PRIMARY KEY (doctor, date))""")
        if write:
            # Locks out other writers, so two people can't take one slot at the same moment.
            db.execute("BEGIN IMMEDIATE")
        yield db
        if write:
            db.execute("COMMIT")
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise
    finally:
        db.close()


# ---------- checking input ----------

def pick(options, value, label):
    for name in options:
        if name.lower() == str(value).strip().lower():
            return name
    raise BookingError(f"Please choose a {label}: " + ", ".join(options))


def parse_day(date):
    try:
        day = datetime.strptime(str(date), "%Y-%m-%d")
    except ValueError:
        raise BookingError("Please choose a valid date.")
    today = now().date()
    if day.date() < today:
        raise BookingError("That date has already passed.")
    if day.date() > today + timedelta(days=BUSINESS["days_ahead"]):
        raise BookingError(f"You can book up to {BUSINESS['days_ahead']} days ahead.")
    return day


def clean_phone(phone):
    phone = re.sub(r"[\s\-().]", "", str(phone))
    if not re.fullmatch(r"\+?[0-9]{10,15}", phone):
        raise BookingError("Please enter a valid phone number, 10 to 15 digits.")
    # +92300..., 0092300... and 0300... are the same number
    cc = BUSINESS["country_code"]
    local = re.fullmatch(rf"(?:\+|00){cc}0?([0-9]{{9,10}})", phone)
    return "0" + local[1] if local else phone


# ---------- free times ----------

def at(day, clock):
    return datetime.combine(day, datetime.strptime(clock, "%H:%M").time())


def _free(db, service, date, doctor=None, ignore_id=0):
    day, current = parse_day(date), now()
    length = timedelta(minutes=SERVICES[service]["minutes"])
    off = {r["doctor"] for r in db.execute("SELECT doctor FROM days_off WHERE date = ?", (day.date().isoformat(),))}
    busy = db.execute("SELECT * FROM bookings WHERE date = ? AND status != 'cancelled' AND id != ?",
                      (day.date().isoformat(), ignore_id)).fetchall()
    found = []
    for name, info in DOCTORS.items():
        if (doctor and name != doctor) or service not in info["services"] or name in off:
            continue
        taken = [(at(day, b["time"]), at(day, b["time"]) + timedelta(minutes=b["minutes"]))
                 for b in busy if b["doctor"] == name]
        for start, end in info["hours"].get(day.strftime("%A"), []):
            slot, close = at(day, start), at(day, end)
            while slot + length <= close:
                if slot > current and all(slot + length <= a or slot >= b for a, b in taken):
                    found.append({"doctor": name, "time": slot.strftime("%H:%M")})
                slot += STEP
    return sorted(found, key=lambda s: s["time"])


def free_times(service, date, doctor=None):
    service = pick(SERVICES, service, "service")
    doctor = pick(DOCTORS, doctor, "doctor") if doctor else None
    if doctor and service not in DOCTORS[doctor]["services"]:
        raise BookingError(f"{doctor} does not offer {service}.")
    with database() as db:
        return _free(db, service, date, doctor)


def open_days():
    """Upcoming days with the doctors who are working."""
    today = now().date()
    with database() as db:
        off = {(r["doctor"], r["date"]) for r in db.execute("SELECT * FROM days_off")}
    days = []
    for i in range(BUSINESS["days_ahead"] + 1):
        day = today + timedelta(days=i)
        weekday = day.strftime("%A")
        working = [n for n, d in DOCTORS.items() if d["hours"].get(weekday) and (n, day.isoformat()) not in off]
        if working:
            days.append({"date": day.isoformat(), "weekday": weekday, "doctors": working})
    return days


def next_free(limit=5):
    """Each doctor's next day with free times, for the board on the home page."""
    board, days = [], open_days()
    for name, info in DOCTORS.items():
        for day in days:
            times = free_times(info["services"][0], day["date"], name) if name in day["doctors"] else []
            if times:
                board.append({"doctor": name, "role": info["role"], "service": info["services"][0],
                              "date": day["date"], "times": [t["time"] for t in times[:limit]]})
                break
    return board


# ---------- customers ----------

def book(name, phone, service, date, time, doctor=None):
    name = " ".join(str(name).split())
    if not 2 <= len(name) <= 60:
        raise BookingError("Please enter the patient's full name.")
    phone = clean_phone(phone)
    service = pick(SERVICES, service, "service")
    doctor = pick(DOCTORS, doctor, "doctor") if doctor else None
    with database(write=True) as db:
        slot = next((s for s in _free(db, service, date, doctor) if s["time"] == time), None)
        if not slot:
            raise BookingError("That time is not available. Please choose another one.")
        active = db.execute("SELECT COUNT(*) FROM bookings WHERE phone = ? AND status = 'booked' AND date >= ?",
                            (phone, now().date().isoformat())).fetchone()[0]
        if active >= BUSINESS["max_active_bookings_per_phone"]:
            raise BookingError(f"This number already has {active} upcoming bookings. Please call us to add more.")
        code = "".join(secrets.choice(CODE_LETTERS) for _ in range(6))
        db.execute("""INSERT INTO bookings (code, name, phone, service, doctor, date, time, minutes, created_at)
                      VALUES (?,?,?,?,?,?,?,?,?)""",
                   (code, name, phone, service, slot["doctor"], date, time, SERVICES[service]["minutes"],
                    now().isoformat(timespec="seconds")))
        return dict(db.execute("SELECT * FROM bookings WHERE code = ?", (code,)).fetchone())


def _find(db, code, phone):
    row = db.execute("SELECT * FROM bookings WHERE code = ? AND phone = ?",
                     (str(code).strip().upper(), clean_phone(phone))).fetchone()
    if not row:
        raise BookingError("No booking matches that code and phone number.")
    return dict(row)


def _changeable(row):
    if row["status"] != "booked":
        raise BookingError("This booking is already " + row["status"].replace("_", " ") + ".")
    if datetime.fromisoformat(f"{row['date']}T{row['time']}") <= now():
        raise BookingError("This appointment has already started. Please call the clinic.")


def find(code, phone):
    with database() as db:
        return _find(db, code, phone)


def cancel(code, phone):
    with database(write=True) as db:
        row = _find(db, code, phone)
        _changeable(row)
        db.execute("UPDATE bookings SET status = 'cancelled' WHERE id = ?", (row["id"],))
        return {**row, "status": "cancelled"}


def reschedule(code, phone, date, time):
    with database(write=True) as db:
        row = _find(db, code, phone)
        _changeable(row)
        if time not in [s["time"] for s in _free(db, row["service"], date, row["doctor"], row["id"])]:
            raise BookingError(f"{row['doctor']} is not free then. Please choose another time.")
        db.execute("UPDATE bookings SET date = ?, time = ? WHERE id = ?", (date, time, row["id"]))
        return {**row, "date": date, "time": time}


# ---------- staff ----------

def list_bookings(date=None, search=None):
    with database() as db:
        if search:
            word = "%" + re.sub(r"([\\%_])", r"\\\1", search.strip()) + "%"
            rows = db.execute(r"""SELECT * FROM bookings WHERE name LIKE ? ESCAPE '\' OR phone LIKE ? ESCAPE '\'
                OR code LIKE ? ESCAPE '\' ORDER BY date DESC, time LIMIT 100""", (word, word, word))
        else:
            rows = db.execute("SELECT * FROM bookings WHERE date = ? ORDER BY time, doctor", (date,))
        return [dict(r) for r in rows]


def set_status(booking_id, status):
    with database(write=True) as db:
        row = db.execute("SELECT * FROM bookings WHERE id = ?", (booking_id,)).fetchone()
        if not row:
            raise BookingError("Booking not found.")
        if row["status"] == "cancelled":  # its slot may already belong to someone else
            raise BookingError("A cancelled booking can't be reopened. Make a new one.")
        db.execute("UPDATE bookings SET status = ? WHERE id = ?", (status, booking_id))
        return {**dict(row), "status": status}


def days_off():
    with database() as db:
        return [dict(r) for r in db.execute("SELECT * FROM days_off WHERE date >= ? ORDER BY date",
                                            (now().date().isoformat(),))]


def set_day_off(doctor, date, off):
    """Returns how many patients are still booked that day, so staff can call them."""
    doctor, date = pick(DOCTORS, doctor, "doctor"), parse_day(date).date().isoformat()
    with database(write=True) as db:
        if off:
            db.execute("INSERT OR IGNORE INTO days_off VALUES (?, ?)", (doctor, date))
        else:
            db.execute("DELETE FROM days_off WHERE doctor = ? AND date = ?", (doctor, date))
        return db.execute("SELECT COUNT(*) FROM bookings WHERE doctor = ? AND date = ? AND status = 'booked'",
                          (doctor, date)).fetchone()[0]
