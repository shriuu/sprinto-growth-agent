"""Session 3 checks: correction records, retrieval + score floor, disagreement score, fixed rules, safe Gmail delivery. Offline."""
import os, sys, tempfile, json, base64, email
os.environ.update(SPRINTO_DB_PATH=os.path.join(tempfile.mkdtemp(), "fb.db"), GEMINI_API_KEY="", HUNTER_API_KEY="", GMAIL_TEST_INBOX="test.inbox@example.com", GMAIL_LIVE_SEND="false")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from database import db
from agents import feedback_agent as F, outreach_agent as O
from services import gmail_service as G
db.init_db()


def mk(name, site, desc, stage="Series B"):
    cid = db.insert("companies", name=name, website=site, description=desc, funding_stage=stage, research_status="OK", qualification_status="ICP FIT")
    db.insert("evidence", company_id=cid, parameter="compliance_in_progress", evidence_text="We are preparing for SOC 2 Type II", source_url=site + "/security", source_type="security", confidence=0.9)
    ct = db.insert("contacts", company_id=cid, name="Priya Nair", designation="Head of Security", email=f"priya@{site.split('//')[1]}", role_rank=1)
    return cid, ct


print("[1] Three outcomes score 0 / share changed / 100")
c1, t1 = mk("FinEdge", "https://finedge.io", "fintech payments platform for banks")
e1 = O.generate_email(c1, t1); O.approve_email(e1["email_id"])
r = db.list_where("corrections", email_id=e1["email_id"])[0]; assert r["decision"] == "APPROVED_UNTOUCHED" and r["disagreement"] == 0
c2, t2 = mk("PayLoop", "https://payloop.io", "fintech payments and lending software for banks")
e2 = O.generate_email(c2, t2)
short = "Hi Priya,\n\nSaw you are prepping for SOC 2. Worth 15 minutes?"
O.save_email_edit(e2["email_id"], e2["subject"], short, why="generic value prop swapped for a timed audit-prep hook")
r = db.list_where("corrections", email_id=e2["email_id"])[0]
assert r["decision"] == "EDITED" and 30 < r["change_pct"] <= 100 and r["disagreement"] == r["change_pct"] and r["why"]
assert r["generated_body"] == e2["original_body"] and r["final_body"] == short and r["segment"] == "fintech" and r["stage"] == "Series B" and r["trigger_signal"] == "compliance_in_progress"
O.approve_email(e2["email_id"]); assert db.list_where("corrections", email_id=e2["email_id"])[0]["decision"] == "EDITED", "approving an edited draft keeps the correction"
c3, t3 = mk("MedFlow", "https://medflow.io", "healthcare clinic software for hospitals")
e3 = O.generate_email(c3, t3); O.reject_email(e3["email_id"], "wrong angle")
r = db.list_where("corrections", email_id=e3["email_id"])[0]; assert r["decision"] == "REJECTED" and r["disagreement"] == 100
O.save_email_edit(e2["email_id"], e2["subject"], short, why="x")   # re-save must not duplicate
assert len(db.list_where("corrections", email_id=e2["email_id"])) == 1

print("[2] Retrieval: segment filter, hybrid score, floor, never the company itself, only real corrections")
c4, t4 = mk("LendKit", "https://lendkit.io", "fintech lending software for banks and payments")
hits = F.retrieve(c4, t4)
assert hits and hits[0]["email_id"] == e2["email_id"], [h["email_id"] for h in hits]       # same segment (fintech), a real edit
assert all(h["decision"] in ("EDITED", "REJECTED") for h in hits) and e1["email_id"] not in [h["email_id"] for h in hits]   # untouched approvals are not corrections
assert all(h["score"] >= F.SCORE_FLOOR and 0 <= h["keyword"] <= 1 for h in hits) and len(hits) <= 5
assert F.retrieve(c2, t2) == [] or all(h["company_id"] != c2 for h in F.retrieve(c2, t2))
c5, t5 = mk("ZzzCo", "https://zzzco.io", "quantum pottery", stage="Seed")
db.update("contacts", t5, designation="Receptionist")
assert F.retrieve(c5, t5, floor=0.99) == [], "nothing below the floor is passed to the drafter"
ex = F.examples_for_prompt(hits); assert "System drafted" in ex and "Human sent instead" in ex and "prepping for SOC 2" in ex
e4 = O.generate_email(c4, t4); assert json.loads(e4["retrieved_corrections"])[0]["correction_id"] == hits[0]["correction_id"]

print("[3] Disagreement score: hidden below N, shown after, flagged above the level, three reads of the gap")
rep = F.disagreement_report()
assert rep["overall"]["score"] is None and rep["overall"]["n"] == 3 and all(t["disagreement"] is None for t in rep["table"])
for i in range(3):
    cx, tx = mk(f"Fin{i}", f"https://fin{i}.io", "fintech payments banks"); ex_ = O.generate_email(cx, tx); O.reject_email(ex_["email_id"])
rep = F.disagreement_report()
o = rep["overall"]; assert o["n"] == 6 and o["score"] is not None and o["rejection_rate"] == round(100 * 4 / 6, 1) and o["edit_frequency"] > 0
assert any(t["status"].startswith("⚠") for t in rep["table"] if t["disagreement"] is not None)

print("[4] Fixed rule: never email an existing customer (code, not learning)")
c6, t6 = mk("Acme Customer", "https://www.acmecustomer.com", "fintech")
O.add_do_not_contact("acmecustomer.com", "existing customer")
for fn in (lambda: O.generate_email(c6, t6),):
    try: fn(); raise SystemExit("FAIL: generated for a customer")
    except O.RuleViolation: pass
e6 = db.insert("emails", company_id=c6, contact_id=t6, subject="s", body="b", original_subject="s", original_body="b")
try: O.approve_email(e6); raise SystemExit("FAIL: approved for a customer")
except O.RuleViolation: pass

print("[5] Gmail: approved only, always rerouted to the TEST inbox")
class Fake:
    sent = []
    def users(self): return self
    def messages(self): return self
    def send(self, userId, body): Fake.sent.append(body); return self
    def execute(self): return {"id": "msg123"}
try: G.send_approved(e3["email_id"], svc=Fake()); raise SystemExit("FAIL: sent a rejected draft")
except PermissionError: pass
try: G.send_approved(e2["email_id"], svc=Fake()); raise SystemExit("FAIL: sent an unapproved (re-edited) draft")
except PermissionError: pass
O.approve_email(e2["email_id"])
out = G.send_approved(e2["email_id"], svc=Fake())
msg = email.message_from_bytes(base64.urlsafe_b64decode(Fake.sent[-1]["raw"]))
assert out["sent_to"] == "test.inbox@example.com" and msg["To"] == "test.inbox@example.com" and "priya@payloop.io" not in msg.as_string().split("\n\n")[0].replace("intended for priya@payloop.io", "")
assert "[TEST" in msg["Subject"] and db.get("emails", e2["email_id"])["sent_status"] == "SENT_TEST_INBOX" and out["live"] is False
assert db.get("companies", c2)["prospect_status"] != "CONTACTED", "a test send is not outreach"
print("\nSESSION 3 CHECKS PASSED")
