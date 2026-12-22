"""Contact Discovery Agent: ranked decision-makers; Hunter.io if configured; labelled simulation otherwise."""
import re
from database import db
from services import hunter_service, scraper

LADDER = {1: "Head of Security · CISO · Head of Compliance", 2: "Head of IT · Director of Infrastructure", 3: "CTO · VP Engineering", 4: "Founder · CEO"}
NOT_FOUND = "CONTACT NOT FOUND"
EARLY_STAGE_HEADCOUNT = 50


def role_for(position):
    """Map a job title to a rung of the Session 2 decision-maker ladder (None = not on the ladder: never go lower into junior ICs)."""
    t = (position or "").lower()
    if re.search(r"\b(intern|engineer ii|analyst|associate|coordinator|specialist)\b", t) and not re.search(r"head|chief|vp|director", t): return None
    if re.search(r"ciso|security officer|information security|head of security|vp (?:of )?security|director of security|security lead", t): return 1
    if "compliance" in t and re.search(r"chief|cco|head|vp|vice|director|lead|grc", t): return 1
    if re.search(r"head of it|director of (?:infrastructure|it)|vp (?:of )?(?:it|infrastructure)|it director", t): return 2
    if re.search(r"\bcto\b|chief technology|vp (?:of )?engineering|vice president (?:of )?engineering|head of engineering", t): return 3
    if re.search(r"\bceo\b|chief executive|founder", t): return 4
    return None


def _effective_rank(rank, early):
    """Early-stage rule (< ~50 people): bypass security titles, go straight to the CTO or Founder."""
    return {3: 1, 4: 2, 1: 3, 2: 4}[rank] if early else rank


def _headcount(company_id):
    for e in db.list_where("evidence", company_id=company_id, parameter="headcount", status="FOUND"):
        try: return int(re.search(r"\d+", e["evidence_text"]).group(0))
        except Exception: pass
    return None


def find_contacts(company_id, demo_mode=True):
    co = db.get("companies", company_id)
    if not co:
        raise ValueError("unknown company")
    if co["qualification_status"] == "NOT A FIT":
        return {"status": "SKIPPED", "reason": "Company is NOT A FIT; contact discovery not run.", "best": None, "alternatives": []}
    domain = scraper.domain_of(co["website"])
    cands = {}
    hc = _headcount(company_id)
    early = hc is not None and hc < EARLY_STAGE_HEADCOUNT

    for e in db.list_where("evidence", company_id=company_id, parameter="leadership", status="FOUND"):
        name, _, role = [x.strip() for x in e["evidence_text"].partition("|")]
        rank = role_for(role)
        if rank:
            cands[name.lower()] = {"name": name, "designation": role, "email": None, "email_confidence": 0.0, "source": f"Company website ({e['source_url']})",
                                   "verification": "no email found", "rank": rank, "simulated": 0}
    hunter_used = hunter_service.available()
    hits = hunter_service.domain_search(domain) if hunter_used else None
    for h in hits or []:
        rank = role_for(h["position"])
        if not rank:
            continue
        conf = max(h["confidence"], 0.9) if h["verification"] == "valid" else h["confidence"]
        key = (h["name"] or h["email"] or "").lower()
        c = {"name": h["name"], "designation": h["position"], "email": h["email"], "email_confidence": round(conf, 2),
             "source": "Hunter.io", "verification": h["verification"], "rank": rank, "simulated": 0}
        if key in cands:  # same person found on site: keep best role, add email
            c["rank"] = min(c["rank"], cands[key]["rank"]); c["source"] = "Hunter.io + company website"
        cands[key] = c

    if not cands:
        if not demo_mode:
            db.update("companies", company_id, prospect_status="CONTACT_TRIAGE")
            return {"status": NOT_FOUND, "triage": True, "reason": "Nobody on the ladder found" + (" via Hunter.io or the website" if hunter_used else " (Hunter.io not configured)") + ": flagged for human triage. We do not go lower into junior roles.",
                    "best": None, "alternatives": [], "hunter_used": hunter_used, "hunter_error": hunter_service.last_error}
        cands["sim"] = {"name": "[SIMULATED] Demo Contact", "designation": "Head of Security (simulated)", "email": "demo.contact@example.invalid",
                        "email_confidence": 0.0, "source": "SIMULATED (demo mode, no real data)", "verification": "simulated", "rank": 1, "simulated": 1}

    db_ids = []
    existing = db.list_where("contacts", company_id=company_id)
    for c in sorted(cands.values(), key=lambda c: (c["rank"], -c["email_confidence"])):
        needs_review = int(c["simulated"] or not c["email"] or c["verification"] != "valid" or c["email_confidence"] < 0.7 or not c["name"])
        dup = next((x for x in existing if (x["name"] or "") == (c["name"] or "") and (x["email"] or "") == (c["email"] or "")), None)
        vals = dict(company_id=company_id, name=c["name"], designation=c["designation"], email=c["email"], email_confidence=c["email_confidence"],
                    discovery_source=c["source"], verification_status=c["verification"], role_rank=c["rank"], is_simulated=c["simulated"], needs_review=needs_review)
        if dup:
            db.update("contacts", dup["contact_id"], **vals); db_ids.append(dup["contact_id"])
        else:
            db_ids.append(db.insert("contacts", **vals))
    ranked = [db.get("contacts", i) for i in db_ids]
    for c in ranked: c["effective_rank"] = _effective_rank(c["role_rank"], early)
    ranked.sort(key=lambda c: (c["effective_rank"], -(c["email_confidence"] or 0)))
    return {"status": "FOUND", "best": ranked[0], "alternatives": ranked[1:], "hunter_used": hunter_used, "hunter_error": hunter_service.last_error, "early_stage_rule": early, "headcount": hc,
            "simulated": bool(ranked[0]["is_simulated"])}
