"""What happens when nobody answers. Fixed wording (no model), same recipient lock, and it always ends."""
from datetime import datetime, timedelta, timezone
from database import db
from services import mailbox
from agents.outreach_agent import SENDER
from services import scraper

NO_REPLY_DAYS = [3, 7, 14]      # days after the first email
NUDGE_DAYS = [2, 5]             # days after we offered times and heard nothing
CLOSE_AFTER = 7                 # days of silence after the last message before we record "no reply"

NO_REPLY = [
    "Following up on my note about SOC 2 and ISO 27001 for {company}. Is this on your list this year, or already handled?",
    "Teams usually start this before an enterprise buyer asks, because collecting evidence takes time. Sprinto automates much of that work. Would a 30-minute call help?",
    "I don't want to keep filling your inbox, so this is my last note. If compliance comes up later, reply here and we'll pick it up.",
]
NUDGE = ["Do any of those times work for a call? If not, send one that does (IST).",
         "Closing the loop on the call. Reply with a time whenever it suits you and we'll set it up."]


def _utc(s): return datetime.fromisoformat(s).replace(tzinfo=timezone.utc)


def plan(company_id):
    """The next follow-up for this company: dict(due, kind, number, of, body) or None if nothing is owed."""
    co = db.get("companies", company_id)
    dom = scraper.domain_of(co["website"])
    log = db.list_where("mail_log", company_id=company_id, order_by="mail_id")
    sent = [m for m in log if m["direction"] == "OUT" and m["status"] == "SENT"]
    if not sent or db.list_where("do_not_contact", domain=dom) or db.list_where("meetings", company_id=company_id, meeting_status="CONFIRMED"): return None
    if db.list_where("crm_log", company_id=company_id, outcome="no_reply"): return None
    inbound = [m for m in log if m["direction"] == "IN"]
    first = f"{co['name']} team"
    emails = db.list_where("emails", company_id=company_id, order_by="email_id desc")
    ct = db.get("contacts", emails[0]["contact_id"]) if emails else None
    if ct and not ct["is_simulated"]: first = ct["name"].split()[0]
    if not inbound:
        done, start, days, bodies, kind = [m for m in sent if m["kind"] == "followup"], _utc(sent[0]["created_at"]), NO_REPLY_DAYS, NO_REPLY, "followup"
    else:
        runs = db.list_where("agent_runs", company_id=company_id, order_by="run_id desc")
        outcome = (runs[0]["outcome"] or "") if runs else ""
        if "times proposed" in outcome: days, bodies, kind = NUDGE_DAYS, NUDGE, "nudge"
        elif "out of office" in outcome: days, bodies, kind = [7], [NO_REPLY[0]], "followup"
        else: return None                                    # a person owns it, or it is finished
        last_in = _utc(inbound[-1]["created_at"])
        if co["follow_up_date"] and "out of office" in outcome:
            days, last_in = [1], datetime.fromisoformat(co["follow_up_date"]).replace(tzinfo=timezone.utc)
        done, start = [m for m in sent if m["kind"] == kind and m["mail_id"] > inbound[-1]["mail_id"]], last_in
    n = len(done)
    if n >= len(days):
        return {"due": _utc(sent[-1]["created_at"]) + timedelta(days=CLOSE_AFTER), "kind": "close", "number": n, "of": len(days), "body": ""}
    return {"due": start + timedelta(days=days[n]), "kind": kind, "number": n + 1, "of": len(days),
            "body": f"Hi {first},\n\n{bodies[n].format(company=co['name'])}\n\nBest,\n{SENDER}"}


def send_next(company_id):
    """Send (or close) whatever is next, regardless of the due date."""
    p = plan(company_id)
    if not p: return False, "Nothing to follow up"
    if p["kind"] == "close":
        db.insert("crm_log", company_id=company_id, outcome="no_reply", detail="no answer after follow-ups")
        db.update("companies", company_id, prospect_status="NO_REPLY")
        return True, "Closed as no reply"
    log = db.list_where("mail_log", company_id=company_id, direction="OUT", order_by="mail_id")
    subject = mailbox.TAG_RX.sub("", log[0]["subject"]).strip()
    subject = subject if subject.lower().startswith("re:") else f"Re: {subject}"
    return mailbox.send(company_id, subject, p["body"], reply_to_id=log[0]["msg_id"], kind=p["kind"])


def run_due(now=None):
    """Called by the background poller."""
    now = now or datetime.now(timezone.utc)
    done = 0
    for r in db.query("select distinct company_id from mail_log where direction='OUT' and status='SENT' and company_id>0"):
        with mailbox._LOCK:
            p = plan(r["company_id"])
            if p and p["due"] <= now: send_next(r["company_id"]); done += 1
    return done
