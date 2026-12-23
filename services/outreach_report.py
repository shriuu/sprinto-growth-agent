"""Who was contacted, when, in which run, and how it ended. Read from the agent's Gmail, so a new run or a restart loses nothing."""
import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from agents import reply_agent
from services import history
from services.followups import NO_REPLY_DAYS, NUDGE_DAYS

IST = ZoneInfo("Asia/Kolkata")
HINDI_NO = re.compile(r"nahi+n? chahiye|interest(?:ed)? nahi|mat bhej|नहीं चाहिए|मत भेज|दिलचस्पी नहीं", re.I)
QUIET_AFTER = 7            # days without any answer before an outreach counts as gone quiet


def status(messages, now):
    """Meeting booked / Churned (they said no) / In conversation / No response (quiet) / Awaiting reply."""
    booked = churned = replied = False
    for who, _, text in messages:
        if who == "Agent":
            low = text.lower().replace("\u2019", "'")
            if "you're booked" in low or "meet.google.com" in low or "calendar.google.com" in low: booked, churned = True, False
            elif "cancelled our call" in low: booked = False
        else:
            replied = True
            intent = reply_agent.classify_reply(text, use_model=False)["intent"]      # rules only: this redraws often, and must cost nothing
            if HINDI_NO.search(text): intent = "rejected"
            if intent in ("not_interested", "rejected"): churned, booked = True, False
            elif intent in ("interested", "question"): churned = False
    if booked: return "Meeting booked"
    if churned: return "Churned"
    if replied: return "In conversation"
    return "No response" if now - messages[-1][1] > timedelta(days=QUIET_AFTER) else "Awaiting reply"


def next_action(state, messages, live):
    """What the agent does next. It only acts on conversations held in the current run (live)."""
    if state == "Churned": return "Stop. No more emails."
    if state == "Meeting booked": return "Prepare for the call. Reschedule or cancel if they ask."
    if not live: return "Nothing automatic: from an earlier run. A person follows up."
    who, at, text = messages[-1]
    if who == "Prospect": return "Read their reply and answer."
    day = lambda d: d.astimezone(IST).strftime("%d %b")
    if any(w == "Prospect" for w, _, _ in messages):
        if "times work" in text: return f"Wait for a time. Nudge on {day(at + timedelta(days=NUDGE_DAYS[0]))}."
        return "Wait for their reply."
    done = len(messages) - 1
    if done >= len(NO_REPLY_DAYS): return "Close as no response."
    return f"Follow-up {done + 1} of {len(NO_REPLY_DAYS)} on {day(messages[0][1] + timedelta(days=NO_REPLY_DAYS[done]))}."


def run_label(stamp):
    try: return datetime.fromisoformat(stamp).replace(tzinfo=timezone.utc).astimezone(IST).strftime("%d %b, %H:%M")
    except (TypeError, ValueError): return "not recorded"


def rows(threads, names, now=None, current=frozenset()):
    """One row per outreach: a first email and everything that followed it."""
    now = now or datetime.now(timezone.utc)
    def one(c):
        state = status(c["messages"], now)
        return state, next_action(state, c["messages"], bool(c.get("ids", set()) & set(current)))

    out = [{"Company": history.company_of(c, names), "when": c["when"].astimezone(IST), "Run": run_label(c.get("run")), "Emails": len(c["messages"]),
            "Replies": c["replies"], "Status": state, "Next action": action, "Disagreement": c["score"] or "not recorded"} for c in threads for state, action in [one(c)]]
    return sorted(out, key=lambda r: r["when"], reverse=True)


def lists(all_rows):
    """Each company on one list, by where it stands now. A refusal is permanent: a later email does not undo it."""
    latest, out = {}, {"Meeting booked": [], "Pending reply": [], "Do not contact": []}
    refused = {r["Company"] for r in all_rows if r["Status"] == "Churned"}
    for r in sorted(all_rows, key=lambda r: r["when"], reverse=True): latest.setdefault(r["Company"], r)
    for name, r in latest.items():
        if name in refused: out["Do not contact"].append(next(x for x in all_rows if x["Company"] == name and x["Status"] == "Churned"))
        elif r["Status"] == "Meeting booked": out["Meeting booked"].append(r)
        else: out["Pending reply"].append(r)
    return out


def period(when, by):
    if by == "Week": return (when - timedelta(days=when.weekday())).date(), f"Week of {(when - timedelta(days=when.weekday())):%d %b %Y}"
    if by == "Month": return (when.year, when.month), f"{when:%b %Y}"
    q = (when.month - 1) // 3
    return (when.year, q), f"{('Jan–Mar', 'Apr–Jun', 'Jul–Sep', 'Oct–Dec')[q]} {when.year}"


def summary(all_rows, by):
    """One line per week, month or calendar quarter, newest first. A company counts once per period."""
    groups = {}
    for r in all_rows:
        key, label = period(r["when"], by)
        groups.setdefault(key, (label, []))[1].append(r)
    count = lambda rs, s: len({r["Company"] for r in rs if r["Status"] == s})
    return [{by: label, "Companies contacted": len({r["Company"] for r in rs}), "Outreach emails": len(rs),
             "Replied": len({r["Company"] for r in rs if r["Replies"]}), "Meetings booked": count(rs, "Meeting booked"),
             "Churned": count(rs, "Churned"), "No response": count(rs, "No response")} for _, (label, rs) in sorted(groups.items(), reverse=True)]
