"""Calendar backend. Google Calendar only if configured; otherwise a clearly labelled SIMULATED calendar (SQLite)."""
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from utils import config
from database import db

IST = ZoneInfo(config.MEETING_TZ)


def _oauth_ok():
    from services import google_calendar_auth as A
    return A.token_info() is not None


def mode():
    return "GOOGLE_CALENDAR" if (_oauth_ok() or config.gcal_enabled()) else "SIMULATED"


def _cal_id():
    return config.GCAL_CALENDAR_ID or "primary"


def _gcal():
    from googleapiclient.discovery import build
    if _oauth_ok():       # your own Google sign-in: events land on your calendar
        from services import google_calendar_auth as A
        creds = A.credentials()
    else:                 # service account on a shared calendar (cannot invite attendees)
        from google.oauth2 import service_account
        creds = service_account.Credentials.from_service_account_file(config.GCAL_CREDENTIALS_FILE, scopes=["https://www.googleapis.com/auth/calendar"])
    return build("calendar", "v3", credentials=creds, cache_discovery=False)


_BUSY = {}           # (from, to) -> (asked at, blocks). Finding free times checks every slot; Google is asked once per day range.
BUSY_FOR = 20        # seconds


def _google_busy(day_start, day_end):
    key = (day_start.isoformat(), day_end.isoformat())
    hit = _BUSY.get(key)
    if hit and time.monotonic() - hit[0] < BUSY_FOR: return hit[1]
    fb = _gcal().freebusy().query(body={"timeMin": key[0], "timeMax": key[1], "items": [{"id": _cal_id()}]}).execute()
    out = [tuple(datetime.fromisoformat(b[k].replace("Z", "+00:00")).astimezone(IST) for k in ("start", "end"))
           for b in fb["calendars"][_cal_id()].get("busy", [])]
    _BUSY[key] = (time.monotonic(), out)
    return out


def busy_intervals(day_start, day_end):
    """Busy (start, end) datetimes in IST between two datetimes: local confirmed meetings (+ Google busy if configured)."""
    busy = []
    for m in db.query("SELECT start_time, end_time FROM meetings WHERE meeting_status = 'CONFIRMED'"):
        busy.append((datetime.fromisoformat(m["start_time"]), datetime.fromisoformat(m["end_time"])))
    if mode() == "GOOGLE_CALENDAR":
        try: busy += _google_busy(day_start, day_end)
        except Exception: pass  # local meetings still enforced; caller labels mode
    return busy


def cancel_event(event_id):
    """Remove the event and let Google tell the invitee. True if Google did it."""
    if not event_id or mode() != "GOOGLE_CALENDAR": return False
    _BUSY.clear()
    try: _gcal().events().delete(calendarId=_cal_id(), eventId=event_id, sendUpdates="all").execute(); return True
    except Exception: return False


# goes in the invite, so the prospect reads it too: purpose and agenda only, nothing internal
AGENDA = ("30-minute intro call about SOC 2, ISO 27001 and similar compliance work.\n\n"
          "Agenda:\n1. Where you are today\n2. What your customers are asking for\n3. How Sprinto helps\n4. Next steps")

_LINKS = {}          # event id -> (Meet link, calendar link), asked once


def event_links(meeting):
    """(Google Meet link, calendar event link) of a booked call; '' for whatever there is none of."""
    eid = meeting.get("calendar_event_id")
    if not eid or meeting.get("calendar_source") != "GOOGLE_CALENDAR" or mode() != "GOOGLE_CALENDAR": return "", ""
    if eid not in _LINKS:
        try: ev = _gcal().events().get(calendarId=_cal_id(), eventId=eid).execute()
        except Exception: return "", ""
        _LINKS[eid] = (ev.get("hangoutLink", ""), ev.get("htmlLink", ""))
    return _LINKS[eid]


def meet_link(event_id):
    """The Google Meet link of an event we created, or ''."""
    try: return _gcal().events().get(calendarId=_cal_id(), eventId=event_id).execute().get("hangoutLink", "")
    except Exception: return ""


def create_event(summary, start, end, attendee=None):
    """Returns (source, event_id, invite_sent). Creates a real Google event with a Meet link. The attendee is invited (and emailed by Google)
    when given."""
    _BUSY.clear()
    if mode() == "GOOGLE_CALENDAR":
        try:
            body = {"summary": summary, "description": AGENDA, "start": {"dateTime": start.isoformat(), "timeZone": config.MEETING_TZ},
                    "end": {"dateTime": end.isoformat(), "timeZone": config.MEETING_TZ}}
            if _oauth_ok():
                body["conferenceData"] = {"createRequest": {"requestId": f"sprinto-{int(start.timestamp())}", "conferenceSolutionKey": {"type": "hangoutsMeet"}}}
            if attendee and _oauth_ok(): body["attendees"] = [{"email": attendee}]
            ev = _gcal().events().insert(calendarId=_cal_id(), body=body, conferenceDataVersion=1 if _oauth_ok() else 0,
                                         sendUpdates="all" if "attendees" in body else "none").execute()
            return "GOOGLE_CALENDAR", ev.get("id"), True
        except Exception as e:
            return "SIMULATED", None, False  # fall back, honestly labelled
    return "SIMULATED", None, False
