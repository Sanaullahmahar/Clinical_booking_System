# Clinic Booking System with AI Receptionist

A clinic website, an AI chat receptionist and a staff dashboard in one Python app. The clinic shown is fictional.

**Live demo:** ADD-YOUR-LINK-HERE (free hosting: the first load can take about a minute)

![Clinic website](docs/website.png)
<img width="1280" height="530" alt="image" src="https://github.com/user-attachments/assets/75d10961-3f0a-42c1-8ab1-6765eab19314" />


**Problem:** clinics lose patients when nobody answers the phone.
**Solution:** patients ask questions, book, move or cancel at any hour, in English or Roman Urdu.

## Features

- AI receptionist that uses tool calling to check times, book, move and cancel
- Several doctors, each with their own hours and services
- Visits of different lengths, with no overlapping bookings
- Booking code plus phone number needed to change a booking
- Website form that keeps working when the AI is unavailable or out of quota
- Staff dashboard: day view, search, completed / no-show / cancel, doctors' days off
- Chat widget that can be added to another website with one script tag
- Optional Telegram alerts and Google Sheets copy

## Run it

You need Python 3.9 or newer.

```bash
python -m venv venv
venv\Scripts\activate          # Windows
source venv/bin/activate       # Mac / Linux
pip install -r requirements.txt
```

Copy `.env.example` to `.env`. Set `LLM_API_KEY` (from https://console.groq.com/keys) and `ADMIN_PASSWORD`.

```bash
python demo_data.py            # optional: made-up patients for a demo
uvicorn app:app --reload
```

- Website: http://127.0.0.1:8000
- Staff dashboard: http://127.0.0.1:8000/admin (any username, your password)

Any OpenAI-compatible API with tool calling works: change `LLM_BASE_URL` and `LLM_MODELS`.

## Deploy the demo on Render

- Build command: `pip install -r requirements.txt`
- Start command: `python demo_data.py; uvicorn app:app --host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips="*"`
- Environment variables: `LLM_API_KEY`, `ADMIN_PASSWORD`

On the free plan bookings are erased whenever the service restarts, so use it for demos only.

## Use it for another business

Edit `business.json`: name, text, doctors, hours, services and FAQs. For a real client, use their real details and empty `footer_note`.

## Put the widget on another website

1. Add the site to `ALLOWED_ORIGINS` in `.env`, e.g. `https://client-site.com`
2. Add this line to the site: `<script src="https://YOUR-SERVER/widget.js" defer></script>`

## Telegram alerts (optional)

1. In Telegram, message `@BotFather`, send `/newbot`, and put the token in `TELEGRAM_BOT_TOKEN`.
2. Send your new bot any message. Open `https://api.telegram.org/bot<TOKEN>/getUpdates` and put the `chat` `id` in `TELEGRAM_CHAT_ID`.

## Google Sheets (optional)

1. In a Google Sheet, open Extensions > Apps Script and paste:

```js
function doPost(e) {
  const b = JSON.parse(e.postData.contents);
  // The leading ' keeps values as text, so they can't run as formulas.
  const row = [b.event, b.code, b.date, b.time, b.name, b.phone, b.service, b.doctor].map(v => "'" + v);
  SpreadsheetApp.getActiveSpreadsheet().getSheets()[0].appendRow(row);
  return ContentService.createTextOutput("ok");
}
```

2. Deploy > New deployment > Web app. Execute as: Me. Access: Anyone.
3. Put the URL in `SHEET_WEBHOOK_URL`. Keep it private: anyone with it can add rows.

## Tests

```bash
python -m unittest -v
```

## Files

| File | Job |
|---|---|
| `app.py` | Web server, AI chat, staff API |
| `booking.py` | Booking rules and SQLite storage |
| `business.json` | Everything about the clinic |
| `static/index.html` | Website |
| `static/widget.js` | Chat and booking widget |
| `static/admin.html` | Staff dashboard |

## Before real patients use it

- Host it with HTTPS and a persistent disk, and back up `clinic.db`. Some free hosts erase files on restart.
- Run one server process: chats and rate limits are kept in memory. Behind a proxy, set uvicorn's `--forwarded-allow-ips` to the proxy so limits apply per visitor.
- Patients are not sent an SMS or email. They see their booking code on screen.
- Chat messages go to the AI provider. Tell patients in a privacy notice and check the local rules for health data.
- One shared staff password. Add separate logins for a larger team.
