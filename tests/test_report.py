"""The outreach report: week, month and quarter totals, and how each outreach ended. No network, no model."""
import os, sys
from datetime import datetime, timedelta, timezone
os.environ.update(GEMINI_API_KEY="", OPENAI_API_KEY="")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from services import outreach_report as R, gemini_service
def never(*a, **k): raise AssertionError("the report must not call a model")
gemini_service.available, gemini_service.generate_json = (lambda: True), never

now = datetime(2026, 12, 23, 12, tzinfo=timezone.utc)
day = lambda n: now - timedelta(days=n)


def thread(name, ago, replies=(), after=(), run=None):
    msgs = [("Agent", day(ago), "Hello")] + [("Prospect", day(ago), t) for t in replies] + [("Agent", day(ago), t) for t in after]
    return {"subject": f"Hello {name}", "when": day(ago), "messages": msgs, "replies": len(replies), "score": None, "run": run}


rows = R.rows([thread("Alpha", 1, ["Please remove us."], run="2026-12-22 09:00:00"), thread("Beta", 20),
               thread("Gamma", 2, ["The first one works."], ["Wonderful, you're booked for Monday."]), thread("Delta", 100), thread("Echo", 1)],
              ["Alpha", "Beta", "Gamma", "Delta", "Echo"], now)
got = {r["Company"]: r["Status"] for r in rows}
assert got == {"Alpha": "Churned", "Beta": "No response", "Gamma": "Meeting booked", "Delta": "No response", "Echo": "Awaiting reply"}, got
assert next(r for r in rows if r["Company"] == "Alpha")["Run"] == "22 Dec, 14:30" and next(r for r in rows if r["Company"] == "Beta")["Run"] == "not recorded"
act = {r["Company"]: r["Next action"] for r in rows}
assert act["Alpha"].startswith("Stop") and act["Gamma"].startswith("Prepare") and act["Echo"].startswith("Nothing automatic"), act
assert R.next_action("Awaiting reply", [("Agent", day(1), "Hello")], True) == "Follow-up 1 of 3 on 25 Dec"  + "."
assert R.next_action("In conversation", [("Agent", day(2), "x"), ("Prospect", day(1), "sure"), ("Agent", day(1), "Would any of these times work?")], True) == "Wait for a time. Nudge on 24 Dec."
print("ok each outreach ends in the right status, with its run and next action")
weeks, months, quarters = (R.summary(rows, by) for by in ("Week", "Month", "Quarter"))
assert weeks[0]["Week"] == "Week of 21 Dec 2026" and weeks[0]["Companies contacted"] == 3 and weeks[0]["Churned"] == 1, weeks
assert months[0]["Month"] == "Dec 2026" and months[0]["Companies contacted"] == 4 and months[0]["Meetings booked"] == 1, months
assert [q["Quarter"] for q in quarters] == ["Oct–Dec 2026", "Jul–Sep 2026"], quarters
print("ok weekly, monthly and quarterly totals")
g = {k: sorted(r["Company"] for r in v) for k, v in R.lists(rows).items()}
assert g == {"Meeting booked": ["Gamma"], "Pending reply": ["Beta", "Delta", "Echo"], "Do not contact": ["Alpha"]}, g
again = rows + [dict(rows[0], Company="Alpha", Status="Awaiting reply", when=now)]
assert [r["Company"] for r in R.lists(again)["Do not contact"]] == ["Alpha"]
print("ok booked, pending and do-not-contact lists; a refusal stays")
print("REPORT CHECKS PASSED")

# repeated test runs with one company: only the newest conversation is shown
from datetime import datetime as _dt, timedelta as _td, timezone as _tz
from services import history as _H
_t = _dt(2026, 12, 20, tzinfo=_tz.utc)
_conv = lambda day, text: {"subject": "Compliance for Acme", "messages": [("Agent", _t + _td(days=day), text)]}
_got = _H.latest([_conv(0, "old"), _conv(2, "new"), _conv(1, "middle")], ["Acme"])
assert [c["messages"][0][2] for c in _got] == ["new"], _got
print("ok repeated runs do not stack duplicate conversations")

# a company emailed in an earlier run counts as contacted
import time as _time
_H._cache.update(at=_time.time(), busy=False, convs=[{"subject": "Compliance for Geordie", "messages": [("Agent", _t, "Hi")]}])
assert "geordie" in _H.contacted(), _H.contacted()
_H._cache.update(convs=[])
print("ok companies emailed in earlier runs are known as contacted")
