"""ICP Qualification Agent: the course's Rubrics 1 and 2.
Rubric 1 (shortlist): B2B SaaS? Already certified? Right stage? (Series A-C; funded recently = tie-breaker). Two answers short-circuit.
Rubric 2 (score): six signals, 100 points. 70+ qualify · 40-69 flag for review · <40 drop. Score never overrides a hard disqualifier."""
import json, os, re
from datetime import date
from database import db

FIT, REVIEW, NOT_FIT = "ICP FIT", "REVIEW REQUIRED", "NOT A FIT"   # 70+ / 40-69 / <40 (drop)
QUALIFY_AT, REVIEW_AT = 70, 40
CERTIFIED_DISQUALIFIES = os.getenv("CERTIFIED_DISQUALIFIES", "true").lower() != "false"  # slide: certified = disqualify and stop
MAX_POINTS = {"enterprise_buyer_pressure": 25, "active_compliance_intent": 25, "growth_momentum": 15,
              "certification_gap": 15, "security_sensitive_buyers": 10, "cloud_native_stack": 10}
WEIGHTS = MAX_POINTS
CRITERIA = {
    "company_size": ("Rubric 1 · Qualifying", "Headcount 50-200. 40-49 or 201-250 = soft accept. Further out = soft reject. Not published = flagged."),
    "b2b_software_saas": ("Rubric 1 · Qualifying", "Product description names a business buyer / B2B or SaaS wording. B2C-only wording = disqualify and stop. Unknown = manual review."),
    "already_certified": ("Rubric 1 · Qualifying", "A named certification (SOC 2, ISO 27001) held, on the homepage or /security. Yes = disqualify and stop. Unread = treated as not certified, flagged."),
    "right_stage": ("Rubric 1 · Qualifying", "Series A-C named, or 5+ open roles, or an Enterprise tier on pricing. Series D+/public = outside target. None found = qualify at lower rank, flagged."),
    "enterprise_buyer_pressure": ("Rubric 2 · Scoring (25)", "Enterprise customers/case studies (+10-15), security questionnaires/procurement reviews (+10), Enterprise pricing tier (+3)."),
    "active_compliance_intent": ("Rubric 2 · Scoring (25)", "Preparing for SOC 2/ISO (+20), hiring security/compliance roles (+10), compliance mentioned (+5), security page (+3)."),
    "growth_momentum": ("Rubric 2 · Scoring (15)", "Series A-C named (+8), seed (+4), funding dated 2025/26 (+3), 5+ open roles (+3), hiring (+2), growth wording (+2)."),
    "certification_gap": ("Rubric 2 · Scoring (15)", "No certification held = the gap Sprinto fills (15). Unknown = 10. Held = 0 (and disqualified)."),
    "security_sensitive_buyers": ("Rubric 2 · Scoring (10)", "Customers/markets in fintech, banking, healthcare, insurance, government, payments (distinct terms: 1=4, 2=7, 3+=10)."),
    "cloud_native_stack": ("Rubric 2 · Scoring (10)", "AWS/GCP/Azure/Kubernetes/serverless/Docker/Terraform mentioned (distinct terms: 1=4, 2=7, 3+=10)."),
}
def size_band(n):
    """ICP slide: 50-200 is the band; just outside is soft-accept, far outside is soft-reject, missing is flagged."""
    if n is None: return "missing"
    if 50 <= n <= 200: return "within"
    return "just outside" if 40 <= n <= 250 else "far outside"


ROLE_ORDER = ["Chief Compliance Officer", "Head of Compliance", "Security Officer", "Head of Security", "CTO", "CEO"]


def _ev(company_id):
    by = {}
    for r in db.list_where("evidence", company_id=company_id, status="FOUND"):
        by.setdefault(r["parameter"], []).append(r)
    return by


def _best(rows):
    return max(rows, key=lambda r: r["confidence"]) if rows else None


def _row(name, status, pts=None, rows=None, note="", missing=""):
    b = _best(rows or [])
    return {"dimension": name, "stage": CRITERIA[name][0], "criteria": CRITERIA[name][1], "status": status, "points": pts,
            "max": MAX_POINTS.get(name), "evidence": b["evidence_text"] if b else "", "source_url": b["source_url"] if b else "",
            "confidence": b["confidence"] if b else 0.0, "note": note, "missing": missing}


def _recent(rows):
    this = date.today().year
    return any(re.search(rf"\b({this}|{this - 1})\b", r["evidence_text"]) for r in rows)


def qualify_company(company_id):
    co = db.get("companies", company_id)
    if not co:
        raise ValueError("unknown company")
    ev = _ev(company_id)
    P = lambda k: ev.get(k, [])
    if co["research_status"] == "FAILED" or not ev:
        res = {"company_id": company_id, "decision": REVIEW, "score": 0.0, "confidence": 0.0, "dimensions": [], "flags": ["research failed"],
               "explanation": "Research failed or produced no usable evidence (blocked, empty or unreachable site). A failed read is not a negative signal: handed to a human.",
               "missing": ["all dimensions"], "hard_disqualified": False, "already_certified": False}
        _save(res); return res
    dims, flags, missing = [], [], []

    # ── Rubric 1: the three questions (two can short-circuit)
    b2b, b2c = P("b2b_saas"), P("b2c_signal")
    if b2b and _best(b2b)["confidence"] >= 0.6: saas = "yes"; dims.append(_row("b2b_software_saas", "MET", None, b2b))
    elif b2c: saas = "no"; dims.append(_row("b2b_software_saas", "NEGATIVE", None, b2c, "Only consumer/B2C wording found"))
    else: saas = "unknown"; flags.append("manual_review: B2B SaaS not confirmed"); dims.append(_row("b2b_software_saas", "UNKNOWN", missing="No clear B2B SaaS wording"))
    held = P("certification_held")
    sec_read = bool(db.query("select 1 from evidence where company_id=? and source_type in ('security','trust') and status='FOUND' limit 1", (company_id,)))
    certified = bool(held)
    if held: dims.append(_row("already_certified", "NEGATIVE", None, held, "Certification already held"))
    else:
        if not sec_read: flags.append("certification status unverified (no readable security/trust page): treated as not certified")
        dims.append(_row("already_certified", "MET" if sec_read else "UNKNOWN", None, P("security_program"), "No certification claim found" if sec_read else "", "" if sec_read else "Security/trust page not read"))
    fund = P("funding_stage"); stage_txt = " ".join(r["evidence_text"] for r in fund).lower()
    n_of = lambda r: int(re.search(r"\d+", r["evidence_text"]).group(0))
    roles5 = [r for r in P("open_roles") if n_of(r) >= 5]
    ent_tier = P("enterprise_pricing")
    late = bool(re.search(r"series [d-f]\b|nasdaq|nyse|publicly traded|\bipo\b", stage_txt))
    if late: stage_state = "NEGATIVE"; dims.append(_row("right_stage", "NEGATIVE", None, fund, "Later-stage/public: outside Series A-C"))
    elif re.search(r"series [a-c]\b", stage_txt): stage_state = "MET"; dims.append(_row("right_stage", "MET", None, [r for r in fund if re.search(r"series [a-c]\b", r["evidence_text"], re.I)]))
    elif roles5 or ent_tier: stage_state = "MET"; dims.append(_row("right_stage", "MET", None, roles5 or ent_tier, "Stage inferred from hiring/pricing evidence"))
    else: stage_state = "UNKNOWN"; flags.append("stage unknown: ranked lower"); dims.append(_row("right_stage", "UNKNOWN", missing="No funding stage, 5+ open roles or enterprise tier found"))

    # ── Rubric 2: six signals, 100 points
    ent = P("enterprise_customers"); quest = P("customer_security_questionnaire")
    p = (0 if not ent else (15 if _best(ent)["confidence"] >= 0.7 else 10)) + (10 if quest else 0) + (3 if ent_tier else 0)
    dims.append(_row("enterprise_buyer_pressure", "MET" if p >= 10 else ("PARTIAL" if p else "UNKNOWN"), min(25, p), quest + ent, missing="" if p else "No enterprise/questionnaire evidence"))
    inprog, hirecs, comp, secp = P("compliance_in_progress"), P("hiring_compliance_security"), P("compliance_mention"), P("security_program")
    p = (20 if inprog else 0) + (10 if hirecs else 0) + (5 if comp and not held else 0) + (3 if secp else 0)
    dims.append(_row("active_compliance_intent", "MET" if p >= 15 else ("PARTIAL" if p else "UNKNOWN"), min(25, p), inprog + hirecs + comp + secp, missing="" if p else "No compliance intent found"))
    gp = (8 if stage_state == "MET" and re.search(r"series [a-c]\b", stage_txt) else (4 if re.search(r"seed", stage_txt) else 0)) + (3 if fund and _recent(fund) else 0) + \
         (3 if roles5 else 0) + (2 if P("hiring_activity") else 0) + (2 if P("growth_signal") else 0)
    dims.append(_row("growth_momentum", "MET" if gp >= 8 else ("PARTIAL" if gp else "UNKNOWN"), min(15, gp), fund + roles5 + P("hiring_activity") + P("growth_signal"), missing="" if gp else "No growth evidence"))
    cg = 0 if certified else (15 if sec_read else 10)
    dims.append(_row("certification_gap", "MET" if cg == 15 else ("PARTIAL" if cg else "NEGATIVE"), cg, P("security_program"), "" if sec_read or certified else "Unverified: scored 10 not 15"))
    n_ss, n_cn = len(P("security_sensitive_buyers")), len(P("cloud_native"))
    band = lambda n: 0 if n == 0 else (4 if n == 1 else (7 if n == 2 else 10))
    dims.append(_row("security_sensitive_buyers", "MET" if n_ss >= 3 else ("PARTIAL" if n_ss else "UNKNOWN"), band(n_ss), P("security_sensitive_buyers"), missing="" if n_ss else "No regulated-industry wording"))
    dims.append(_row("cloud_native_stack", "MET" if n_cn >= 3 else ("PARTIAL" if n_cn else "UNKNOWN"), band(n_cn), P("cloud_native"), missing="" if n_cn else "No cloud-stack wording"))
    score = float(sum(d["points"] for d in dims if d["points"] is not None))
    conf = [d["confidence"] for d in dims if d["status"] in ("MET", "PARTIAL") and d["confidence"]]
    confidence = round(sum(conf) / len(conf), 2) if conf else 0.0
    missing = [f"{d['dimension']}: {d['missing']}" for d in dims if d["missing"]]

    # ── Decision: short-circuits first, then thresholds
    heads = P("headcount")
    nums = re.findall(r"\d+", _best(heads)["evidence_text"].replace(",", "")) if heads else []
    size = size_band(int(nums[0]) if nums else None)
    dims.append(_row("company_size", {"within": "MET", "just outside": "PARTIAL", "far outside": "NEGATIVE", "missing": "UNKNOWN"}[size], None, heads, f"50-200 target band: {size}"))
    flags.append({"within": "size within 50-200", "just outside": "size just outside 50-200: accepted, check", "far outside": "size far outside 50-200: soft reject",
                  "missing": "headcount not published"}[size])
    seed_only = bool(re.search(r"\bseed\b", stage_txt)) and not re.search(r"series [a-f]\b", stage_txt)
    if seed_only: flags.append("seed stage: outside Series A-C, needs a person")

    hard = []
    if size == "far outside": hard.append("headcount far outside the 50-200 band (soft reject)")
    if saas == "no": hard.append("not B2B SaaS (consumer wording only)")
    if certified and CERTIFIED_DISQUALIFIES: hard.append("already holds a named certification")
    if late: hard.append("later-stage/public company, outside Series A-C")
    if hard: decision, why = NOT_FIT, "Short-circuit disqualifier: " + "; ".join(hard) + ". Stopped; the score does not override this."
    elif certified: decision, why = REVIEW, "Already certified: flagged for a human to review remaining compliance needs."
    elif saas == "unknown": decision, why = REVIEW, "B2B SaaS not confirmed: manual review required."
    elif seed_only and score >= REVIEW_AT: decision, why = REVIEW, "Seed stage, outside Series A-C: a person decides."
    elif score >= QUALIFY_AT: decision, why = FIT, f"Score {score:.0f} ≥ {QUALIFY_AT}: qualifies; goes straight to contact discovery and drafting."
    elif score >= REVIEW_AT: decision, why = REVIEW, f"Score {score:.0f} is {REVIEW_AT}-{QUALIFY_AT - 1}: moderate fit, flagged for the Growth Lead's spot-check."
    else: decision, why = NOT_FIT, f"Score {score:.0f} < {REVIEW_AT}: insufficient ICP urgency, dropped before spending contact-discovery effort."
    expl = f"{decision}: {why} Score {score:.0f}/100 · evidence confidence {confidence}." + (f" Flags: {'; '.join(flags)}." if flags else "")
    res = {"company_id": company_id, "decision": decision, "score": score, "confidence": confidence, "dimensions": dims, "explanation": expl,
           "missing": missing, "hard_disqualified": bool(hard), "already_certified": certified, "flags": flags}
    _save(res)
    return res


def _save(res):
    db.update("companies", res["company_id"], qualification_status=res["decision"], qualification_score=res["score"],
              qualification_reason=res["explanation"], qualification_confidence=res["confidence"],
              qualification_detail=json.dumps({"dimensions": res["dimensions"], "missing": res["missing"], "flags": res.get("flags", [])}))
