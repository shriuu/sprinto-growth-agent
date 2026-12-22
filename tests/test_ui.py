"""Smoke test: every Streamlit page renders (empty DB, then with seeded data). Uses a temp DB."""
import os, sys, tempfile
os.environ.update(GMAIL_ADDRESS="", GMAIL_APP_PASSWORD="")
os.environ["SPRINTO_DB_PATH"] = os.path.join(tempfile.mkdtemp(), "ui.db")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from streamlit.testing.v1 import AppTest
from database import db
PAGES = ["Live demo", "Executive Dashboard", "Company Intelligence", "Contact Discovery", "Outreach Studio", "Reply Management", "Meeting Management", "Learning Memory"]


def run_all(label):
    at = AppTest.from_file(os.path.join(ROOT, "app.py"), default_timeout=30).run()
    assert not at.exception, at.exception
    for p in PAGES:
        at.sidebar.radio[0].set_value(p).run()
        assert not at.exception, (label, p, at.exception)
    print("ok", label)
    return at


run_all("empty DB")
from agents import outreach_agent as O, reply_agent as R, scheduling_agent as S, learning_agent as L
cid = db.insert("companies", name="Demo", website="https://demo.test", research_status="OK", qualification_status="ICP FIT", qualification_score=80,
                qualification_reason="x", qualification_detail='{"dimensions": [], "missing": []}', prospect_status="NEW")
db.insert("evidence", company_id=cid, parameter="b2b_saas", evidence_text="B2B SaaS", source_url="https://demo.test", source_type="home", confidence=0.7)
ct = db.insert("contacts", company_id=cid, name="[SIMULATED] Demo", designation="CEO", email="a@example.invalid", role_rank=6, is_simulated=1)
e = O.generate_email(cid, ct); O.save_email_edit(e["email_id"], e["subject"], "Short."); R.add_reply(cid, "Interested, let's talk tomorrow at 3pm", e["email_id"])
S.create_meeting(cid, ct, S.next_slots(1)[0])
at = run_all("seeded DB")

# button interactions: approve flow on Outreach Studio
at.sidebar.radio[0].set_value("Outreach Studio").run()
[b for b in at.button if b.label == "Approve"][0].click().run()
assert not at.exception and db.get("emails", e["email_id"])["approval_status"] == "APPROVED"
print("ok approve button")

# every button in the sidebar / start page must run without exceptions (regression: shadowed `time` import)
at.sidebar.radio[0].set_value("Start here").run()
[b for b in at.sidebar.button if b.label == "Check connections"][0].click().run()
assert not at.exception, at.exception
print("ok check connections:", at.session_state["health"])
at.sidebar.radio[0].set_value("Meeting Management").run(); assert not at.exception, at.exception
print("ok meeting page uses dtime")

# Session 2-4 surfaces: reply agent run, agent panel, corrections + disagreement section, retrieval display, research trace
at.sidebar.radio[0].set_value("Reply Management").run()
at.text_area[0].set_value("Interested, can we set up a call?").run()
[b for b in at.button if b.label == "Run reply agent"][0].click().run()
assert not at.exception, at.exception
assert db.list_where("agent_runs"), "agent run stored"
assert any(m.label == "reply_status" for m in at.metric), "agent state panel shows the six fields"
print("ok reply agent run + state panel")
at.sidebar.radio[0].set_value("Learning Memory").run(); assert not at.exception, at.exception
assert any("Disagreement" in m.label for m in at.metric)
print("ok learning memory: disagreement section")
db.update("companies", cid, research_trace='["Fetched homepage", "Stopped after 1 extra fetch(es)"]', researched_at="2026-12-21T10:00:00")
for p in ("Company Intelligence", "Outreach Studio", "Contact Discovery"):
    at.sidebar.radio[0].set_value(p).run(); assert not at.exception, (p, at.exception)
print("ok trace + retrieval panels")
