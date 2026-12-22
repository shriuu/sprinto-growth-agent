"""One call: website in -> research, score, contact, draft."""
from database import db
from services import mailbox
from agents import outreach_agent, research_agent, contact_agent, qualification_agent as qa


def add_company(url, note=lambda t: None):
    note("Reading the website")
    r = research_agent.research_company(url)
    if not r.get("company_id"): return None, "That doesn't look like a website address."
    cid = r["company_id"]
    note("Scoring the fit")
    qa.qualify_company(cid)
    note("Finding the decision-maker")
    best = contact_agent.find_contacts(cid, demo_mode=True).get("best")
    ct = best["contact_id"] if best else (db.list_where("contacts", company_id=cid) or [{}])[0].get("contact_id")
    if not ct:     # nobody found: a clearly marked placeholder, so there is still a draft to review
        ct = db.insert("contacts", company_id=cid, name="[SIMULATED] Demo Contact", designation="Head of Security (simulated)",
                       email=mailbox.RECIPIENT, role_rank=1, is_simulated=1)
    note("Writing the email")
    try: outreach_agent.generate_email(cid, ct)
    except outreach_agent.RuleViolation as ex: return None, str(ex)
    return cid, None
