"""The live run, in the background: score every company first, then contacts and drafts for the ones that fit."""
import threading
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor
from database import db
from services import mailbox, tavily_service, gemini_service, yc
from agents import outreach_agent, research_agent, contact_agent, discovery_agent, qualification_agent as qa

TARGETS = ["revenir.ai", "topkey.io", "dojah.io", "simetrik.com", "conveo.ai", "peakflo.co", "getstrada.com", "infinityapp.in", "capitol.ai", "treasuryprime.com",      # passed scoring on 23 Dec
           "geordie.ai", "zenskar.com", "cargofy.com", "openstatus.dev", "exaforce.com", "together.ai", "stytch.com", "attio.com", "retool.com", "loops.so",
           "dub.co", "plain.com", "mintlify.com", "cal.com", "resend.com", "posthog.com", "supabase.com", "trigger.dev", "workos.com", "railway.com"]
MIN_FITS = 5
MIN_NEW = 5          # companies a live search should add on top of the typed list
STATE = {"running": False, "phase": "", "total": 0, "done": 0, "found": [], "yc": [], "last": None, "stop": False}
_LOCK = threading.Lock()


class Stopped(Exception):
    pass


def stop():
    """Ask the run to halt. The company in hand is finished; everything found so far is kept."""
    with _LOCK:
        if not STATE["running"] or STATE["stop"]: return False
        STATE["stop"] = True
    mailbox.log(0, "Stop requested: finishing the companies in hand")
    return True


def reset():
    """Clear the pipeline for a fresh run. Old mail ids are kept (detached) so nothing is answered twice."""
    with db.get_conn() as c:
        c.execute("update mail_log set company_id = -1")
        for t in ("agent_runs", "crm_log", "do_not_contact", "activity", "companies"): c.execute(f"delete from {t}")


def score(url):
    """Step 1: research one site and score it. Returns (score, company id) only if it is worth writing to."""
    if STATE["stop"]: return None
    try:
        site = url.split("//")[-1].strip("/")
        mailbox.log(0, f"Reading {site}")
        r = research_agent.research_company(url, on_page=lambda page, ok, error: mailbox.log(0, f"{site}: read the {page} page") if ok else None)
        cid = r.get("company_id")
        if not cid: return None
        name = db.get("companies", cid)["name"]
        q = qa.qualify_company(cid)
        if q["decision"] == qa.NOT_FIT:
            mailbox.log(cid, f"Scored {name} {q['score']:.0f}: dropped, {'disqualified' if q['hard_disqualified'] else 'score too low'}"); return None
        if q["score"] < qa.REVIEW_AT:
            mailbox.log(cid, f"Scored {name} {q['score']:.0f}: dropped, below {qa.REVIEW_AT}"); return None
        mailbox.log(cid, f"Scored {name} {q['score']:.0f}: fits the profile")
        return q["score"], cid
    except Exception as e:
        mailbox.log(0, f"Could not score {url}: {type(e).__name__}")
    finally:
        with _LOCK: STATE["done"] += 1


def draft(cid):
    """Step 2: find the person, then write to them."""
    if STATE["stop"]: return
    try:
        name = db.get("companies", cid)["name"]
        if db.list_where("emails", company_id=cid):          # a repeat run never writes to the same company twice
            mailbox.log(cid, f"{name} already has an email, left as it is"); return
        mailbox.log(cid, f"Looking up a decision-maker at {name}")
        best = contact_agent.find_contacts(cid, demo_mode=True).get("best")
        ct = best["contact_id"] if best else (db.list_where("contacts", company_id=cid) or [{}])[0].get("contact_id")
        if not ct:
            ct = db.insert("contacts", company_id=cid, name="[SIMULATED] Demo Contact", designation="Head of Security (simulated)",
                           email=mailbox.RECIPIENT, role_rank=1, is_simulated=1)
        mailbox.log(cid, f"Writing the email for {name}")
        outreach_agent.generate_email(cid, ct)
        mailbox.log(cid, f"Draft ready for {name}, waiting for approval")
    except Exception as e:
        mailbox.log(cid, f"Could not draft for company {cid}: {type(e).__name__}")
    finally:
        with _LOCK: STATE["done"] += 1


def start(urls=TARGETS, wait=False, find=False):
    urls = [u for u in urls if u.strip()] or TARGETS          # an emptied box must never leave the screen with nothing
    with _LOCK:
        if STATE["running"]: return False
        STATE.update(running=True, phase="Scoring", total=len(urls), done=0, found=[], yc=[], stop=False)
        STATE["last"] = {"started": datetime.now(timezone.utc), "finished": None, "error": None, "researched": 0, "new": 0, "fit": 0, "dropped": 0, "failed": 0, "drafts": 0, "stopped": False}

    def work():
        def note(text):
            if STATE["stop"]: raise Stopped()          # ends a search between two queries
            mailbox.log(0, text)

        def search(skip):
            try: return discovery_agent.discover_with_tavily(skip=skip, note=note)
            except Stopped: return []
        try:
            sites = list(urls)
            if find and tavily_service.available():
                mailbox.log(0, "Searching Tavily for recently funded software companies")
                new = search(sites + [c["website"] for c in db.list_where("companies")])
                for r in new: mailbox.log(0, f"Tavily found {r['name']}: {r['headline']}")
                if not new and not STATE["stop"]: mailbox.log(0, f"Tavily added no companies ({tavily_service.last_error or gemini_service.last_error or 'none passed the website check'})")
                STATE["found"] = [r["website"] for r in new]
                if 0 < len(new) < MIN_NEW: mailbox.log(0, f"Only {len(new)} new companies passed the website check this time")
                sites = STATE["found"] + sites
                STATE["total"] = len(sites)
            if find and not STATE["stop"]:
                mailbox.log(0, "Reading the Y Combinator directory for B2B companies")
                extra = yc.find(skip=sites + [c["website"] for c in db.list_where("companies")])
                mailbox.log(0, f"Y Combinator gave {len(extra)} new companies to score" if extra else yc.last_error or "Y Combinator had no new company")
                STATE["yc"] = [r["website"] for r in extra]
                STATE["found"] = STATE["found"] + STATE["yc"]
                sites = STATE["yc"] + sites
                STATE["total"] = len(sites)
            with ThreadPoolExecutor(3) as pool: fits = [x for x in pool.map(score, sites) if x]
            if len(fits) < MIN_FITS and not find and not STATE["stop"] and tavily_service.available():     # look further, never lower the bar
                mailbox.log(0, f"Only {len(fits)} fit so far; searching Tavily for more")
                more = [r["website"] for r in search(sites + [c["website"] for c in db.list_where("companies")])]
                STATE["found"] = STATE["found"] + more
                sites += more; STATE["total"] += len(more)
                with ThreadPoolExecutor(3) as pool: fits += [x for x in pool.map(score, more) if x]
            fits.sort(reverse=True)
            read = STATE["done"] if STATE["stop"] else len(sites)          # after Stop, only what was actually read
            STATE["last"].update(researched=read, new=len(STATE["found"]), fit=len(fits), dropped=read - len(fits))
            mailbox.log(0, f"Scoring finished: {len(fits)} of {read} fit. Finding contacts and drafting, best score first")
            STATE.update(phase="Drafting", total=len(fits), done=0)
            before = db.count("emails")
            for _, cid in fits: draft(cid)
            STATE["last"]["drafts"] = db.count("emails") - before
            if STATE["stop"]:
                STATE["last"]["stopped"] = True
                mailbox.log(0, "Run stopped. Everything found so far is kept")
        except Exception as e:
            STATE["last"]["error"] = type(e).__name__
            raise
        finally:
            STATE["last"]["finished"] = datetime.now(timezone.utc)
            STATE.update(running=False, phase="")
    if wait: work()
    else: threading.Thread(target=work, daemon=True).start()
    return True
