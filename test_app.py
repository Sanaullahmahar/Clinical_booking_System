"""Run with: python -m unittest -v   (needs no API key: the AI is faked)"""

import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from types import SimpleNamespace as NS
from unittest.mock import patch

os.environ.update(DB_PATH=os.path.join(tempfile.mkdtemp(), "test.db"), ADMIN_PASSWORD="test-only",
                  SHEET_WEBHOOK_URL="", TELEGRAM_BOT_TOKEN="", ALLOWED_ORIGINS="")

from fastapi.testclient import TestClient
from openai import OpenAIError

import app as web
import booking as bk

MON, HINA = "2026-01-05", "Dr. Hina Farooqi"
GOOD = dict(name="Test User", phone="0300-1234567", service="Checkup", date=MON, time="11:00")
AUTH, STAFF = ("staff", "test-only"), {"X-Staff": "1"}


def ai_text(text):
    return NS(content=text, tool_calls=None)


def ai_tool(name, /, **args):
    return NS(content=None, tool_calls=[NS(id="c1", function=NS(name=name, arguments=json.dumps(args)))])


class Tests(unittest.TestCase):
    def setUp(self):
        if os.path.exists(os.environ["DB_PATH"]):
            os.remove(os.environ["DB_PATH"])
        web.sessions.clear()
        web.hits.clear()
        p = patch.object(bk, "now", return_value=datetime(2026, 1, 5, 10, 10))
        p.start()
        self.addCleanup(p.stop)
        self.http = TestClient(web.app)

    def times(self, service="Checkup", date=MON, doctor=HINA):
        return [t["time"] for t in bk.free_times(service, date, doctor)]

    def chat(self, *replies):
        with patch.object(web, "client", object()), patch.object(web, "ask_llm", side_effect=replies):
            return self.http.post("/api/chat", json={"session_id": "s" * 16, "message": "hi"}).json()

    def test_times_respect_now_break_and_length(self):
        self.assertEqual(self.times()[0], "10:30")
        self.assertIn("13:30", self.times())
        self.assertNotIn("13:30", self.times("Teeth cleaning"))  # 45 min runs into the break
        self.assertNotIn("14:00", self.times())

    def test_long_visit_blocks_overlap(self):
        bk.book(**{**GOOD, "service": "Teeth cleaning"})  # 11:00 to 11:45
        self.assertNotIn("11:30", self.times())
        self.assertIn("12:00", self.times())
        self.assertNotIn("10:30", self.times("Filling"))  # would run to 11:15

    def test_same_moment_only_one_wins(self):
        def attempt(i):
            try:
                return bk.book(**{**GOOD, "phone": f"030000000{i:02d}"})
            except bk.BookingError:
                return None
        with ThreadPoolExecutor(8) as pool:
            self.assertEqual(len([r for r in pool.map(attempt, range(8)) if r]), 1)

    def test_bad_details_rejected(self):
        for change in ({"phone": "123"}, {"name": ""}, {"service": "Surgery"}, {"time": "03:00"},
                       {"date": "2025-01-01"}, {"doctor": "Dr. Areeba Lodhi"}):
            self.assertEqual(self.http.post("/api/book", json={**GOOD, **change}).status_code, 400, change)

    def test_move_and_cancel(self):
        b = bk.book(**GOOD)
        with self.assertRaises(bk.BookingError):
            bk.cancel(b["code"], "03009999999")  # code alone is not enough
        moved = bk.reschedule(b["code"].lower(), "+92 300 1234567", MON, "12:00")
        self.assertEqual(moved["time"], "12:00")
        self.assertIn("11:00", self.times())
        bk.cancel(b["code"], GOOD["phone"])
        self.assertIn("12:00", self.times())
        with self.assertRaises(bk.BookingError):
            bk.cancel(b["code"], GOOD["phone"])

    def test_limits(self):
        for t in ("11:00", "11:30", "12:00"):
            bk.book(**{**GOOD, "time": t})
        with self.assertRaises(bk.BookingError):
            bk.book(**{**GOOD, "time": "12:30"})
        codes = [self.http.post("/api/find", json={"code": "X", "phone": GOOD["phone"]}).status_code for _ in range(21)]
        self.assertEqual(codes[-1], 429)

    def test_day_off(self):
        bk.book(**GOOD)
        self.assertEqual(bk.set_day_off(HINA, MON, True), 1)
        self.assertEqual(self.times(), [])
        bk.set_day_off(HINA, MON, False)
        self.assertTrue(self.times())

    def test_chat_books_then_cancels(self):
        out = self.chat(ai_tool("get_free_times", service="Checkup", date=MON), ai_tool("book_appointment", **GOOD), ai_text("Ok"))
        self.assertEqual((out["event"], out["booking"]["time"]), ("New booking", "11:00"))
        self.assertIn(out["booking"]["code"], web.system_prompt(list(web.sessions["s" * 16]["bookings"].values())))
        out = self.chat(ai_tool("cancel_booking", code=out["booking"]["code"], phone=GOOD["phone"]), ai_text("Ok"))
        self.assertEqual(out["booking"]["status"], "cancelled")

    def test_chat_failures(self):
        self.assertIsNone(self.chat(ai_tool("book_appointment", name="X"), ai_text("Phone?"))["booking"])
        self.assertTrue(self.chat(OpenAIError("limit"))["show_form"])
        out = self.chat(ai_tool("book_appointment", **GOOD), OpenAIError("limit"))
        self.assertTrue(out["booking"] and out["reply"])

    def test_staff_pages(self):
        b = bk.book(**GOOD)
        for path in ("/admin", "/api/admin/bookings"):
            self.assertEqual(self.http.get(path).status_code, 401)
            self.assertEqual(self.http.get(path, auth=AUTH).status_code, 200)
        body = {"id": b["id"], "status": "completed"}
        self.assertEqual(self.http.post("/api/admin/status", json=body, headers=STAFF).status_code, 401)
        self.assertEqual(self.http.post("/api/admin/status", json=body, auth=AUTH).status_code, 422)
        self.assertEqual(self.http.post("/api/admin/status", json=body, auth=AUTH, headers=STAFF).json()["status"], "completed")
        found = self.http.get("/api/admin/bookings?search=test us", auth=AUTH).json()["bookings"]
        self.assertEqual(len(found), 1)
        self.assertEqual(self.http.get("/api/admin/bookings?search=%25", auth=AUTH).json()["bookings"], [])
        codes = [self.http.get("/admin", auth=("staff", "wrong")).status_code for _ in range(11)]
        self.assertEqual(codes[-1], 429)


if __name__ == "__main__":
    unittest.main()
