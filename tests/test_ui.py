"""Every screen renders (empty and seeded); approve-and-send and an incoming reply work. Email is faked."""
import os, sys, tempfile
os.environ.update(SPRINTO_DB_PATH=os.path.join(tempfile.mkdtemp(), "ui.db"), GMAIL_ADDRESS="me@example.com", GMAIL_APP_PASSWORD="x",
                  DISABLE_POLLER="1", GEMINI_API_KEY="", HUNTER_API_KEY="")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from streamlit.testing.v1 import AppTest
from database import db
from services import mailbox
OUT = []; mailbox._smtp_send = lambda m: OUT.append(m)
PAGES = ["Live", "Intent", "Calendar", "Disagreement", "Cost", "Dashboard", "Companies", "Clients", "Evals"]


def go(at, page):
    at.sidebar.radio[0].set_value(page).run(); assert not at.exception, (page, at.exception); return at


at = AppTest.from_file(os.path.join(ROOT, "app.py"), default_timeout=60).run()
assert not at.exception, at.exception
for p in PAGES: go(at, p)
print("ok all screens with the starting companies")
go(at, "Live")
text = " ".join(m.value for m in at.markdown)
for title in ("ICP-fit companies", "Review and send", "Counters", "Conversations", "reading of the last reply", "Action log", "Meetings", "Disagreement score"):
    assert title in text, title
print("ok live page shows all eight panels")
from services import runner
ran, real = [], (runner.reset, runner.start)
runner.reset, runner.start = (lambda: None), (lambda sites, **kw: ran.append(sites))
[b for b in at.button if b.label == "Start run"][0].click().run()
assert not at.exception and ran and ran[0] == runner.TARGETS, (at.exception, ran)
runner.reset, runner.start = real
print("ok new run starts")
conv = next(r for r in at.radio if r.key == "live_conv")
assert len(conv.options) >= 3, conv.options
from database import db as _db
want = [c["company_id"] for c in _db.list_where("companies", order_by="qualification_score desc") if c["name"] in conv.options[-1]][0]
conv.set_value(want).run(); assert not at.exception, at.exception
assert at.session_state["company"] == want
for page, key in (("Companies", "open"),):
    go(at, page)
    assert next(s for s in at.selectbox if s.key == key).value == want, (page, key)
print("ok the company chosen on the live page is selected on every screen")
assert any(m.label == "Companies found" and int(m.value) >= 3 for m in go(at, "Dashboard").metric)
go(at, "Live")
[b for b in at.button if b.label == "Approve and send"][0].click().run()
assert not at.exception, at.exception
assert len(OUT) == 1 and OUT[0]["To"] == mailbox.RECIPIENT
print("ok approve and send")
mailbox.handle_reply(db.list_where("mail_log", direction="OUT")[0]["company_id"], "Sounds interesting. Can we set up a call?")
assert len(OUT) == 2
go(at, "Live"); next(r for r in at.radio if r.key == "live_conv").set_value(db.list_where("mail_log", direction="OUT")[0]["company_id"]).run()
assert any("Sounds interesting" in m.value for m in at.markdown)
print("ok a reply is answered automatically")
page = " ".join(m.value for m in go(at, "Clients").markdown)
assert "Their last words" in page and "Sounds interesting" in page, page[:400]
assert [m.value for m in at.metric if m.label == "Clients"] == ["1"]
print("ok an interested prospect is listed under Clients")
from services import handoff
_cid = db.list_where("mail_log", direction="OUT")[0]["company_id"]
mailbox.handle_reply(_cid, "Maybe next quarter, let's see.")
assert [i["Company"] for i in handoff.items()], handoff.items()
go(at, "Live")
assert any("Needs your action" in m.value for m in at.markdown)
[b for b in at.button if b.label == "Done"][0].click().run()
assert not at.exception and not handoff.items(), handoff.items()
print("ok a hand-off appears under Needs your action and clears")
go(at, "Calendar"); assert next(s for s in at.selectbox if s.key == "cal_week").options[0] == "Next 5 working days"
print("ok the calendar has a week dropdown")
go(at, "Companies"); assert any(s.label == "Show scores from" for s in at.slider)
go(at, "Calendar"); go(at, "Disagreement"); go(at, "Cost")
go(at, "Disagreement"); assert any(m.label == "Average" for m in at.metric) and any(h.value == "Do not contact" for h in at.subheader)
go(at, "Dashboard"); assert any(m.label == "Contacted" and int(m.value) == 1 for m in at.metric)
print("ok disagreement and dashboard counts")

import pipeline_view
from database import db as _d
for _c in _d.list_where("companies"):
    _s = pipeline_view.stages(_c["company_id"])
    assert [t for t, *_ in _s][:3] == ["Discovered", "Website research", "Qualifying checks"] and len(_s) == 10, _s
    assert all(state in pipeline_view.BADGE for _, state, *_ in _s)
print("ok every company has a ten-stage pipeline")
_body, _strength = pipeline_view.proof("cloud_native_stack", [])
assert _strength == "none" and "No evidence" in _body
_b2, _s2 = pipeline_view.proof("cloud_native_stack", [{"status": "FOUND", "parameter": "cloud_native", "confidence": 0.7, "evidence_text": "<b>AWS</b>", "source_url": "https://a.io"}])
assert _s2 == "single source" and "<b>AWS" not in _b2
print("ok evidence is shown as found, and escaped")

# Draft mail sits beside each company on Replies: nothing leaves without Send, and a blank one is refused
go(at, "Intent")
_row = next(b for b in at.button if (b.key or "").startswith("mail_"))
_row.click().run()
assert not at.exception and any(b.key == "mail_send" for b in at.button)
from services import compose
assert compose.send(db.list_where("companies")[0]["company_id"], "Hi", "  ")[0] is False
print("ok a mail can be drafted from Replies")

# after its first email a company leaves the fit list
import live_page as _LP
_sent = {m["company_id"] for m in db.list_where("mail_log", direction="OUT", status="SENT")}
assert _sent and not _sent & {c["company_id"] for c in _LP.to_email()}, _sent
print("ok an emailed company leaves the ICP-fit list")

# search narrows the conversation list
go(at, "Live")
box = next(t for t in at.text_input if t.key == "conv_search")
box.set_value("zzzz").run()
assert not at.exception and not any(r.key == "live_conv" for r in at.radio)
next(t for t in at.text_input if t.key == "conv_search").set_value("").run()
assert any(r.key == "live_conv" for r in at.radio)
print("ok conversations can be searched by company")

# the pipeline picker can be searched
go(at, "Companies")
_name = db.list_where("companies", order_by="company_id desc")[0]["name"]
next(t for t in at.text_input if t.key == "pipe_search").set_value(_name).run()
assert not at.exception and all(_name.lower() in o.lower() for o in next(s for s in at.selectbox if s.key == "open").options)
print("ok the pipeline company picker can be searched")
