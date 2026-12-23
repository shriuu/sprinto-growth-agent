"""A restart wipes the app's database. Conversations are still in Gmail and calls still in Google Calendar, so both are read back.
Only reads: nothing is sent, and no calendar event is changed."""
import re
from datetime import datetime, timedelta, timezone
from database import db
from services import history, runner, calendar_service as C, mailbox as M
from agents import reply_agent

BOOKED = re.compile(r"booked for \w+ (\d{1,2} \w+ \d{4}), (\d\d:\d\d) IST")
CANCELLED = re.compile(r"\b(?:cancelled|canceled)\b", re.I)


def website_of(name):
    return next((u for u in runner.TARGETS if u.split(".")[0].lower() == name.lower().replace(" ", "")), None)


def booked_time(messages):
    """The time of the call that still stands according to the emails, or None."""
    at = None
    for who, _, body in messages:
        if who != "Agent": continue
        hit = BOOKED.search(body)
        if hit: at = datetime.strptime(f"{hit[1]} {hit[2]}", "%d %B %Y %H:%M").replace(tzinfo=C.IST)
        elif CANCELLED.search(body): at = None
    return at


def _event_at(company, start):
    if C.mode() != "GOOGLE_CALENDAR": return None
    items = C._gcal().events().list(calendarId=C._cal_id(), timeMin=(start - timedelta(minutes=1)).isoformat(), timeMax=(start + timedelta(minutes=1)).isoformat(),
                                    singleEvents=True).execute().get("items", [])
    return next((e["id"] for e in items if company.lower() in e.get("summary", "").lower()), None)


def _add(conv, name, cid):
    for i, ((who, when, body), mid) in enumerate(zip(conv["messages"], conv["mids"])):
        if db.list_where("mail_log", msg_id=mid): continue
        row = dict(msg_id=mid, company_id=cid, subject=conv["subject"], body=body, created_at=when.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"))
        if who == "Agent": row.update(direction="OUT", status="SENT", kind="outreach" if i == 0 else "reply")
        else:
            intent = reply_agent.classify_reply(body, use_model=False)["intent"]
            row.update(direction="IN", status="RECEIVED", label=reply_agent.LABELS.get(intent, "Hesitant"), quote=reply_agent.deciding_words(body, intent))
        db.insert("mail_log", **row)


def run(days=3, say=lambda text: None):
    """Returns (companies restored, calls restored). Does nothing if this database already has mail."""
    if not M.configured() or db.count("mail_log"): return 0, 0
    convs, problem = history.load()
    if problem: say(problem); return 0, 0
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    names = history.known_names()
    restored = calls = 0
    for conv in history.latest([c for c in convs if c["messages"][-1][1] > cutoff], names):
        name = history.company_of(conv, names)
        url = website_of(name)
        if not url: continue
        found = next((c for c in db.list_where("companies") if c["name"].lower() == name.lower()), None)
        if not found:
            runner.score(url)
            found = next((c for c in db.list_where("companies") if c["name"].lower() == name.lower()), None)
        if not found: continue
        cid = found["company_id"]
        _add(conv, name, cid)
        restored += 1
        db.update("companies", cid, prospect_status="CONTACTED")
        start = booked_time(conv["messages"])
        if not start or start < datetime.now(C.IST) - timedelta(days=1): continue
        try: event = _event_at(found["name"], start)
        except Exception: event = None
        if not event: continue
        db.insert("meetings", company_id=cid, start_time=start.isoformat(), end_time=(start + timedelta(minutes=30)).isoformat(),
                  meeting_status="CONFIRMED", calendar_source="GOOGLE_CALENDAR", calendar_event_id=event, invite_sent=1)
        db.update("companies", cid, prospect_status="MEETING_BOOKED")
        calls += 1
    return restored, calls
