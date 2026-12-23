"""The live run scores every company before it looks for anyone or writes anything."""
import os, sys, tempfile
os.environ["SPRINTO_DB_PATH"] = os.path.join(tempfile.mkdtemp(), "r.db")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from database import db
from services import runner
db.init_db()
ORDER = []
SCORES = {"a": 50, "b": 80, "c": 10}
runner.research_agent.research_company = lambda u, **kw: (ORDER.append("research"), {"company_id": db.insert("companies", name=u, website=f"https://{u}.io")})[1]
runner.qa.qualify_company = lambda cid: (ORDER.append("score"), {"decision": runner.qa.FIT, "score": SCORES[db.get("companies", cid)["name"]], "hard_disqualified": False})[1]
runner.contact_agent.find_contacts = lambda cid, demo_mode: (ORDER.append("contact " + db.get("companies", cid)["name"]), {})[1]
runner.outreach_agent.generate_email = lambda cid, ct: ORDER.append("draft")
runner.start(["a", "b", "c"], wait=True)
first_contact = next(i for i, x in enumerate(ORDER) if x.startswith("contact"))
assert ORDER[:first_contact].count("score") == 3, ORDER
assert [x for x in ORDER if x.startswith("contact")] == ["contact b", "contact a"], ORDER
assert not runner.STATE["running"] and runner.STATE["phase"] == ""
said = [r["text"] for r in db.list_where("activity")]
assert "Reading a" in said and "Looking up a decision-maker at b" in said and "Writing the email for b" in said, said
print("ok all scored first, then contacts and drafts, best first, each step logged")

ran = []
runner.research_agent.research_company = lambda u, **kw: ran.append(u)
runner.start(["", "   "], wait=True)
assert sorted(ran) == sorted(runner.TARGETS), ran
print("ok an empty list falls back to the normal websites")

for t in ("activity", "companies", "emails"):
    with db.get_conn() as c: c.execute(f"delete from {t}")
kept = db.insert("companies", name="a", website="https://a.io")
who = db.insert("contacts", company_id=kept, name="n", email="n@a.io")
db.insert("emails", company_id=kept, contact_id=who, subject="s", body="b")
ORDER.clear()
runner.research_agent.research_company = lambda u, **kw: {"company_id": kept}
runner.start(["a"], wait=True)
assert not [x for x in ORDER if x.startswith("contact") or x == "draft"], ORDER
print("ok a repeat run does not write a second first email")


# Stop run: nothing further is read, and what exists is kept
from services import runner as _R
_R.STATE.update(running=True, stop=False)
assert _R.stop() and not _R.stop()
assert _R.score("example.com") is None and _R.draft(1) is None
_R.STATE.update(running=False, stop=False)
assert not _R.stop()
print("ok a stopped run reads nothing more")

# a run stopped before reading anything reports nothing researched
_score, _R.score = _R.score, lambda url: _R.stop() and None
_R.start(["a.com"], wait=True)
_R.score = _score
assert _R.STATE["last"]["stopped"] and _R.STATE["last"]["researched"] == 0 and _R.STATE["last"]["dropped"] == 0, _R.STATE["last"]
print("ok a stopped run counts only what it read")
