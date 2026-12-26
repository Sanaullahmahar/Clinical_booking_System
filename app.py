"""Clinic website, AI receptionist and staff dashboard.
Run with: uvicorn app:app --reload"""

import json
import logging
import os
import secrets
import time
from collections import OrderedDict, defaultdict, deque
from typing import Literal, Optional

import httpx
from dotenv import load_dotenv
from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from openai import OpenAI, OpenAIError
from pydantic import BaseModel, Field

import booking as bk

load_dotenv(bk.ROOT / ".env")
log = logging.getLogger("uvicorn.error")

API_KEY = os.getenv("LLM_API_KEY", "")
BASE_URL = os.getenv("LLM_BASE_URL", "https://api.groq.com/openai/v1")
# Tried in order. If the first model hits its rate limit, the next one is used.
MODELS = [m.strip() for m in os.getenv("LLM_MODELS", "openai/gpt-oss-120b,openai/gpt-oss-20b").split(",") if m.strip()]
MAX_MESSAGES = 30  # per chat, protects your quota
STATIC = bk.ROOT / "static"

client = OpenAI(api_key=API_KEY, base_url=BASE_URL, timeout=20, max_retries=0) if API_KEY else None
app = FastAPI(title=bk.BUSINESS["name"], docs_url=None, redoc_url=None, openapi_url=None)
# Other websites that may show the chat widget, e.g. https://client-site.com
app.add_middleware(CORSMiddleware, allow_methods=["GET", "POST"], allow_headers=["Content-Type"],
                   allow_origins=[o.strip() for o in os.getenv("ALLOWED_ORIGINS", "").split(",") if o.strip()])
sessions = OrderedDict()


@app.exception_handler(bk.BookingError)
def booking_error(_, error):
    return JSONResponse({"detail": str(error)}, 400)


# ---------- abuse protection ----------

hits = defaultdict(deque)


def limit(bucket, ip, count, seconds):
    if len(hits) > 5000:
        hits.clear()
    seen, current = hits[(bucket, ip)], time.monotonic()
    while seen and seen[0] < current - seconds:
        seen.popleft()
    if len(seen) >= count:
        raise HTTPException(429, "Too many tries. Please wait a few minutes or call the clinic.")
    seen.append(current)


def limit_chat(request: Request):
    limit("chat", request.client.host, 15, 60)


def limit_booking(request: Request):
    limit("booking", request.client.host, 20, 600)


# ---------- alerts to the clinic ----------

def notify(event, b):
    """Optional Telegram message and Google Sheets row (see README)."""
    jobs = []
    if os.getenv("TELEGRAM_BOT_TOKEN") and os.getenv("TELEGRAM_CHAT_ID"):
        jobs.append(("Telegram", f"https://api.telegram.org/bot{os.environ['TELEGRAM_BOT_TOKEN']}/sendMessage",
                     {"chat_id": os.environ["TELEGRAM_CHAT_ID"],
                      "text": f"{event}: {b['name']}, {b['phone']}\n{b['service']} with {b['doctor']}\n"
                              f"{b['date']} at {b['time']} ({b['code']})"}))
    if os.getenv("SHEET_WEBHOOK_URL"):
        jobs.append(("Google Sheets", os.environ["SHEET_WEBHOOK_URL"], {"event": event, **b}))
    for label, url, data in jobs:
        try:
            httpx.post(url, json=data, timeout=15, follow_redirects=True).raise_for_status()
        except httpx.HTTPError as e:
            log.warning("%s alert failed for booking %s: %s", label, b["code"], type(e).__name__)


# ---------- AI receptionist ----------

def tool(name, description, required, /, **props):
    return {"type": "function", "function": {"name": name, "description": description, "parameters": {
        "type": "object", "properties": props, "required": required}}}


TEXT = {"type": "string"}
SERVICE = {"type": "string", "enum": list(bk.SERVICES)}
DOCTOR = {"type": "string", "enum": list(bk.DOCTORS), "description": "Leave out if the patient has no preference"}
DATE = {"type": "string", "description": "YYYY-MM-DD"}
CLOCK = {"type": "string", "description": "24-hour HH:MM"}
TOOLS = [
    tool("get_free_times", "Free appointment times on a date.", ["service", "date"],
         service=SERVICE, date=DATE, doctor=DOCTOR),
    tool("book_appointment", "Save a new appointment, after the patient confirmed every detail.",
         ["name", "phone", "service", "date", "time"],
         name=TEXT, phone=TEXT, service=SERVICE, date=DATE, time=CLOCK, doctor=DOCTOR),
    tool("find_booking", "Look up an existing booking.", ["code", "phone"], code=TEXT, phone=TEXT),
    tool("cancel_booking", "Cancel a booking, after the patient confirmed.", ["code", "phone"], code=TEXT, phone=TEXT),
    tool("reschedule_booking", "Move a booking, after the patient confirmed the new time.",
         ["code", "phone", "date", "time"], code=TEXT, phone=TEXT, date=DATE, time=CLOCK),
]
# tool name -> (function, event for the clinic, or None when nothing changes)
ACTIONS = {
    "get_free_times": (bk.free_times, None),
    "find_booking": (bk.find, None),
    "book_appointment": (bk.book, "New booking"),
    "cancel_booking": (bk.cancel, "Cancelled"),
    "reschedule_booking": (bk.reschedule, "Moved"),
}


def system_prompt(own_bookings):
    b = bk.BUSINESS
    facts = {k: b[k] for k in ("name", "address", "phone", "services", "doctors", "faqs")}
    days = "\n".join(f"{d['date']} {d['weekday']}: {', '.join(d['doctors'])}" for d in bk.open_days())
    return f"""You are the AI receptionist of {b['name']}. If asked, say you are an AI assistant.

Clinic facts:
{json.dumps(facts, ensure_ascii=False)}

It is now {bk.now():%A %Y-%m-%d %H:%M}. Days you can book, with the doctors working:
{days}

Bookings made in this chat: {json.dumps(own_bookings, ensure_ascii=False) if own_bookings else 'none'}

Rules:
- Reply in the patient's language and script. If they write Roman Urdu, reply in Roman Urdu.
- Sound warm and natural. Keep replies short, plain text, no markdown. Ask one question at a time.
- Answer only from the clinic facts. If something is not there, say so and give the clinic's phone.
- Give no diagnosis or medicine advice. For heavy bleeding, trouble breathing, or swelling that affects breathing or swallowing, tell them to go to a hospital emergency now.
- To book you need service, date, time, full name and phone. Never invent any of them.
- Call get_free_times before offering times. Offer 3 or 4 times, not the whole list.
- To find, cancel or move a booking you need its booking code and phone number.
- Before booking, cancelling or moving, repeat the details and wait for a clear yes.
- Say something is done only after the tool returns success. Then give the booking code."""


def ask_llm(messages):
    error = None
    for model in MODELS:
        try:
            reply = client.chat.completions.create(
                model=model, messages=messages, tools=TOOLS, temperature=0.3, max_tokens=1000)
            return reply.choices[0].message
        except OpenAIError as e:
            log.warning("Model %s failed: %s", model, e)
            error = e
    raise error or OpenAIError("LLM_MODELS is empty")


def run_tool(name, raw_args):
    """Returns (result for the model, event or None, booking or None)."""
    if name not in ACTIONS:
        return {"error": "Unknown tool"}, None, None
    action, event = ACTIONS[name]
    try:
        result = action(**json.loads(raw_args or "{}"))
    except bk.BookingError as e:
        return {"error": str(e)}, None, None
    except (ValueError, TypeError):
        return {"error": "Invalid or missing details."}, None, None
    return {"success": True, "result": result}, event, result if event else None


class ChatIn(BaseModel):
    session_id: str = Field(min_length=16, max_length=64)
    message: str = Field(min_length=1, max_length=500)


@app.post("/api/chat", dependencies=[Depends(limit_chat)])
def chat(body: ChatIn, tasks: BackgroundTasks):
    def offline(text):
        return {"reply": text, "event": None, "booking": None, "show_form": True}

    if not client:
        return offline("Chat is offline right now. You can book here instead.")
    session = sessions.setdefault(body.session_id, {"history": [], "count": 0, "bookings": {}})
    sessions.move_to_end(body.session_id)
    while len(sessions) > 500:
        sessions.popitem(last=False)
    if session["count"] >= MAX_MESSAGES:
        return offline("This chat is full. You can book here instead.")
    session["count"] += 1

    messages = [{"role": "system", "content": system_prompt(list(session["bookings"].values()))},
                *session["history"][-16:], {"role": "user", "content": body.message}]
    event, changed, reply = None, None, ""
    try:
        for _ in range(5):  # upper limit on tool rounds
            msg = ask_llm(messages)
            if not msg.tool_calls:
                reply = (msg.content or "").strip()
                break
            messages.append({"role": "assistant", "content": msg.content or "", "tool_calls": [
                {"id": c.id, "type": "function",
                 "function": {"name": c.function.name, "arguments": c.function.arguments}}
                for c in msg.tool_calls]})
            for call in msg.tool_calls:
                result, done, b = run_tool(call.function.name, call.function.arguments)
                if done:
                    event, changed = done, b
                    session["bookings"][b["code"]] = b
                    tasks.add_task(notify, done, b)
                messages.append({"role": "tool", "tool_call_id": call.id, "content": json.dumps(result)})
    except OpenAIError:
        pass  # already logged in ask_llm

    if not reply:
        if not event:
            return offline("I can't reply right now. You can book here instead.")
        reply = "Done. Here are the details."
    session["history"] += [{"role": "user", "content": body.message}, {"role": "assistant", "content": reply}]
    return {"reply": reply, "event": event, "booking": changed, "show_form": False}


# ---------- website ----------

class BookIn(BaseModel):
    name: str = Field(max_length=100)
    phone: str = Field(max_length=30)
    service: str = Field(max_length=100)
    doctor: Optional[str] = Field(None, max_length=100)
    date: str = Field(max_length=10)
    time: str = Field(max_length=5)


class CodeIn(BaseModel):
    code: str = Field(max_length=12)
    phone: str = Field(max_length=30)


class MoveIn(CodeIn):
    date: str = Field(max_length=10)
    time: str = Field(max_length=5)


@app.get("/api/info")
def info():
    keep = ("name", "headline", "intro", "address", "phone", "footer_note", "services", "doctors", "faqs")
    return {**{k: bk.BUSINESS[k] for k in keep}, "days": bk.open_days()}


@app.get("/api/board")
def board():
    return bk.next_free()


@app.get("/api/times")
def times(service: str, date: str, doctor: Optional[str] = None):
    return bk.free_times(service, date, doctor)


@app.post("/api/book", dependencies=[Depends(limit_booking)])
def book(body: BookIn, tasks: BackgroundTasks):
    b = bk.book(**body.model_dump())
    tasks.add_task(notify, "New booking", b)
    return b


@app.post("/api/find", dependencies=[Depends(limit_booking)])
def find(body: CodeIn):
    return bk.find(body.code, body.phone)


@app.post("/api/cancel", dependencies=[Depends(limit_booking)])
def cancel(body: CodeIn, tasks: BackgroundTasks):
    b = bk.cancel(body.code, body.phone)
    tasks.add_task(notify, "Cancelled", b)
    return b


@app.post("/api/reschedule", dependencies=[Depends(limit_booking)])
def reschedule(body: MoveIn, tasks: BackgroundTasks):
    b = bk.reschedule(**body.model_dump())
    tasks.add_task(notify, "Moved", b)
    return b


@app.get("/")
def home():
    return FileResponse(STATIC / "index.html")


@app.get("/widget.js")
def widget():
    return FileResponse(STATIC / "widget.js", media_type="text/javascript")


# ---------- staff dashboard ----------

def staff(request: Request, cred: HTTPBasicCredentials = Depends(HTTPBasic())):
    password = os.getenv("ADMIN_PASSWORD", "")
    if not password:
        raise HTTPException(503, "Set ADMIN_PASSWORD in .env first.")
    if not secrets.compare_digest(cred.password.encode(), password.encode()):
        limit("login", request.client.host, 10, 600)
        raise HTTPException(401, "Wrong password", headers={"WWW-Authenticate": "Basic"})


def from_dashboard(x_staff: str = Header()):
    """Browsers don't let other websites send this header, so they can't act as logged-in staff."""


STAFF, STAFF_WRITE = [Depends(staff)], [Depends(staff), Depends(from_dashboard)]


class StatusIn(BaseModel):
    id: int
    status: Literal["booked", "completed", "no_show", "cancelled"]


class DayOffIn(BaseModel):
    doctor: str
    date: str
    off: bool


@app.get("/admin", dependencies=STAFF)
def admin():
    return FileResponse(STATIC / "admin.html")


@app.get("/api/admin/bookings", dependencies=STAFF)
def admin_bookings(date: Optional[str] = None, search: Optional[str] = None):
    today = bk.now().date().isoformat()
    return {"clinic": bk.BUSINESS["name"], "today": today, "doctors": list(bk.DOCTORS), "days_off": bk.days_off(),
            "bookings": bk.list_bookings(date or today, search)}


@app.post("/api/admin/status", dependencies=STAFF_WRITE)
def admin_status(body: StatusIn, tasks: BackgroundTasks):
    b = bk.set_status(body.id, body.status)
    if body.status == "cancelled":
        tasks.add_task(notify, "Cancelled by staff", b)
    return b


@app.post("/api/admin/day-off", dependencies=STAFF_WRITE)
def admin_day_off(body: DayOffIn):
    return {"still_booked": bk.set_day_off(body.doctor, body.date, body.off)}
