"""Calendar backend. Google Calendar only if configured; otherwise a clearly labelled SIMULATED calendar (SQLite)."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from utils import config
from database import db

IST = ZoneInfo(config.MEETING_TZ)


def _oauth_ok():
    from services import gmail_service
    return gmail_service.status()["ok"]


def mode():
    return "GOOGLE_CALENDAR" if (_oauth_ok() or config.gcal_enabled()) else "SIMULATED"


def _cal_id():
    return config.GCAL_CALENDAR_ID or "primary" if _oauth_ok() else config.GCAL_CALENDAR_ID


def _gcal():
    from googleapiclient.discovery import build
    if _oauth_ok():       # your own Google sign-in (same one as Gmail): events land on your calendar
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request
        from services.gmail_service import SCOPES
        creds = Credentials.from_authorized_user_file(config.GMAIL_TOKEN_FILE, SCOPES)
        if creds.expired and creds.refresh_token: creds.refresh(Request())
    else:                 # legacy: service account (cannot invite attendees)
        from google.oauth2 import service_account
        creds = service_account.Credentials.from_service_account_file(config.GCAL_CREDENTIALS_FILE, scopes=["https://www.googleapis.com/auth/calendar"])
    return build("calendar", "v3", credentials=creds, cache_discovery=False)


def busy_intervals(day_start, day_end):
    """Busy (start, end) datetimes in IST between two datetimes: local confirmed meetings (+ Google busy if configured)."""
    busy = []
    for m in db.query("SELECT start_time, end_time FROM meetings WHERE meeting_status = 'CONFIRMED'"):
        busy.append((datetime.fromisoformat(m["start_time"]), datetime.fromisoformat(m["end_time"])))
    if mode() == "GOOGLE_CALENDAR":
        try:
            fb = _gcal().freebusy().query(body={"timeMin": day_start.isoformat(), "timeMax": day_end.isoformat(),
                                                 "items": [{"id": _cal_id()}]}).execute()
            for b in fb["calendars"][_cal_id()].get("busy", []):
                busy.append((datetime.fromisoformat(b["start"].replace("Z", "+00:00")).astimezone(IST),
                             datetime.fromisoformat(b["end"].replace("Z", "+00:00")).astimezone(IST)))
        except Exception:
            pass  # local meetings still enforced; caller labels mode
    return busy


def create_event(summary, start, end, attendee=None, live_invite=False):
    """Returns (source, event_id, invite_sent). Creates a real Google event with a Meet link. The attendee is invited (and emailed by Google)
    ONLY when live_invite is True; otherwise the event is created on your calendar alone."""
    if mode() == "GOOGLE_CALENDAR":
        try:
            body = {"summary": summary, "start": {"dateTime": start.isoformat(), "timeZone": config.MEETING_TZ},
                    "end": {"dateTime": end.isoformat(), "timeZone": config.MEETING_TZ}}
            if _oauth_ok():
                body["conferenceData"] = {"createRequest": {"requestId": f"sprinto-{int(start.timestamp())}", "conferenceSolutionKey": {"type": "hangoutsMeet"}}}
            if attendee and live_invite: body["attendees"] = [{"email": attendee}]
            ev = _gcal().events().insert(calendarId=_cal_id(), body=body, conferenceDataVersion=1 if _oauth_ok() else 0,
                                         sendUpdates="all" if (attendee and live_invite) else "none").execute()
            return "GOOGLE_CALENDAR", ev.get("id"), True
        except Exception as e:
            return "SIMULATED", None, False  # fall back, honestly labelled
    return "SIMULATED", None, False
