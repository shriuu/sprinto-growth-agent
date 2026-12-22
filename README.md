# Sprinto Growth Intelligence Agent (MVP)

Websites → evidence-based research → ICP qualification → decision-maker discovery → personalized email → **human approval** → reply classification → meeting scheduling → learning from edits.

## Run
```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env        # all keys optional
.venv/bin/streamlit run app.py
.venv/bin/python -m tests.test_e2e   # offline end-to-end test (local fixture sites)
.venv/bin/python -m tests.test_ui    # every page renders
```

## Integrations: real vs simulated
| Feature | Real when | Otherwise |
|---|---|---|
| Gemini (summaries, drafting, reply classification) | `GEMINI_API_KEY` set | deterministic extraction / templates / keyword rules |
| Hunter.io contacts | `HUNTER_API_KEY` set | names from public site pages only; else `CONTACT NOT FOUND`, or a labelled **SIMULATED** contact in Demo mode |
| Google Calendar | `GOOGLE_CALENDAR_CREDENTIALS_FILE` + `GOOGLE_CALENDAR_ID` (+ `pip install google-api-python-client google-auth`) | **SIMULATED** calendar in SQLite |
| Email sending | never | The app sends nothing. After approval, the Growth Lead sends the email themself and clicks "I sent this myself". |
| Replies | never | Pasted by the user (labelled simulated) |

## Rules enforced in code
- Failed/blocked/empty/JS-only/robots-disallowed pages are stored as `FAILED` rows, never evidence; failure never causes NOT A FIT.
- Funding stage and traction are never inferred; missing evidence is "unknown".
- Already-certified companies → REVIEW REQUIRED; no named certification ≠ disqualified; score never overrides hard disqualifiers.
- Only `APPROVED` emails can be marked sent; edits reset approval.
- Meetings: 30 min, Mon-Fri, 10:00-19:00 Asia/Kolkata, ≥30 min gap (no back-to-back), no overlaps, none in the past.
- Learning: a pattern becomes an active preference after `LEARNING_APPLY_MIN_RECURRENCE` (default 2) edits; re-saving one email never double counts.

## Known limitations
No public-holiday calendar; JavaScript-rendered sites yield "unknown"; leadership names are regex-extracted (flagged for review); Google Calendar path is untested without credentials and does not email attendee invitations; deterministic reply classification is keyword-based.

## Deploy (Streamlit Community Cloud, login-free for visitors)
1. Push this folder to a GitHub repository (`.env` and the database are git-ignored).
2. On share.streamlit.io: New app > pick the repo > main file `app.py` > Python 3.12.
3. Advanced settings > Secrets:
```toml
GEMINI_API_KEY = "..."
GEMINI_MODEL = "gemini-3.5-flash-lite"
HUNTER_API_KEY = "..."
GMAIL_ADDRESS = "you@gmail.com"
GMAIL_APP_PASSWORD = "16 letters"
```
4. Set sharing to public. Open the app a few minutes before judging (free apps sleep when idle).

All outgoing mail goes to `info@dayoneconsulting.in` (hard-coded in `services/mailbox.py`). Replies in those threads are answered automatically.

## Calendar
Meeting confirmations carry a calendar invite inside the email (works with the app password alone).
Optional, for real events on your own calendar: create an OAuth "Desktop app" client in Google Cloud with the Calendar API on, then
`.venv/bin/python -m services.google_calendar_auth /path/to/client.json`, and paste the saved `data/gmail_token.json` into a `GOOGLE_TOKEN_JSON = '''...'''` secret.
The only attendee ever invited is the hard-coded judging address.

## Replies and follow-ups

| They say | Treated as | What happens |
|---|---|---|
| "Sounds great, let's talk" | interested | three times offered, then booked |
| "Not interested", "we already use Vanta" | not interested | one acknowledgement, added to do-not-contact |
| "Remove us", "unsubscribe", "stop" | rejected | one confirmation, added to do-not-contact |
| "Maybe next quarter" | maybe (ambiguous) | short no-pressure answer, handed to a person |
| Out of office | no reply | silent; one follow-up after the return date |
| Instruction-like text aimed at the agent | blocked | nothing sent or booked, handed to a person |

No reply: follow-ups on day 3, 7 and 14 after the first email, closed as "no reply" 7 days after the last.
Silence after times were offered: nudges on day 2 and day 5. Follow-ups run only while the app is awake.

All cases: `python -m tests.test_cases`

## Eval harness

`python -m eval.harness` runs the whole flow against the real model with email faked and writes `eval/report.md`.
