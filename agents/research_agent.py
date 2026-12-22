"""Company Research Agent (Session 2): adaptive loop. Read the homepage, check which NAMED FACTS are still missing (in code, not by
asking the model), fetch only the page that answers the missing fact, stop at a hard cap, then hand the rest to a human.
Failures are recorded, never treated as evidence."""
import json, re
from datetime import datetime, timedelta
from urllib.parse import urlparse
from services import scraper, gemini_service
from database import db

PAGES = {"home": "", "about": "/about", "careers": "/careers", "pricing": "/pricing", "customers": "/customers",
         "security": "/security", "trust": "/trust", "product": "/product", "enterprise": "/enterprise"}
LINK_HINTS = {"about": ["about", "company", "team", "leadership"], "customers": ["customer", "case-stud", "stories"],
              "security": ["security", "trust"], "careers": ["career", "jobs"]}
MAX_EXTRA_QUALIFY = 4   # Evidence Map worst case: 4 fetches beyond the homepage to decide qualification
MAX_EXTRA_SCORE = 4     # extra pages allowed to evidence the scoring signals, only for companies that still qualify
CACHE_DAYS = 7          # "a company researched last week should cost nothing this week"

CERTS = r"(SOC ?2(?: Type (?:II|I|2|1))?|ISO ?/?(?:IEC )?27001|GDPR|HIPAA|PCI[- ]DSS)"
ROLES = (r"(Chief Compliance Officer|Head of Compliance|Security Officer|Chief Information Security Officer|CISO|Head of Security|Head of IT|"
         r"Director of (?:Infrastructure|IT)|VP(?: of)? (?:Engineering|Security)|Vice President(?: of)? Engineering|"
         r"Chief Technology Officer|CTO|Chief Executive Officer|CEO|Co-?[Ff]ounder(?: (?:&|and) CEO)?|Founder)")
NAME = r"([A-Z][a-z]{1,}(?:\s[A-Z]\.)?\s[A-Z][a-zA-Z'\-]{1,})"
BAD_LAST = {"At", "Former", "Founder", "Co", "Inc", "Ltd", "Team", "Officer", "Chief", "Head", "Of", "And", "The", "Our", "Security", "Compliance"}
BAD_FIRST = {"The", "Our", "Meet", "Chief", "Head", "Security", "Compliance", "Contact", "Join", "About", "Team", "Leadership", "Technology", "Executive", "Information"}
ROLE_WORDS = re.compile(r"\b(engineer|developer|designer|manager|analyst|sales|account executive|marketing|recruiter|scientist|specialist|director|intern|support|success)\b", re.I)


def _snippet(text, m):
    """Sentence/block around the match; if long, centre a window on the match so it is always visible."""
    stop = r"\.(?=\s|$)|\n"      # a sentence ends at ". " or a new line, not inside "u.ventures" or "$1.5M"
    a = max((x.end() for x in re.finditer(stop, text[:m.start()])), default=0)
    nxt = re.compile(stop).search(text, m.end())
    b = nxt.end() if nxt else len(text)
    sent = text[a:b].strip()
    if len(sent) <= 320:
        return sent
    lo = max(0, m.start() - 140)
    return ("…" if lo else "") + text[lo: m.end() + 140].strip() + "…"


MULTI = {"security_sensitive_buyers": 5, "cloud_native": 5}  # these count distinct terms; others keep the best 2
RULES = [  # (parameter, regex, base confidence)
    ("b2b_saas", r"\b(saas|software[- ]as[- ]a[- ]service|b2b|for (?:enterprise|business|team|compan)\w*|request a demo|book a demo|schedule a demo|per seat|per user)\b", 0.65),
    ("b2c_signal", r"\b(for consumers|for individuals|add to cart|shop now|download our (?:mobile )?app)\b", 0.6),
    ("enterprise_customers", r"\b(trusted by|our customers|case stud(?:y|ies)|fortune 500|enterprise customers?|enterprise[- ]grade|sso|saml)\b", 0.5),
    ("compliance_in_progress", r"(?:preparing for|working toward|in the process of|pursuing|planning)[^.]{0,60}" + CERTS, 0.75),
    ("certification_held", r"(?:" + CERTS + r"[^.]{0,40}(?:certified|compliant|audited|attested|report)|(?:certified|compliant|achiev(?:ed|es)|complet(?:ed|es)|earn(?:ed|s)|obtain(?:ed|s)|(?<!how to )(?:passed|renewed)|trust cent(?:er|re) for|report (?:for|on))[^.]{0,40}" + CERTS + r"|" + CERTS + r"[^.]{0,30}(?:trust cent(?:er|re)|certification(?! (?:process|guide|checklist)))|resources for security reviews[^.]{0,90}" + CERTS + r")", 0.8),
    ("compliance_mention", CERTS, 0.45),
    ("customer_security_questionnaire", r"\b(security questionnaires?|vendor (?:security )?review|procurement|security review|due diligence)\b", 0.6),
    ("funding_stage", r"\b(series [a-f]\b|seed round|pre-seed|raised \$?[\d.,]+ ?(?:m|b|million|billion)\b|nasdaq|nyse|publicly traded|ipo\b)", 0.65),
    ("growth_signal", r"\b(fast[- ]growing|rapidly growing|doubled|tripled|\d+x growth|growing team|hypergrowth)\b", 0.4),
    ("security_sensitive_buyers", r"\b(fintech|banks?|banking|financial services|insurance|healthcare|health ?tech|pharma|government|defen[cs]e|payments)\b", 0.5),
    ("cloud_native", r"\b(aws|amazon web services|gcp|google cloud|azure|kubernetes|serverless|docker|terraform|cloud-native|api-first)\b", 0.5),
]


def extract_signals(page_type, url, text):
    ev, seen, per_param, terms = [], set(), {}, set()
    for param, rx, base in RULES:
        if param == "customer_security_questionnaire" and page_type in ("pricing", "product"):
            continue  # feature tables describe what they SELL, not pressure they face
        if param in MULTI and page_type not in ("home", "customers", "product", "about"):
            continue
        for m in re.finditer(rx, text, re.I):
            if per_param.get(param, 0) >= MULTI.get(param, 2):
                break
            if param in MULTI:
                term = (param, m.group(0).lower())
                if term in terms: continue
                terms.add(term)
            snip = _snippet(text, m)
            if (param, snip) in seen and param not in MULTI:
                continue
            seen.add((param, snip))
            per_param[param] = per_param.get(param, 0) + 1
            conf = base
            if param == "enterprise_customers" and page_type == "customers":
                conf = 0.75
            if param in ("compliance_mention", "certification_held", "compliance_in_progress") and page_type in ("security", "trust"):
                conf = min(0.9, conf + 0.15)
            ev.append({"parameter": param, "evidence_text": snip, "source_url": url, "source_type": page_type,
                       "confidence": round(conf, 2), "matched": m.group(0)})
    if page_type == "careers":
        lines = {l.strip() for l in text.split("\n") if ROLE_WORDS.search(l) and len(l.split()) <= 14}
        if len(lines) >= 1:
            ev.append({"parameter": "open_roles", "evidence_text": f"{len(lines)} open-role lines listed on the careers page", "source_url": url,
                       "source_type": page_type, "confidence": 0.65 if len(lines) >= 5 else 0.4, "matched": str(len(lines))})
        for m in re.finditer(r"[^.\n]{0,80}\b(security|compliance|grc|trust|infosec|risk)\b[^.\n]{0,80}\b(engineer|manager|analyst|lead|officer|head|specialist|director)\b[^.\n]{0,40}", text, re.I):
            ev.append({"parameter": "hiring_compliance_security", "evidence_text": m.group(0).strip()[:300], "source_url": url,
                       "source_type": page_type, "confidence": 0.7, "matched": m.group(0)})
            break
        if re.search(r"open (?:positions|roles)|we.re hiring|join our team|current openings", text, re.I):
            ev.append({"parameter": "hiring_activity", "evidence_text": "Careers page lists open roles / hiring message", "source_url": url,
                       "source_type": page_type, "confidence": 0.6, "matched": ""})
    if page_type == "pricing" and re.search(r"enterprise", text, re.I) and re.search(r"contact sales|talk to sales|custom pricing|book a demo|contact us", text, re.I):
        ev.append({"parameter": "enterprise_pricing", "evidence_text": "Pricing page has an Enterprise tier (contact sales / custom pricing)", "source_url": url,
                   "source_type": page_type, "confidence": 0.6, "matched": ""})
    if page_type in ("security", "trust"):
        ev.append({"parameter": "security_program", "evidence_text": f"Public {page_type} page with {len(text)} chars of content", "source_url": url,
                   "source_type": page_type, "confidence": 0.6, "matched": ""})
    num = r"(\d{1,3}(?:,\d{3})+|\d{1,4})\+?"
    m = re.search(r"\b(?:we are|we're|our team of|a team of|our team has|we have grown to)\s+(?:now\s+)?(?:over |more than |about )?" + num + r"(?=\s*(?:employees|people|team members|teammates|strong))", text, re.I)
    if not m and page_type in ("about", "team", "careers"): m = re.search(r"\b" + num + r"\s+(?:employees|team members|teammates)\b", text, re.I)
    if m:
        ev.append({"parameter": "headcount", "evidence_text": m.group(0), "source_url": url, "source_type": page_type, "confidence": 0.6, "matched": m.group(1).replace(",", "")})
    if page_type in ("about", "team"):  # only the company's own people pages; homepage/customers hold testimonials
        for rx in (NAME + r"\s*[,–\-|:]?\s*" + ROLES + r"\b", ROLES + r"\s*[,–\-|:]\s*" + NAME):
            for m in re.finditer(rx, text):
                g = m.groups()
                name, role = (g[0], g[1]) if re.match(NAME, g[0]) and not re.match(ROLES, g[0]) else (g[1], g[0])
                if name.split()[0] in BAD_FIRST or name.split()[-1] in BAD_LAST:
                    continue
                if re.search(r"\b(former|ex-|previously|formerly|at)\s*$", text[max(0, m.start() - 20):m.start()], re.I) or re.match(r"\W*(?:at|@|of)\s", text[m.end():m.end() + 6], re.I):
                    continue
                ev.append({"parameter": "leadership", "evidence_text": f"{name} | {role}", "source_url": url, "source_type": page_type, "confidence": 0.7, "matched": m.group(0)})
    return ev


def _company_name(title, domain):
    stem = domain.split(".")[0].lower()
    if stem.isdigit() or domain.startswith("localhost"):
        stem = domain
    parts = [p.strip() for p in re.split(r"\s[|\-–—:·]\s|\|", title) if p.strip()]
    for p in parts:
        if stem in p.lower().replace(" ", ""):
            return p[:60]
    return stem.capitalize()


def _funding_from(evidence):
    for e in evidence:
        if e["parameter"] == "funding_stage":
            m = re.search(r"series [a-f]\b|pre-seed|seed round|nasdaq|nyse|publicly traded|ipo\b", e["evidence_text"], re.I)
            if m:
                return m.group(0).title()
    return None


def named_facts(evidence, tried):
    """The Evidence Map's questions as NAMED FIELDS. Filled-or-not is decided here in code, never by asking the model."""
    P = lambda name: [e for e in evidence if e["parameter"] == name]
    saas = "yes" if any(e["confidence"] >= 0.6 for e in P("b2b_saas")) else ("no" if P("b2c_signal") else "unknown")
    sec_read = any(t in tried and tried[t] for t in ("security", "trust"))
    certified = True if P("certification_held") else (False if sec_read else None)
    roles = [e for e in P("open_roles") if e["matched"].isdigit() and int(e["matched"]) >= 5]
    stage_known = bool(re.search(r"series [a-f]", " ".join(e["evidence_text"] for e in P("funding_stage")), re.I) or roles or P("enterprise_pricing"))
    return {"is_b2b_saas": saas, "already_certified": certified, "stage_evidence": stage_known}


def research_company(url, on_page=None, force=False):
    """Adaptive research. Returns structured result; writes companies + evidence rows. Cached for CACHE_DAYS unless force."""
    norm = scraper.normalize_url(url)
    if not norm:
        return {"ok": False, "status": "INVALID_URL", "error": f"Invalid URL: {url!r}", "url": url}
    db.init_db()
    root = norm if urlparse(norm).path in ("", "/") else f"{urlparse(norm).scheme}://{urlparse(norm).netloc}"
    domain = scraper.domain_of(root)
    existing = db.get_company_by_website(root)
    if existing and not force and existing.get("researched_at") and existing["research_status"] in ("OK", "PARTIAL"):
        try:
            age = datetime.utcnow() - datetime.fromisoformat(existing["researched_at"])
            if age < timedelta(days=CACHE_DAYS):
                cid = existing["company_id"]
                return {"ok": True, "company_id": cid, "url": root, "name": existing["name"], "description": existing["description"], "status": existing["research_status"],
                        "pages": [], "evidence": db.list_where("evidence", company_id=cid, status="FOUND"), "failures": [], "evidence_map": get_evidence_map(cid),
                        "cached": True, "age_days": age.days, "trace": json.loads(existing["research_trace"] or "[]"), "summarized_by": "cache"}
        except ValueError:
            pass
    cid = existing["company_id"] if existing else db.insert("companies", name=domain, website=root)
    with db.get_conn() as c:  # re-run replaces old evidence
        c.execute("DELETE FROM evidence WHERE company_id = ?", (cid,))

    pages, texts, evidence, failures, trace = [], {}, [], [], []
    tried = {}      # page_type -> fetched ok?
    done_urls, home, alt_links = set(), None, {}
    extra = {"n": 0}

    def fetch(ptype, path=None, counted=True):
        purl = path if (path or "").startswith("http") else root + (PAGES[ptype] if path is None else path)
        if purl in done_urls:
            return tried.get(ptype)
        done_urls.add(purl)
        if counted: extra["n"] += 1
        res = scraper.fetch_page(purl)
        pages.append({"page_type": ptype, "url": purl, "ok": res["ok"], "error_type": res["error_type"], "error": res["error"]})
        if on_page: on_page(ptype, res["ok"], res["error_type"])
        if not res["ok"]:
            failures.append({"parameter": "scrape_failure", "evidence_text": f"{res['error_type']}: {res['error']}", "source_url": purl, "source_type": ptype, "confidence": 0.0})
            tried[ptype] = tried.get(ptype, False)
            return False
        texts[ptype] = res["text"]; tried[ptype] = True
        evidence.extend(extract_signals(ptype, res["url"], res["text"]))
        return res

    home = fetch("home", counted=False)
    if home:
        trace.append("Fetched homepage")
        for et, hints in LINK_HINTS.items():
            for l in home["links"]:
                pth = urlparse(l).path.lower()
                if urlparse(l).netloc == urlparse(root).netloc and any(h in pth for h in hints):
                    alt_links[et] = urlparse(l).path.rstrip("/"); break

        def room(): return extra["n"] < MAX_EXTRA_QUALIFY

        def try_page(ptype):
            """Fixed path first; if it does not exist, the link the homepage itself points to."""
            if not room(): return False
            r = fetch(ptype)
            if not r and room() and ptype in alt_links and alt_links[ptype] != PAGES[ptype]:
                r = fetch(ptype, alt_links[ptype])
            return r

        stop = None
        f = named_facts(evidence, tried)
        if f["is_b2b_saas"] == "unknown":
            trace.append("Missing: is it B2B SaaS? → fetch /about (or /product)")
            try_page("about") or try_page("product")
            f = named_facts(evidence, tried)
        if f["is_b2b_saas"] == "no": stop = "Not B2B SaaS (consumer wording only): disqualified, stop"
        if not stop and f["already_certified"] is None:
            trace.append("Missing: already certified? → fetch /security (or /trust)")
            try_page("security") or try_page("trust")
            f = named_facts(evidence, tried)
            if not f["already_certified"] and not domain.startswith(("localhost", "127.")):   # certificates often live on a separate trust site
                trace.append("No certification on the main site → check the trust subdomain")
                done = dict(tried)
                if fetch("trust", f"https://trust.{domain}", counted=True) is False and "trust" not in done: tried.pop("trust", None)
                named = re.search(CERTS, texts.get("trust", ""), re.I)
                if named and re.search(r"SOC ?2|27001", named.group(0), re.I):
                    evidence.append({"parameter": "certification_held", "evidence_text": _snippet(texts["trust"], named), "source_url": f"https://trust.{domain}",
                                     "source_type": "trust", "confidence": 0.85, "matched": named.group(0)})
                f = named_facts(evidence, tried)
                if not f["already_certified"] and any(urlparse(l).path.rstrip("/") == "/enterprise" for l in home["links"]):
                    trace.append("Homepage links an Enterprise page → check it for certifications")
                    fetch("enterprise"); f = named_facts(evidence, tried)
            if f["already_certified"] is None: trace.append("Still unknown after 1 try: treated as NOT certified, flagged")
        if not stop and f["already_certified"]: stop = "Already certified: disqualified, stop"
        if not stop and not f["stage_evidence"]:
            trace.append("Missing: right stage? → fetch /careers, then /customers or /pricing (limit 2)")
            try_page("careers")
            f = named_facts(evidence, tried)
            if not f["stage_evidence"]: try_page("customers") or try_page("pricing")
            f = named_facts(evidence, tried)
            if not f["stage_evidence"]: trace.append("Stage still unknown after 2 tries: qualify at lower rank, flagged")
        if not stop and extra["n"] >= MAX_EXTRA_QUALIFY and (f["is_b2b_saas"] == "unknown"):
            trace.append("Fetch cap reached with a fact still missing: handed to a human")
        trace.append(stop or f"Qualification facts: {f}")
        if stop:
            trace.append(f"Stopped after {extra['n']} extra fetch(es): no more compute spent on this company")
        else:  # phase 2: only for companies that still qualify, evidence for the six scoring signals
            extra["n"] = 0
            for pt in ["customers", "careers", "about", "pricing"]:
                if extra["n"] >= MAX_EXTRA_SCORE: break
                if pt in tried or (pt == "security" and "trust" in tried and tried["trust"]): continue
                trace.append(f"Scoring evidence: fetch /{pt}")
                fetch(pt)
    else:
        trace.append("Homepage unreachable/blocked: stopped, logged for human review")

    status = "FAILED" if not home else ("PARTIAL" if [p for p in pages if not p["ok"] and p["error_type"] != "not_found"] else "OK")
    notes = "; ".join(f"{p['page_type']}: {p['error_type']}" for p in pages if not p["ok"]) or "all attempted pages fetched"

    name, desc, industry = (domain if domain.split(".")[0].isdigit() else domain.split(".")[0].capitalize()), None, None
    if home:
        name = _company_name(home["title"], domain)
        desc = home["desc"] or " ".join(home["text"].split("\n")[:2])[:400] or None
        if gemini_service.available():  # model sees ONLY cleaned text, capped (~2,000 tokens per page, 4 pages)
            combined = " ".join(f"[{k}] {v[:2000]}" for k, v in list(texts.items())[:4])
            js = gemini_service.generate_json(
                "Using ONLY the website text below, return JSON {\"name\": str, \"description\": str (<=2 sentences), \"industry\": str}. "
                "If something is not stated, use null. Do not add outside knowledge.\n\n" + combined)
            if isinstance(js, dict):
                name, desc, industry = js.get("name") or name, js.get("description") or desc, js.get("industry")
    db.update("companies", cid, name=name, description=desc, industry=industry, funding_stage=_funding_from(evidence), research_status=status,
              research_notes=notes, researched_at=datetime.utcnow().isoformat(timespec="seconds"), research_trace=json.dumps(trace))
    for e in evidence + failures:
        db.insert("evidence", company_id=cid, parameter=e["parameter"], evidence_text=e["evidence_text"], source_url=e["source_url"],
                  source_type=e["source_type"], confidence=e["confidence"], status="FAILED" if e["parameter"] == "scrape_failure" else "FOUND")
    return {"ok": home is not None, "company_id": cid, "url": root, "name": name, "description": desc, "status": status, "pages": pages,
            "evidence": evidence, "failures": failures, "evidence_map": get_evidence_map(cid), "trace": trace, "cached": False,
            "summarized_by": "gemini" if gemini_service.available() and home else "deterministic"}


def get_evidence_map(company_id):
    rows = db.list_where("evidence", company_id=company_id, order_by="confidence DESC")
    return [{"claim": f"{r['parameter']}: {r['evidence_text']}", "parameter": r["parameter"], "source_url": r["source_url"],
             "page_type": r["source_type"], "confidence": r["confidence"], "status": r["status"]} for r in rows]
