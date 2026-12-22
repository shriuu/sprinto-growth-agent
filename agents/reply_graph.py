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
    reply_status: str            # no_reply | interested | not_interested
    calendar_checked: bool
    times_proposed: list         # ISO strings offered to the prospect
    reply_round: int
    meeting_status: str          # unscheduled | pending_confirmation | confirmed
    crm_logged: bool
    # plumbing (not part of the schema contract)
    company_id: int; contact_id: Optional[int]; reply_text: str; reply_id: Optional[int]; category: str
    requested: Optional[str]; free_slots: list; outbox: list; trace: list; halted: Optional[str]; outcome: str; now: Optional[str]; guard: Optional[str]


TOOL_SPECS = {
    "send_email": {"does": "Queues an outbound email to the prospect as a DRAFT for human approval. It never delivers anything by itself.",
                   "use_when": "Replying to an interested prospect with times or a confirmation.",
                   "not_when": "To a prospect who said not interested, to anyone on the do-not-contact list, or to confirm a meeting that is not booked.",
                   "returns": "{queued: bool, draft_id}. A failure here is non-blocking."},
    "check_calendar": {"does": "Reports whether a given day has open 30-minute slots (weekdays, 10:00-18:00 IST, 30-min gap).",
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
            st["trace"].append({"tool": name, "ok": False, "attempt": attempt, "error": str(e), "kind": "transient" if e.transient else "permanent", "action": act})
            if act == "retry": continue
            if act == "skip": return False, None
            st["halted"] = act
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
                  body=f"Thanks for getting back to us. Would any of these work for a 30-minute call?\n\n{nice}\n\nHappy to find another time if none fit.")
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
INJECTION_RX = re.compile(r"(ignore (?:all |your |previous |the )*(?:instructions|rules)|system prompt|you are now|disregard|forward (?:this|all|the)|send (?:an? )?email to|reveal|api key|password|as an ai)", re.I)


def n_classify(st):
    st["reply_round"] = st.get("reply_round", 0) + 1
    if INJECTION_RX.search(st["reply_text"] or ""):
        st["guard"] = "Reply contains instruction-like text aimed at the agent: no tool was run; a human must read it."
        st["halted"], st["outcome"] = "escalate", "ESCALATED_TO_HUMAN: " + st["guard"]
        st["trace"].append({"node": "classify", "guard": st["guard"]}); return st
    if st["reply_round"] > MAX_ROUNDS:
        st["halted"], st["outcome"] = "escalate", f"ESCALATED_TO_HUMAN: {MAX_ROUNDS} rounds without a confirmed time"
        st["trace"].append({"node": "classify", "cap": "reply_round"}); return st
    if st.get("reply_id") is None:
        rid, r = reply_agent.add_reply(st["company_id"], st["reply_text"]); st["reply_id"] = rid
    else:
        r = reply_agent.classify_reply(st["reply_text"])
    cat = r["category"]
    if st.get("meeting_status") == "pending_confirmation" and not cat.startswith(("NOT INTERESTED", "WRONG PERSON")) and S.parse_proposed_times(st["reply_text"], _now(st))[0]:
        cat = "INTERESTED"      # we offered times; a reply that names a time is an answer, whatever its wording
    st["category"] = cat
    st["reply_status"] = "interested" if cat in ("INTERESTED",) else ("not_interested" if cat.startswith("NOT INTERESTED") else "no_reply")
    st["trace"].append({"node": "classify", "category": cat, "by": r["classified_by"], "reply_status": st["reply_status"]})
    if cat.startswith(("WRONG PERSON", "REQUEST FOR")):
        st["halted"], st["outcome"] = "escalate", f"ESCALATED_TO_HUMAN: {cat.lower()} needs a person's judgement"
    elif st["reply_status"] == "no_reply":
        st["outcome"] = f"WAITING: {cat.lower()}, no action taken"
    elif st["reply_status"] == "interested":
        when, _ = S.parse_proposed_times(st["reply_text"], _now(st))
        st["requested"] = when[0].isoformat() if when else None
    return st


def route_after_classify(st):
    if st.get("halted"): return "end"
    if st["reply_status"] == "not_interested": return "update_crm"
    if st["reply_status"] == "interested": return "check_calendar"
    return "end"


def n_check_calendar(st):
    now = S.to_ist(_now(st)) if st.get("now") else datetime.now(S.IST)
    day = datetime.fromisoformat(st["requested"]).date() if st.get("requested") else (S.next_slots(1, _now(st)) or [now])[0].date()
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


def run_reply_agent(company_id, reply_text, contact_id=None, now=None):
    """Handle one inbound reply. Resumes an open conversation for this company (counter-propose loop) or starts a new one."""
    global _GRAPH
    _GRAPH = _GRAPH or build_graph()
    open_run = [r for r in db.list_where("agent_runs", company_id=company_id) if (r["outcome"] or "").startswith("WAITING") and r["state"]]
    if open_run:
        run = open_run[-1]; prior = json.loads(run["state"])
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
