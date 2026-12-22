"""The live run: research -> score -> contact -> draft, several companies at a time, in the background."""
import threading
from concurrent.futures import ThreadPoolExecutor
from database import db
from services import mailbox, tavily_service, gemini_service
from agents import outreach_agent, research_agent, contact_agent, discovery_agent, qualification_agent as qa

TARGETS = ["geordie.ai", "zenskar.com", "cargofy.com", "retool.com", "loops.so", "dub.co", "plain.com", "mintlify.com", "openstatus.dev", "cal.com"]
STATE = {"running": False, "total": 0, "done": 0}
_LOCK = threading.Lock()


def reset():
    """Clear the pipeline for a fresh run. Old mail ids are kept (detached) so nothing is answered twice."""
    with db.get_conn() as c:
        c.execute("update mail_log set company_id = -1")
        for t in ("agent_runs", "crm_log", "do_not_contact", "activity", "companies"): c.execute(f"delete from {t}")


def process(url):
    try:
        r = research_agent.research_company(url)
        cid = r.get("company_id")
        if not cid: return
        name = db.get("companies", cid)["name"]
        mailbox.log(cid, f"Researched {name}")
        q = qa.qualify_company(cid)
        if q["decision"] == qa.NOT_FIT:
            mailbox.log(cid, f"Dropped {name}: {'disqualified' if q['hard_disqualified'] else 'score too low'}"); return
        if q["score"] < 40:
            mailbox.log(cid, f"Held back {name}: score {q['score']:.0f}, not enough public evidence to write to them"); return
        mailbox.log(cid, f"{name} fits the profile, score {q['score']:.0f}")
        best = contact_agent.find_contacts(cid, demo_mode=True).get("best")
        ct = best["contact_id"] if best else (db.list_where("contacts", company_id=cid) or [{}])[0].get("contact_id")
        if not ct:
            ct = db.insert("contacts", company_id=cid, name="[SIMULATED] Demo Contact", designation="Head of Security (simulated)",
                           email=mailbox.RECIPIENT, role_rank=1, is_simulated=1)
        outreach_agent.generate_email(cid, ct)
        mailbox.log(cid, f"Draft ready for {name}, waiting for approval")
    except Exception as e:
        mailbox.log(0, f"Could not finish {url}: {type(e).__name__}")
    finally:
        with _LOCK: STATE["done"] += 1


def start(urls=TARGETS, wait=False, find=False):
    with _LOCK:
        if STATE["running"]: return False
        STATE.update(running=True, total=len(urls), done=0)

    def work():
        try:
            sites = list(urls)
            if find and tavily_service.available():
                mailbox.log(0, "Searching Tavily for recently funded software companies")
                new = discovery_agent.discover_with_tavily(skip=sites)
                for r in new: mailbox.log(0, f"Tavily found {r['name']}: {r['headline']}")
                if not new: mailbox.log(0, f"Tavily added no companies ({tavily_service.last_error or gemini_service.last_error or 'none passed the website check'})")
                sites = [r["website"] for r in new] + sites
                STATE["total"] = len(sites)
            with ThreadPoolExecutor(3) as pool: list(pool.map(process, sites))
        finally: STATE["running"] = False
    if wait: work()
    else: threading.Thread(target=work, daemon=True).start()
    return True
