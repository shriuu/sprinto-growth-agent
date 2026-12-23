"""Session 4: the reply-handling agent as a LangGraph state machine.
The five decisions, fixed BEFORE the build:
  1. Tools + descriptions (TOOL_SPECS: what it does / when to use / when NOT to / what it returns)
  2. State schema (six fields, below)           3. Edges (graph at the bottom; counter-propose loops back to check_calendar)
  4. Retry table (decide_failure grid)          5. Framework: LangGraph, because the state is interdependent, a branch loops, and retries need memory.
Safety: the MODEL only classifies the reply. Every tool call is made by this graph, never chosen by text inside a reply, so a stranger's reply cannot make it act."""
import json, re
from datetime import datetime, timedelta
from typing import Optional, TypedDict
from database import db
from agents import reply_agent, scheduling_agent as S
from services import calendar_service

MAX_RETRIES = 3        # iteration caps are decided before the build, not discovered in production
MAX_ROUNDS = 3         # prospect <-> agent counter-proposal rounds before a human takes over
MAX_DAYS_OUT = 30      # check_calendar refuses further-out dates


class State(TypedDict, total=False):
    # the six fields fixed before the run
    reply_status: str            # no_reply | interested | not_interested | ambiguous
    calendar_checked: bool
    times_proposed: list         # ISO strings offered to the prospect
    reply_round: int
    meeting_status: str          # unscheduled | pending_confirmation | confirmed
    crm_logged: bool
    # plumbing (not part of the schema contract)
    company_id: int; contact_id: Optional[int]; reply_text: str; reply_id: Optional[int]; category: str
    requested: Optional[str]; free_slots: list; outbox: list; trace: list; halted: Optional[str]; outcome: str; now: Optional[str]; guard: Optional[str]; message: str
    status: str; intent: str; note: str   # status: ok | skipped | escalated | aborted


TOOL_SPECS = {
    "send_email": {"does": "Queues an outbound email to the prospect as a DRAFT for human approval. It never delivers anything by itself.",
                   "use_when": "Replying to an interested prospect with times or a confirmation.",
                   "not_when": "To a prospect who said not interested, to anyone on the do-not-contact list, or to confirm a meeting that is not booked.",
                   "returns": "{queued: bool, draft_id}. A failure here is non-blocking."},
    "check_calendar": {"does": "Reports whether a given day has open 30-minute slots (weekdays, 10:00-19:00 IST, 30-min gap).",
                       "use_when": "Before proposing times and before accepting a time the prospect suggested.",
                       "not_when": "For dates more than 30 days out, weekends, or to book anything (read only).",
                       "returns": "{status: free | busy | no_calendar_access, slots: [...], source}."},
    "propose_time": {"does": "Offers up to 3 free slots to the prospect (drafts the email via send_email, records the proposals).",
                     "use_when": "The prospect is interested and has not named a workable time.",
                     "not_when": "Before check_calendar has run, or once a meeting is confirmed.",
                     "returns": "{proposed: [ISO times], draft_id}; sets meeting_status = pending_confirmation."},
    "book_meeting": {"does": "Creates the meeting on the calendar for a slot the prospect accepted.",
                     "use_when": "The prospect named a time that check_calendar showed free.",
                     "not_when": "When the time is not confirmed by the prospect, or the calendar was not checked.",
                     "returns": "{meeting_id, calendar_source, note}. If the invite bounces, the run aborts."},
    "update_crm": {"does": "Writes the outcome of this conversation to the CRM log and the company's status.",
                   "use_when": "At the end of every run that reached a result (interested, booked, not interested).",
                   "not_when": "Mid-conversation, while the outcome is still open.",
                   "returns": "{logged: bool}."},
}


class ToolError(Exception):
    def __init__(self, msg, transient=True):
        super().__init__(msg); self.transient = transient


# What each tool's failure means for whatever comes after it
DEMAND = {"send_email": "none", "check_calendar": "human", "propose_time": "human", "book_meeting": "no_substitute", "update_crm": "human"}


def decide_failure(transient, demand, attempt):
    """The retry/escalate grid. Returns retry | skip | escalate | abort."""
    capped = attempt >= MAX_RETRIES
    if demand == "none" and not capped: return "retry"     # a failed email (bad address too) is retried, then skipped
    if transient:
        if not capped: return "retry"
        return {"none": "skip", "human": "escalate", "no_substitute": "abort"}[demand]
    return {"none": "skip", "human": "escalate", "no_substitute": "abort"}[demand]


FAULTS = {}   # test hook: tool name -> list of exceptions to raise on successive calls


def _call(st, name, fn, **kw):
    """Run one tool under the retry policy. Returns (ok, result). May set st['halted']."""
    attempt = 0
    while True:
        attempt += 1
        try:
            if FAULTS.get(name): raise FAULTS[name].pop(0)
            res = fn(st, **kw)
            st["trace"].append({"tool": name, "ok": True, "attempt": attempt, "result": _short(res)})
            return True, res
        except ToolError as e:
            act = decide_failure(e.transient, DEMAND[name], attempt)
            if name == "update_crm" and st.get("meeting_status") == "confirmed": act = "escalate"   # meeting exists, CRM doesn't know: alert now
            st["trace"].append({"tool": name, "ok": False, "attempt": attempt, "error": str(e), "kind": "transient" if e.transient else "permanent", "action": act})
            if act == "retry": continue
            if act == "skip": st["status"] = "skipped"; return False, None
            st["halted"] = act
            st["status"] = "escalated" if act == "escalate" else "aborted"
            st["outcome"] = ("ESCALATED_TO_HUMAN" if act == "escalate" else "ABORTED") + f": {name} failed ({e})"
            return False, None


def _short(r): return json.loads(json.dumps(r, default=str)) if r is not None else None


# ── Tools
def t_send_email(st, subject, body):
    did = len(st["outbox"]) + 1
    st["outbox"].append({"draft_id": did, "subject": subject, "body": body, "status": "DRAFT: not sent. A human must approve and send it."})
    return {"queued": True, "draft_id": did}


def _now(st): return datetime.fromisoformat(st["now"]) if st.get("now") else None


def t_check_calendar(st, day):
    now = S.to_ist(_now(st)) if st.get("now") else datetime.now(S.IST)
    d = datetime.fromisoformat(day).date() if isinstance(day, str) else day
    if d > (now + timedelta(days=MAX_DAYS_OUT)).date(): raise ToolError(f"{d} is more than {MAX_DAYS_OUT} days out", transient=False)
    slots = S.get_available_slots(d, _now(st))
    return {"status": "free" if slots else "busy", "slots": [s.isoformat() for s in slots], "source": calendar_service.mode()}


def t_propose_time(st, slots):
    chosen = slots[:3]
    for s in chosen: S.propose_slot(st["company_id"], st.get("contact_id"), datetime.fromisoformat(s), _now(st))
    nice = "\n".join("• " + datetime.fromisoformat(s).strftime("%a %d %b, %I:%M %p IST") for s in chosen)
    ok, r = _call(st, "send_email", t_send_email, subject="Re: quick intro call",
                  body=f"Thank you for getting back to me, I'd be happy to set up a call.\n\nWould any of these times work for a 30-minute conversation?\n\n{nice}\n\nIf none of them suit you, just send me a time that does.")
    if st.get("halted"): raise ToolError("send_email failed", transient=False)
    st["times_proposed"] = list(st.get("times_proposed", [])) + chosen
    st["meeting_status"] = "pending_confirmation"
    return {"proposed": chosen, "draft_id": r["draft_id"] if ok else None, "email_skipped": not ok}


def t_book_meeting(st, start):
    r = S.create_meeting(st["company_id"], st.get("contact_id"), datetime.fromisoformat(start), _now(st))
    if not r["ok"]: raise ToolError("; ".join(r.get("reasons", [])) or "slot rejected", transient=False)
    for m in db.list_where("meetings", company_id=st["company_id"], meeting_status="PROPOSED"):   # other offered slots are released
        db.update("meetings", m["meeting_id"], meeting_status="CANCELLED")
    st["meeting_status"] = "confirmed"
    return {"meeting_id": r["meeting_id"], "calendar_source": r["calendar_source"], "note": r["note"]}


def t_update_crm(st, outcome, detail=""):
    db.insert("crm_log", company_id=st["company_id"], outcome=outcome, detail=detail)
    st["crm_logged"] = True
    return {"logged": True}


# ── Nodes
def _escalate(st, why):
    st["halted"], st["status"], st["outcome"] = "escalate", "escalated", "ESCALATED_TO_HUMAN: " + why
    return st


def _picked(text, offered):
    """'the second one', 'option 2', '11am works': which of the times we offered did they mean?"""
    last = offered[-3:]
    named_day = re.search(r"\b(?:mon|tues|wednes|thurs|fri|satur|sun)day\b|\btomorrow\b|\b(?:jan(?:uary)?|feb(?:ruary)?|march|april|june|july|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b|\d(?:st|nd|rd|th)\s+(?:of\s+)?may\b", text, re.I)
    m = re.search(r"\b(first|second|third|1st|2nd|3rd)\b(?!\s+(?:of\s+)?(?:week|quarter|half|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec))|\b(?:option|slot|number)\s*([123])\b", text, re.I)
    if m:
        i = {"first": 0, "1st": 0, "second": 1, "2nd": 1, "third": 2, "3rd": 2}.get((m[1] or "").lower(), int(m[2] or 1) - 1)
        return last[i] if i < len(last) else None
    m = re.search(r"\b(\d{1,2})(?::(\d\d))?\s?(am|pm)\b", text, re.I)
    if m and not named_day:      # "Saturday at 11am" must never match our Wednesday 11am on the hour alone
        h = int(m[1]) % 12 + (12 if m[3].lower() == "pm" else 0)
        hit = [s for s in last if (datetime.fromisoformat(s).hour, datetime.fromisoformat(s).minute) == (h, int(m[2] or 0))]
        if len(hit) == 1: return hit[0]
    return None


def offer_flexible(company_id, contact_id, zone, now=None, not_this=None):
    """Hold three slots and show each in IST and in their time. Returns (ISO starts, message)."""
    slots = [s for s in S.flexible_slots(zone, 4, now) if s.isoformat() != not_this][:3]
    lines = []
    for s in slots:
        S.propose_slot(company_id, contact_id, s, now)
        theirs = s.astimezone(zone)
        label = theirs.tzname() if theirs.tzname()[0].isalpha() else zone.key.split("/")[-1] + " time"
        day = "" if theirs.date() == s.date() else theirs.strftime("%A ")
        lines.append(f"• {s:%A %d %B, %H:%M} IST ({day}{theirs:%H:%M} {label} for you)")
    return [s.isoformat() for s in slots], ("Since we're in different time zones, I'll look for a time that is comfortable for both of us. "
            "We're based in India and take calls from 10:00 to 19:00 IST on weekdays.\n\nWould one of these work for you?\n\n" + "\n".join(lines) +
            "\n\nIf none of them is comfortable, tell me the hours that suit you and we'll find something flexible.")


def _picked_abroad(text, offered, zone, words):
    """They answered in their own time ('9am EST works'): match it against the times we offered, shown in their zone."""
    theirs = [datetime.fromisoformat(s).astimezone(zone).isoformat() for s in offered[-3:]]
    hit = _picked(text.replace(words, " "), theirs)
    return offered[-3:][theirs.index(hit)] if hit else None


def n_classify(st):
    st["reply_round"] = st.get("reply_round", 0) + 1
    st["status"], st["note"] = "ok", ""
    text = reply_agent.normalise(st["reply_text"])
    if reply_agent.is_injection(text):
        st["guard"] = "Reply contains instruction-like text aimed at the agent: no tool was run; a human must read it."
        st["reply_status"], st["intent"] = "ambiguous", "unclear"
        st["trace"].append({"node": "classify", "guard": st["guard"]}); return _escalate(st, st["guard"])
    if st.get("reply_id") is None:
        rid, r = reply_agent.add_reply(st["company_id"], text); st["reply_id"] = rid
    else:
        r = reply_agent.classify_reply(text)
    cat, intent = r["category"], r["intent"]
    pending = st.get("meeting_status") == "pending_confirmation"
    zone, words = S.zone_of(text)
    offered = st.get("times_proposed") or []
    pick = (_picked_abroad(text, offered, zone, words) if zone else _picked(text, offered)) if pending else None
    when, zone_flags = S.parse_proposed_times(text, _now(st))
    if zone and intent not in ("not_interested", "rejected", "referral", "out_of_office") and (re.search(r"\d", text) or S.detect_meeting_intent(text)):
        cat, intent = "INTERESTED", "interested"     # a time or a call in their timezone
    if pending and intent not in ("not_interested", "rejected", "referral", "out_of_office") and (when or pick):
        cat, intent = "INTERESTED", "interested"     # we offered times; a reply that names one is an answer, whatever its wording
    st["category"], st["intent"] = cat, intent
    st["reply_status"] = {"interested": "interested", "not_interested": "not_interested", "rejected": "not_interested", "out_of_office": "no_reply"}.get(intent, "ambiguous")
    st["trace"].append({"node": "classify", "category": f"{cat} ({intent.replace('_', ' ')})", "by": r["classified_by"], "reply_status": st["reply_status"]})
    if st["reply_status"] == "not_interested":
        _suppress(st, intent)
        return st
    if st["reply_round"] > MAX_ROUNDS and not pick:        # choosing one of our times is never "going round in circles"
        st["trace"].append({"node": "classify", "cap": "reply_round"}); return _escalate(st, f"{MAX_ROUNDS} rounds without a confirmed time")
    if intent in ("question", "referral", "maybe", "unclear"):
        return _escalate(st, {"question": "request for information needs a person's judgement", "referral": "wrong person / referral needs a person",
                              "maybe": "ambiguous reply (maybe / later): not force-classified", "unclear": "intent unclear: not force-classified"}[intent])
    if intent == "out_of_office":
        st["outcome"] = "WAITING: out of office, follow-ups paused until they are back"
    else:
        if zone_flags and not pick:
            st["times_proposed"], st["message"] = offer_flexible(st["company_id"], st.get("contact_id"), zone, _now(st))
            st["meeting_status"], st["note"] = "pending_confirmation", "timezone"
            st["halted"], st["outcome"] = "timezone", "WAITING: offered times that suit both time zones"
            return st
        st["requested"] = pick or (when[0].isoformat() if when else None)
    return st


def _suppress(st, intent):
    """Not interested or rejected: never contact this company again."""
    from agents import outreach_agent
    co = db.get("companies", st["company_id"])
    dom = outreach_agent.add_do_not_contact(co["website"], "asked to be removed" if intent == "rejected" else "not interested")
    st["trace"].append({"node": "suppress", "category": f"{dom} added to the do-not-contact list"})


def route_after_classify(st):
    if st.get("halted"): return "end"
    if st["reply_status"] == "not_interested": return "update_crm"
    if st["reply_status"] == "interested": return "check_calendar"
    return "end"


def n_check_calendar(st):
    now = S.to_ist(_now(st)) if st.get("now") else datetime.now(S.IST)
    later = S.asked_week(st.get("reply_text"), now)
    day = datetime.fromisoformat(st["requested"]).date() if st.get("requested") else (S.next_slots(1, _now(st), start_day=later) or [now])[0].date()
    ok, r = _call(st, "check_calendar", t_check_calendar, day=day)
    if ok:
        st["calendar_checked"] = True; st["free_slots"] = r["slots"]
        if r["status"] == "busy":   # find the next day that has room
            nxt = S.next_slots(3, _now(st), start_day=day + timedelta(days=1)); st["free_slots"] = [s.isoformat() for s in nxt]
    return st


def route_after_calendar(st):
    if st.get("halted"): return "end"
    req = st.get("requested")
    if req and datetime.fromisoformat(req).isoformat() in [datetime.fromisoformat(s).isoformat() for s in st["free_slots"]] : return "book_meeting"
    return "propose_time"          # counter-propose: the prospect's reply loops back to check_calendar next round


def n_propose_time(st):
    slots = st["free_slots"] or [s.isoformat() for s in S.next_slots(3, _now(st))]
    _call(st, "propose_time", t_propose_time, slots=slots)
    if not st.get("halted"): st["outcome"] = "WAITING: times proposed, awaiting the prospect's choice (draft needs approval)"
    return st


def n_book(st):
    _call(st, "book_meeting", t_book_meeting, start=st["requested"])
    if not st.get("halted"):
        _call(st, "send_email", t_send_email, subject="Confirmed: intro call", body="Great, you're booked. A calendar invite will follow.")
    return st


def n_crm(st):
    out = "meeting_booked" if st.get("meeting_status") == "confirmed" else st.get("reply_status", "no_reply")
    _call(st, "update_crm", t_update_crm, outcome=out, detail=st.get("category", ""))
    if not st.get("halted"):
        db.update("companies", st["company_id"], prospect_status={"meeting_booked": "MEETING_BOOKED", "not_interested": "NOT_INTERESTED"}.get(out, "REPLIED"))
        st["outcome"] = {"meeting_booked": "DONE: meeting booked and logged", "not_interested": "DONE: closed as not interested, no follow-up"}.get(out, "DONE")
    return st


def route_after_book(st): return "end" if st.get("halted") else "update_crm"


def build_graph():
    from langgraph.graph import StateGraph, END
    g = StateGraph(State)
    for n, f in [("classify", n_classify), ("check_calendar", n_check_calendar), ("propose_time", n_propose_time), ("book_meeting", n_book), ("update_crm", n_crm)]:
        g.add_node(n, f)
    g.set_entry_point("classify")
    g.add_conditional_edges("classify", route_after_classify, {"update_crm": "update_crm", "check_calendar": "check_calendar", "end": END})
    g.add_conditional_edges("check_calendar", route_after_calendar, {"book_meeting": "book_meeting", "propose_time": "propose_time", "end": END})
    g.add_edge("propose_time", END)                       # waits for the prospect; their next reply re-enters at check_calendar (the loop)
    g.add_conditional_edges("book_meeting", route_after_book, {"update_crm": "update_crm", "end": END})
    g.add_edge("update_crm", END)
    return g.compile()


_GRAPH = None
EDGES = [("classify", "update_crm", "not interested"), ("classify", "check_calendar", "interested"), ("classify", "END", "no reply / out of office / escalate"),
         ("check_calendar", "book_meeting", "their time is free"), ("check_calendar", "propose_time", "busy or no time named"),
         ("propose_time", "(wait)", "prospect replies → back to check_calendar"), ("book_meeting", "update_crm", "booked"), ("update_crm", "END", "logged")]


CANCEL_RX = r"\bcancel|can'?t make|cannot make|won'?t (?:be able to )?make|call it off|drop the (?:call|meeting)"
MOVE_RX = r"reschedul|another (?:time|day|slot)|different (?:time|day)|move (?:it|the|our)|postpone|push (?:it|the|our)|change the (?:time|day)"
THANKS_RX = r"thank|see you|looking forward|great|perfect|sounds good|awesome"


def _nice(iso): return datetime.fromisoformat(iso).strftime("%A %d %B, %H:%M IST")


def cancel_meetings(company_id):
    """Release the calendar. Returns the meetings that were cancelled."""
    gone = db.list_where("meetings", company_id=company_id, meeting_status="CONFIRMED", order_by="start_time")
    for m in gone:
        calendar_service.cancel_event(m["calendar_event_id"])
        db.update("meetings", m["meeting_id"], meeting_status="CANCELLED")
    for m in db.list_where("meetings", company_id=company_id, meeting_status="PROPOSED"):
        db.update("meetings", m["meeting_id"], meeting_status="CANCELLED")
    if gone: db.update("companies", company_id, prospect_status="REPLIED")
    return gone


def offer_new_times(company_id, contact_id, now=None, not_this=None, start_day=None):
    """Hold three fresh slots. Returns (ISO starts, bulleted text)."""
    slots = [s.isoformat() for s in S.next_slots(4, now, start_day=start_day) if s.isoformat() != not_this][:3]
    for s in slots: S.propose_slot(company_id, contact_id, datetime.fromisoformat(s), now)
    return slots, "\n".join("• " + _nice(s) for s in slots)


def _after_booking(st_company, text, contact_id, now=None):
    """A reply after the meeting is booked: cancel it, move it, or leave it alone."""
    text = reply_agent.normalise(text)
    low = text.lower().replace("\u2019", "'")
    r = reply_agent.classify_reply(text)
    cancel, move = bool(re.search(CANCEL_RX, low)), bool(re.search(MOVE_RX, low))
    refused = bool(re.search(reply_agent.REJECT_RX + r"|not interested", low))
    if refused or (r["intent"] in ("rejected", "not_interested") and not (cancel or move)):
        if refused: cancel_meetings(st_company)
        return None                                                       # handled by the normal path (suppress and log)
    guard = reply_agent.is_injection(text)
    base = State(reply_status="interested", calendar_checked=True, times_proposed=[], reply_round=0, meeting_status="confirmed", crm_logged=True,
                 company_id=st_company, contact_id=contact_id, reply_text=text, outbox=[], free_slots=[], status="ok", intent=r["intent"],
                 category=r["category"], guard="instruction-like text" if guard else None, note="", halted=None,
                 trace=[{"node": "after booking", "category": r["category"]}], outcome="DONE: meeting already booked, nothing to change")
    booked = db.list_where("meetings", company_id=st_company, meeting_status="CONFIRMED", order_by="start_time")[-1]
    when, zone_flags = S.parse_proposed_times(text, now)
    zone = S.zone_of(text)[0]
    if cancel or move: base["intent"] = "interested" if move or when else "maybe"      # never read a change of plan as an absence notice
    if guard: _escalate(base, "instruction-like text after booking")
    elif (cancel or move) and when and not zone_flags:                           # they named the new time
        cancel_meetings(st_company)
        made = S.create_meeting(st_company, contact_id, when[0], now)
        if made["ok"]:
            base.update(outbox=[{"subject": "Confirmed: intro call", "body": ""}], outcome="DONE: meeting moved")
        else:
            slots, nice = offer_new_times(st_company, contact_id, now, booked['start_time'])
            base.update(meeting_status="pending_confirmation", times_proposed=slots, crm_logged=False, note="moved_offer", outcome="WAITING: times proposed after a move",
                        message=f"Of course. That time isn't open on our side, I'm sorry. Would one of these work instead?\n\n{nice}")
    elif move and zone:                                                   # another timezone: never book blind
        cancel_meetings(st_company)
        slots, msg = offer_flexible(st_company, contact_id, zone, now, booked['start_time'])
        base.update(meeting_status="pending_confirmation", times_proposed=slots, crm_logged=False, note="moved_offer", outcome="WAITING: times proposed after a move",
                    message=f"Of course, no problem at all. I've released {_nice(booked['start_time'])}.\n\n{msg}")
    elif move:
        cancel_meetings(st_company)
        slots, nice = offer_new_times(st_company, contact_id, now, booked['start_time'], S.asked_week(text, now))
        base.update(meeting_status="pending_confirmation", times_proposed=slots, crm_logged=False, note="moved_offer", outcome="WAITING: times proposed after a move",
                    message=f"Of course, no problem at all. I've released {_nice(booked['start_time'])}.\n\nWould one of these work instead?\n\n{nice}")
    elif cancel:
        cancel_meetings(st_company)
        base.update(meeting_status="unscheduled", note="cancelled", outcome="CANCELLED: call cancelled at their request",
                    message=f"Thank you for letting me know. I've cancelled our call on {_nice(booked['start_time'])}, so there's nothing you need to do.\n\nWhenever it suits you, just reply and we'll find a new time.")
    elif r["intent"] in ("question", "referral"): _escalate(base, "question after booking")
    elif re.search(THANKS_RX, low) and not any(x["state"] and '"closing"' in x["state"] for x in db.list_where("agent_runs", company_id=st_company)):
        base.update(note="closing", message=f"You're very welcome. I look forward to speaking with you on {_nice(booked['start_time'])}.")
    base["run_id"] = db.insert("agent_runs", company_id=st_company, state=json.dumps(base, default=str), trace=json.dumps(base["trace"]), outcome=base["outcome"])
    return base


def run_reply_agent(company_id, reply_text, contact_id=None, now=None):
    """Handle one inbound reply. Resumes an open conversation for this company (counter-propose loop) or starts a new one."""
    global _GRAPH
    if db.list_where("meetings", company_id=company_id, meeting_status="CONFIRMED"):
        done = _after_booking(company_id, reply_text, contact_id, now)
        if done: return done
    _GRAPH = _GRAPH or build_graph()
    # one conversation per company until it is finished: a hand-off must not reset the round count or the times already offered
    past = db.list_where("agent_runs", company_id=company_id, order_by="run_id")
    if past and past[-1]["state"] and not (past[-1]["outcome"] or "").startswith("DONE"):
        run = past[-1]; prior = json.loads(run["state"])
        st = {**prior, "reply_text": reply_text, "reply_id": None, "requested": None, "halted": None, "guard": None, "trace": list(prior.get("trace", [])) + [{"node": "resume", "round": prior.get("reply_round", 0) + 1}]}
    else:
        run = None
        st = State(reply_status="no_reply", calendar_checked=False, times_proposed=[], reply_round=0, meeting_status="unscheduled", crm_logged=False,
                   company_id=company_id, contact_id=contact_id, reply_text=reply_text, reply_id=None, outbox=[], trace=[], halted=None, outcome="", free_slots=[])
    if contact_id is not None: st["contact_id"] = contact_id
    if now: st["now"] = now.isoformat() if hasattr(now, "isoformat") else now
    if st.get("contact_id") is None:
        c = db.list_where("contacts", company_id=company_id); st["contact_id"] = c[0]["contact_id"] if c else None
    out = _GRAPH.invoke(st)
    payload = dict(company_id=company_id, reply_id=out.get("reply_id"), state=json.dumps({k: v for k, v in out.items()}, default=str), trace=json.dumps(out["trace"], default=str), outcome=out["outcome"])
    if run: db.update("agent_runs", run["run_id"], **payload); out["run_id"] = run["run_id"]
    else: out["run_id"] = db.insert("agent_runs", **payload)
    return out
