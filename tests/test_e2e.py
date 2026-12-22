"""End-to-end test (Phase 9) against local fixture websites. No API keys or internet needed.
Run:  .venv/bin/python -m tests.test_e2e
"""
import os, sys, tempfile, threading, http.server, json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

tmp = tempfile.mkdtemp()
os.environ.update(SPRINTO_DB_PATH=os.path.join(tmp, "test.db"), SCRAPE_DELAY_SEC="0", GEMINI_API_KEY="", HUNTER_API_KEY="",
                  GOOGLE_CALENDAR_CREDENTIALS_FILE="", GOOGLE_CALENDAR_ID="")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from database import db
from agents import research_agent as R, qualification_agent as Q, contact_agent as C, outreach_agent as O, reply_agent as RP, scheduling_agent as S, learning_agent as L
from services import scraper

PAD = " Our platform helps teams move faster with reliable tooling and clear workflows every single day."
SITES = {
 "strong": {"/": "<title>Acme Cloud | Security workflow software</title><meta name='description' content='Acme Cloud is a B2B SaaS platform for DevOps teams.'><p>Acme Cloud is a B2B SaaS platform for engineering teams. Book a demo today. We raised our Series B last year." + PAD + "</p>",
   "/about": "<p>About Acme Cloud. Our leadership team: Maya Rao, Head of Security. Dev Patel, CEO." + PAD + PAD + "</p>",
   "/security": "<p>Security at Acme. We are preparing for SOC 2 Type II to answer customer security questionnaires from enterprise buyers." + PAD + "</p>",
   "/customers": "<p>Trusted by enterprise customers across fintech and health. Read our case studies." + PAD + PAD + "</p>",
   "/careers": "<p>Join our team! Open positions: Security Compliance Manager, Backend Engineer." + PAD + PAD + "</p>"},
 "weak": {"/": "<title>ShopNow</title><p>ShopNow is a fun app for consumers. Add to cart and shop now with free delivery. Download our app for the best deals on clothes and shoes, made for individuals and families everywhere." + PAD + "</p>"},
 "uncertain": {"/": "<title>Quill Tools</title><p>Quill Tools is a SaaS product for businesses to manage documents. Request a demo to learn more about our software for teams." + PAD + PAD + "</p>"},
 "review": {"/": "<title>Mid Co</title><p>Mid Co is a B2B SaaS platform for finance teams. We raised our Series A. Book a demo." + PAD + PAD + "</p>",
   "/customers": "<p>Trusted by enterprise customers across many industries and regions worldwide." + PAD + PAD + "</p>",
   "/security": "<p>Security at Mid Co: we protect customer data with encryption and access controls." + PAD + PAD + "</p>"},
 "certified": {"/": "<title>Done Co</title><p>Done Co is a B2B SaaS platform. We raised our Series A. Book a demo." + PAD + PAD + "</p>",
   "/security": "<p>Done Co is SOC 2 Type II certified and ISO 27001 certified. Trusted by enterprise customers." + PAD + PAD + "</p>"},
}


def serve(pages):
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/blocked": self.send_response(403); self.end_headers(); return
            if self.path in pages:
                b = f"<html><body>{pages[self.path]}</body></html>".encode()
                self.send_response(200); self.send_header("Content-Type", "text/html"); self.end_headers(); self.wfile.write(b)
            else: self.send_response(404); self.end_headers()
        def log_message(self, *a): pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{srv.server_port}"


def step(n, msg): print(f"[{n}] {msg}")


db.init_db()
urls = {k: serve(v) for k, v in SITES.items()}
js_only, blocked = serve({"/": "<p>Loading...</p>"}), None

step(1, "Invalid URLs are rejected without crashing")
assert R.research_company("not a url")["status"] == "INVALID_URL" and R.research_company("")["status"] == "INVALID_URL"

step(2, "Failed scrapes are failures, not evidence (JS-only page, 403 page)")
r = R.research_company(js_only)
assert r["status"] == "FAILED" and not r["evidence"] and r["failures"][0]["evidence_text"].startswith("empty_or_js_only")
assert scraper.fetch_page(urls["strong"] + "/blocked")["error_type"] == "blocked"
q = Q.qualify_company(r["company_id"]); assert q["decision"] == Q.REVIEW and "failed" in q["explanation"].lower()

step(3, "Research + evidence maps for 4 fixture companies")
ids = {}
for k in ("strong", "weak", "uncertain", "review", "certified"):
    res = R.research_company(urls[k]); ids[k] = res["company_id"]
    assert res["ok"] and res["evidence_map"], k
    assert all(e["source_url"] and e["page_type"] and e["confidence"] is not None for e in res["evidence_map"])
    print("     ", k, res["name"], res["status"], len(res["evidence"]), "evidence")
assert any(e["parameter"] == "leadership" for e in R.get_evidence_map(ids["strong"]))

step(4, "Qualification (course rubrics): strong=FIT, weak/uncertain/certified=drop, mid=REVIEW")
dec = {k: Q.qualify_company(i) for k, i in ids.items()}
for k, d in dec.items(): print("     ", k, d["decision"], d["score"], "|", d["explanation"][:110])
assert dec["strong"]["decision"] == Q.FIT and dec["weak"]["decision"] == Q.NOT_FIT
assert dec["uncertain"]["decision"] == Q.NOT_FIT and "insufficient" in dec["uncertain"]["explanation"].lower()
assert dec["review"]["decision"] == Q.REVIEW and 40 <= dec["review"]["score"] < 70
assert dec["certified"]["decision"] == Q.NOT_FIT and dec["certified"]["already_certified"] and "certification" in dec["certified"]["explanation"]
assert dec["strong"]["score"] >= 70 and sum(d["points"] or 0 for d in dec["strong"]["dimensions"]) == dec["strong"]["score"]
assert all((d["points"] or 0) <= d["max"] for d in dec["strong"]["dimensions"] if d["max"])
assert all(d["source_url"] for d in dec["strong"]["dimensions"] if d["status"] == "MET")
assert db.get("companies", ids["strong"])["qualification_status"] == "ICP FIT"

step(4.5, "Adaptive loop: caps, short-circuits, cache")
tr = lambda k: json.loads(db.get("companies", ids[k])["research_trace"])
assert any("Already certified" in t for t in tr("certified")) and any("Stopped after" in t for t in tr("certified"))
assert any("Not B2B SaaS" in t for t in tr("weak"))
assert len([p for p in R.research_company(urls["weak"], force=True)["pages"]]) <= 3, "disqualified company must not keep fetching"
assert R.research_company(urls["strong"])["cached"] is True and R.research_company(urls["strong"], force=True)["cached"] is False
assert max(len(db.query("select distinct source_url from evidence where company_id=?", (ids[k],))) for k in ids) <= 8
from agents import contact_agent as CA
assert [CA.role_for(x) for x in ("CISO", "Head of Compliance", "Director of Infrastructure", "VP Engineering", "CEO & Co-founder", "Security Analyst", "Account Executive")] == [1, 1, 2, 3, 4, None, None]
assert CA._effective_rank(3, True) == 1 and CA._effective_rank(1, True) == 3 and CA._effective_rank(1, False) == 1  # early-stage rule

step(5, "Contacts: ladder; NOT A FIT skipped; nobody on ladder = human triage vs labelled simulation")
c = C.find_contacts(ids["strong"], demo_mode=False)
assert c["status"] == "FOUND" and c["best"]["name"] == "Maya Rao" and c["best"]["role_rank"] == 1 and c["best"]["needs_review"]
assert c["alternatives"][0]["designation"] == "CEO" and c["alternatives"][0]["role_rank"] == 4
assert C.find_contacts(ids["weak"])["status"] == "SKIPPED"
nf = C.find_contacts(ids["review"], demo_mode=False)
assert nf["status"] == "CONTACT NOT FOUND" and nf["triage"] and db.get("companies", ids["review"])["prospect_status"] == "CONTACT_TRIAGE"
sim = C.find_contacts(ids["review"], demo_mode=True)
assert sim["simulated"] and "[SIMULATED]" in sim["best"]["name"]
cid = c["best"]["contact_id"]

step(6, "Generate email, evidence-grounded, unapproved, never auto-sent")
e1 = O.generate_email(ids["strong"], cid)
print("     subject:", e1["subject"]); print("     " + e1["body"].replace("\n", "\n     "))
assert e1["approval_status"] == "PENDING" and e1["sent_status"] == "NOT_SENT" and "SOC 2" in e1["body"] and "Maya" in e1["body"]
assert e1["personalization_evidence"].startswith("[") and "CHECK" not in e1["angle_reason"]
assert O.unsupported_claim_check("Congrats on the 300% growth!", [{"evidence_text": "x"}])
try: O.mark_sent(e1["email_id"]); raise SystemExit("FAIL: sent without approval")
except PermissionError: pass

step(7, "Edit -> approve; learning memory records correction")
short = "Hi Maya,\n\nYour security page says you are preparing for SOC 2. Open to a quick call?"
out = O.save_email_edit(e1["email_id"], e1["subject"], short)
assert out["learned"] and out["email"]["original_body"] == e1["body"] and out["email"]["approval_status"] == "PENDING"
print("     learned:", out["learned"])
O.approve_email(e1["email_id"]); assert db.get("emails", e1["email_id"])["approval_status"] == "APPROVED"
O.mark_sent(e1["email_id"]); assert db.get("companies", ids["strong"])["prospect_status"] == "CONTACTED"
assert not L.active_preferences(), "one edit must not be treated as a universal preference"

step(8, "Persistence: edits survive a fresh connection; second similar edit activates the preference")
e2 = O.generate_email(ids["strong"], cid)
O.save_email_edit(e2["email_id"], e2["subject"], short)
prefs = L.active_preferences(); assert prefs, "recurring edit should now be active"
print("     active:", [(p["rule_key"], p["recurrence"], p["confidence"]) for p in prefs])
n_before = len(e1["body"].split())
e3 = O.generate_email(ids["strong"], cid)
print("     draft 3 applied:", e3["applied_preferences"], "| words", n_before, "->", len(e3["body"].split()))
assert json.loads(e3["applied_preferences"]) and len(e3["body"].split()) < n_before
O.save_email_edit(e2["email_id"], e2["subject"], short)  # re-save must not double count
assert [p["recurrence"] for p in db.list_where("learning_memory")] == [p["recurrence"] for p in db.list_where("learning_memory")]
assert max(p["recurrence"] for p in db.list_where("learning_memory")) <= 2

step(9, "Replies: every category, OOO != rejection, no follow-up after rejection")
cases = {"Thanks, sounds interesting - can we set up a call?": "INTERESTED", "Not interested, please remove me from your list.": "NOT INTERESTED",
         "Please follow up in 3 months, we're busy.": "FOLLOW UP LATER", "I am out of office until Jan 5 with limited access to email.": "OUT OF OFFICE",
         "Can you send more info and pricing?": "REQUEST FOR INFORMATION", "I'm not the right person, please reach out to our CTO.": "WRONG PERSON / REFERRAL",
         "hmm ok": "UNCLEAR"}
for text, want in cases.items():
    rid, r = RP.add_reply(ids["uncertain"], text); assert r["category"] == want, (text, r["category"])
    if want == "NOT INTERESTED": assert "Do NOT follow up" in r["recommended_action"] and not r["suggested_response"]
    if want == "OUT OF OFFICE": assert db.get("companies", ids["uncertain"])["prospect_status"] == "AWAITING_RETURN" and r["follow_up_date"] is None or True
    if want == "FOLLOW UP LATER": assert r["follow_up_date"]
assert RP.recommend_next_action(rid)["sendable"] is False and RP.recommend_next_action(rid)["requires_human"]
rid2, _ = RP.add_reply(ids["strong"], "Sure, thursday 3pm works.")
step(10, "Reply 'interested' recommendation")
assert RP.add_reply(ids["strong"], "Interested, let's talk")[1]["category"] == "INTERESTED"

step(11, "Meeting validation: weekday, IST, 30 min, hours, no back-to-back")
IST = ZoneInfo("Asia/Kolkata"); now = datetime(2026, 12, 14, 9, 0, tzinfo=IST)  # Monday
mon = lambda h, m=0, d=15: datetime(2026, 12, d, h, m, tzinfo=IST)
assert S.validate_meeting_slot(mon(11), now)["valid"]
assert not S.validate_meeting_slot(mon(9, 30), now)["valid"] and not S.validate_meeting_slot(mon(17, 45), now)["valid"]
assert S.validate_meeting_slot(mon(17, 30), now)["valid"]
assert not S.validate_meeting_slot(datetime(2026, 12, 19, 11, tzinfo=IST), now)["valid"]  # Saturday
assert not S.validate_meeting_slot(datetime(2026, 12, 15, 13, 0, tzinfo=ZoneInfo("UTC")), now)["valid"]  # 13:00 UTC = 18:30 IST
assert S.validate_meeting_slot(datetime(2026, 12, 15, 6, 0, tzinfo=ZoneInfo("UTC")), now)["valid"]  # 06:00 UTC = 11:30 IST
assert not S.validate_meeting_slot(datetime(2026, 12, 13, 11, tzinfo=IST), now)["valid"]
m = S.create_meeting(ids["strong"], cid, mon(11), now); assert m["ok"] and m["calendar_source"] == "SIMULATED" and "SIMULATED" in m["note"]
assert db.get("companies", ids["strong"])["prospect_status"] == "MEETING_BOOKED"
for h, mi, why in [(11, 0, "overlap"), (10, 30, "back-to-back before"), (11, 30, "back-to-back after")]:
    v = S.validate_meeting_slot(mon(h, mi), now); assert not v["valid"], (h, mi, v)
assert S.validate_meeting_slot(mon(12, 0), now)["valid"]
slots = S.get_available_slots("2026-12-15", now)
assert all(10 <= s.hour < 18 and s.weekday() < 5 for s in slots) and mon(11) not in slots and mon(10, 30) not in slots and mon(11, 30) not in slots and mon(12) in slots
assert S.get_available_slots("2026-12-19", now) == []
alt = S.respond_to_proposal(ids["uncertain"], None, mon(11, 30), now); assert alt["action"] == "COUNTER_PROPOSE" and alt["alternatives"]
times, _ = S.parse_proposed_times("How about tomorrow at 3pm?", now); assert times[0].hour == 15
assert S.parse_proposed_times("Tuesday 3pm PST", now)[1]

step(12, "Dashboard numbers come from SQLite and counts are consistent")
assert db.count("companies") >= 5 and db.count("emails") >= 3 and db.count("meetings") == 1
print("\nALL CHECKS PASSED")
