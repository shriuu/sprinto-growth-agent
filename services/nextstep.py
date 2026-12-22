"""What a person, or the agent on its own schedule, should do next for one company. Read-only."""
from datetime import datetime, timedelta
from database import db
from services import followups, scraper

_IST = timedelta(hours=5, minutes=30)


def next_step(company_id):
    co = db.get("companies", company_id)
    if db.list_where("do_not_contact", domain=scraper.domain_of(co["website"])): return "Closed. Never contact again."
    meets = db.list_where("meetings", company_id=company_id, meeting_status="CONFIRMED", order_by="start_time")
    if meets: return f"Prepare for the call on {datetime.fromisoformat(meets[-1]['start_time']):%a %d %b, %H:%M} IST."
    if db.list_where("crm_log", company_id=company_id, outcome="no_reply") and co["prospect_status"] == "NO_REPLY": return "Closed: no reply. Nothing more is sent."
    log = db.list_where("mail_log", company_id=company_id, order_by="mail_id")
    calls = db.list_where("meetings", company_id=company_id, order_by="meeting_id")
    if calls and all(m["meeting_status"] == "CANCELLED" for m in calls): return "Call cancelled. Wait for them, or offer a new time."
    if not log:
        why = co["qualification_reason"] or ""
        if co["qualification_status"] != "NOT A FIT" and (co["qualification_score"] or 0) < 40: return "No email: score below 40."
        if co["qualification_status"] == "NOT A FIT":
            reason = why.split("Short-circuit disqualifier: ")[1].split(". ")[0] if "Short-circuit disqualifier: " in why else "score below 40"
            return f"No email: {reason}."
        emails = db.list_where("emails", company_id=company_id, order_by="email_id desc")
        return "Review and send the draft." if emails else "Find a contact and draft an email."
    last = next((m for m in reversed(log) if m["direction"] == "IN"), None)
    label = last["label"] if last else None
    if last and last["reason"] == "Points to someone else.": return "Write to the person they named."
    if label == "Blocked": return "A person should read this reply. The agent will not answer it."
    if label == "Not interested": return "Closed. No follow-up."
    p = followups.plan(company_id)
    if p:
        due = f"{p['due'] + _IST:%a %d %b}"
        if p["kind"] == "close": return f"If still silent, close as no reply on {due}."
        if p["kind"] == "nudge": return f"Nudge {p['number']} of {p['of']} on {due}, to get them to pick a time."
        return f"Follow-up {p['number']} of {p['of']} on {due}."
    if label == "Hesitant":
        return f"Check back on {datetime.fromisoformat(co['follow_up_date']):%d %b %Y}." if co["follow_up_date"] else "A teammate checks back in a few weeks."
    if label == "Needs more info": return "Check the agent's answer, then propose a time."
    if label == "Interested": return "Send them a time by hand."
    if not label: return "Nothing scheduled."
    return "A teammate takes this over."
