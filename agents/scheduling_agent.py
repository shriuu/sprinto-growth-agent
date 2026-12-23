"""Meeting Scheduling Agent: 30 min, weekdays, 10:00-19:00 Asia/Kolkata, no back-to-back. Honest about mock vs real calendar."""
import re
from datetime import datetime, date, time, timedelta
from zoneinfo import ZoneInfo
from database import db
from services import calendar_service
from utils import config
from services.mailbox import RECIPIENT

IST = ZoneInfo(config.MEETING_TZ)
DUR = timedelta(minutes=config.MEETING_MINUTES)
GAP = timedelta(minutes=config.MIN_GAP_MINUTES)


def to_ist(dt):
    if isinstance(dt, str):
        dt = datetime.fromisoformat(dt)
    return dt.replace(tzinfo=IST) if dt.tzinfo is None else dt.astimezone(IST)


def _now(now): return to_ist(now) if now else datetime.now(IST)


def validate_meeting_slot(start_time, now=None):
    """Return {valid, reasons, start, end}. Reasons name every violated constraint."""
    try:
        s = to_ist(start_time)
    except Exception:
        return {"valid": False, "reasons": ["Could not parse the time"], "start": None, "end": None}
    e, reasons = s + DUR, []
    if s.weekday() >= 5: reasons.append("Weekends are not allowed (weekdays only)")
    if s.time() < time(config.DAY_START_HOUR) or e > s.replace(hour=config.DAY_END_HOUR, minute=0, second=0, microsecond=0):
        reasons.append(f"Outside {config.DAY_START_HOUR}:00-{config.DAY_END_HOUR}:00 IST (a {config.MEETING_MINUTES}-minute meeting must end by {config.DAY_END_HOUR}:00)")
    if s <= _now(now): reasons.append("Time is in the past")
    day0 = s.replace(hour=0, minute=0, second=0, microsecond=0)
    for bs, be in calendar_service.busy_intervals(day0 - timedelta(days=1), day0 + timedelta(days=2)):
        if s < be and e > bs: reasons.append(f"Overlaps an existing meeting ({bs:%H:%M}-{be:%H:%M} IST)")
        elif s < be + GAP and e + GAP > bs: reasons.append(f"Too close to an existing meeting ({bs:%H:%M}-{be:%H:%M} IST): need a {config.MIN_GAP_MINUTES}-minute gap, no back-to-back calls")
    return {"valid": not reasons, "reasons": reasons, "start": s, "end": e}


def get_available_slots(day, now=None):
    d = date.fromisoformat(day) if isinstance(day, str) else (day.date() if isinstance(day, datetime) else day)
    if d.weekday() >= 5:
        return []
    out, cur = [], datetime.combine(d, time(config.DAY_START_HOUR), IST)
    while cur + DUR <= datetime.combine(d, time(config.DAY_END_HOUR), IST):
        if validate_meeting_slot(cur, now)["valid"]: out.append(cur)
        cur += DUR
    return out


def next_slots(n=3, now=None, start_day=None):
    out, d = [], start_day or _now(now).date()
    for _ in range(30):
        for s in get_available_slots(d, now):
            out.append(s)
            if len(out) == n: return out
        d += timedelta(days=1)
    return out


def asked_week(text, now=None):
    """The Monday they mean by "next week", else None."""
    if not re.search(r"\bnext week\b", text or "", re.I): return None
    d = _now(now).date()
    return d + timedelta(days=7 - d.weekday())


def detect_meeting_intent(text):
    return bool(re.search(r"\b(meet|meeting|call|chat|demo|schedule|calendar|availab|slot|tuesday|monday|wednesday|thursday|friday|tomorrow)\b", text or "", re.I))


ZONES = ((r"pst|pdt|pacific time", "America/Los_Angeles"), (r"est|edt|eastern (?:standard |daylight )?time", "America/New_York"),
         (r"cst|cdt|central time", "America/Chicago"), (r"cet|cest|central european", "Europe/Berlin"), (r"bst|london time|uk time", "Europe/London"),
         (r"utc|gmt", "UTC"), (r"sgt|singapore time", "Asia/Singapore"), (r"dubai time|gulf time", "Asia/Dubai"),
         (r"aest|aedt|sydney time", "Australia/Sydney"), (r"jst|tokyo time", "Asia/Tokyo"))


def zone_of(text):
    """(ZoneInfo, the words that named it) for a non-IST timezone in a reply, else (None, "")."""
    for rx, name in ZONES:
        m = re.search(r"\b(?:" + rx + r")\b", text or "", re.I)
        if m: return ZoneInfo(name), m[0]
    return None, ""


def flexible_slots(zone, n=3, now=None):
    """One open slot on each of the next n working days: the one nearest 11:00 for the other side."""
    out, d = [], _now(now).date()
    for _ in range(30):
        free = get_available_slots(d, now)
        if free:
            out.append(min(free, key=lambda s: abs((s.astimezone(zone).hour + s.astimezone(zone).minute / 60 - 11 + 12) % 24 - 12)))
            if len(out) == n: break
        d += timedelta(days=1)
    return out


def parse_proposed_times(text, now=None):
    """Best-effort parse of times in a reply. Times with an explicit non-IST zone are returned as needing human conversion."""
    n, found, flags = _now(now), [], []
    if zone_of(text)[0]:
        flags.append("Reply mentions a non-IST timezone: convert manually before proposing")
        return found, flags
    for m in re.finditer(r"(20\d\d-\d\d-\d\d)[ T](\d{1,2}):(\d\d)", text or ""):
        found.append(datetime.fromisoformat(f"{m[1]} {int(m[2]):02d}:{m[3]}").replace(tzinfo=IST))
    MON = {m: i + 1 for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}
    TM = r"(?:\s*(?:at|@|,)?\s*(\d{1,2})(?::(\d\d))?\s*(am|pm)?)?"
    for rx, order in ((r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?,?\s*(20\d\d)?" + TM, "dm"),
                      (r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s*(20\d\d)?" + TM, "md")):
        for m in re.finditer(rx, text or "", re.I):
            dd, mm = (m[1], m[2]) if order == "dm" else (m[2], m[1])
            h, mi, ap = m[4], m[5], (m[6] or "").lower()
            if h is None: continue
            h, mi = int(h), int(mi or 0)
            if ap == "pm" and h < 12: h += 12
            if ap == "am" and h == 12: h = 0
            if not ap and h < 9: h += 12
            yr = int(m[3]) if m[3] else n.year
            try: d = date(yr, MON[mm.lower()[:3]], int(dd))
            except ValueError: continue
            if not m[3] and d < n.date(): d = d.replace(year=yr + 1)
            if 0 <= h < 24: found.append(datetime.combine(d, time(h, mi), IST))
    if found: return found, flags
    days = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    for m in re.finditer(r"\b(tomorrow|" + "|".join(days) + r")\b[^.\d]{0,30}?(\d{1,2})(?::(\d\d))?\s*(am|pm)?", text or "", re.I):
        h, mi, ap = int(m[2]), int(m[3] or 0), (m[4] or "").lower()
        if ap == "pm" and h < 12: h += 12
        if ap == "am" and h == 12: h = 0
        if not ap and h < 9: h += 12  # "at 3" in business context
        d = n.date() + timedelta(days=1) if m[1].lower() == "tomorrow" else n.date() + timedelta(days=(days.index(m[1].lower()) - n.weekday()) % 7 or 7)
        if 0 <= h < 24: found.append(datetime.combine(d, time(h, mi), IST))
    return found, flags


def propose_slot(company_id, contact_id, start_time, now=None):
    v = validate_meeting_slot(start_time, now)
    if not v["valid"]: return {"ok": False, **v}
    mid = db.insert("meetings", company_id=company_id, contact_id=contact_id, start_time=v["start"].isoformat(), end_time=v["end"].isoformat(),
                    meeting_status="PROPOSED", calendar_source=calendar_service.mode())
    return {"ok": True, "meeting_id": mid, **v}


def create_meeting(company_id, contact_id, start_time, now=None):
    v = validate_meeting_slot(start_time, now)
    if not v["valid"]:
        return {"ok": False, **v}
    co = db.get("companies", company_id)
    source, event_id, event_created = calendar_service.create_event(f"Sprinto intro call: {co['name']}", v["start"], v["end"], attendee=RECIPIENT)
    prop = [m for m in db.list_where("meetings", company_id=company_id, meeting_status="PROPOSED") if m["start_time"] == v["start"].isoformat()]
    vals = dict(company_id=company_id, contact_id=contact_id, start_time=v["start"].isoformat(), end_time=v["end"].isoformat(), meeting_status="CONFIRMED",
                calendar_source=source, calendar_event_id=event_id, invite_sent=int(event_created))
    if prop: db.update("meetings", prop[0]["meeting_id"], **vals); mid = prop[0]["meeting_id"]
    else: mid = db.insert("meetings", **vals)
    db.update("companies", company_id, prospect_status="MEETING_BOOKED")
    note = (f"Google Calendar event created; Google invited {RECIPIENT}." if event_created
            else "SIMULATED calendar only: no real calendar event or invitation was created.")
    return {"ok": True, "meeting_id": mid, "calendar_source": source, "note": note, **v}


def respond_to_proposal(company_id, contact_id, proposed_start, now=None):
    """Prospect proposes a time: accept if valid, otherwise return alternatives."""
    r = create_meeting(company_id, contact_id, proposed_start, now)
    if r["ok"]: return {**r, "action": "ACCEPTED"}
    s = r.get("start")
    alts = next_slots(3, now, start_day=s.date() if s else None)
    return {**r, "action": "COUNTER_PROPOSE", "alternatives": alts}
