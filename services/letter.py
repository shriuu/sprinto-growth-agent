"""Every message the agent sends on its own reads like a letter: greeting, short paragraphs, sign-off."""
import re
from database import db
from agents.outreach_agent import SENDER

_GREETING = re.compile(r"\A\s*(?:hi|hello|dear|hey)\b[^\n]{0,40}[,!]?\s*\n+", re.I)
_SIGNOFF = re.compile(r"\n+\s*(?:best(?: regards| wishes)?|warm regards|kind regards|regards|sincerely|cheers|thanks)\s*,?\s*\n[^\n]{0,60}(?:\n[^\n]{0,60})?\s*\Z", re.I)


def first_name(company_id):
    for em in db.list_where("emails", company_id=company_id, order_by="email_id desc")[:1]:
        ct = db.get("contacts", em["contact_id"]) if em.get("contact_id") else None
        if ct and not ct["is_simulated"] and ct["name"]: return ct["name"].split()[0]
    return None


def format_letter(company_id, body):
    core = _SIGNOFF.sub("", _GREETING.sub("", body or "")).strip()
    name = first_name(company_id)
    name = name or f"{(db.get('companies', company_id) or {}).get('name') or 'your'} team"
    return f"Hi {name},\n\n{core}\n\nBest regards,\n{SENDER}"
