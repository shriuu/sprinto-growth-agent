"""Lead discovery: (1) load a company list from CSV/text, (2) AI-suggest companies from a description.
Neither adds anything to the pipeline by itself: the user selects what to run, and research verifies every site."""
import csv, io, json, re
from database import db
from services import scraper, gemini_service

URL_COLS = ["website", "url", "domain", "site", "company website", "web", "homepage"]
NAME_COLS = ["company", "name", "company name", "organization"]


def parse_company_list(raw):
    """raw: str or bytes (CSV with a website/url/domain column, or one URL per line).
    Returns dict(rows=[{name, website, status}], invalid=[...]). status: NEW / ALREADY_IN_APP / DUPLICATE."""
    text = raw.decode("utf-8-sig", errors="replace") if isinstance(raw, bytes) else (raw or "")
    items = []
    lines = [l for l in text.splitlines() if l.strip()]
    if lines and ("," in lines[0] or "\t" in lines[0]) and not re.match(r"^\s*https?://", lines[0]):
        rd = csv.DictReader(io.StringIO("\n".join(lines)), dialect=csv.Sniffer().sniff(lines[0], delimiters=",;\t"))
        cols = {(c or "").strip().lower(): c for c in (rd.fieldnames or [])}
        ucol = next((cols[c] for c in URL_COLS if c in cols), None)
        ncol = next((cols[c] for c in NAME_COLS if c in cols), None)
        if ucol is None:
            return {"rows": [], "invalid": [], "error": f"No website column found. Add a column named one of: {', '.join(URL_COLS[:4])}."}
        for r in rd:
            items.append(((r.get(ncol) or "").strip() if ncol else "", (r.get(ucol) or "").strip()))
    else:
        items = [("", l.strip().strip(",;")) for l in lines]
    rows, invalid, seen = [], [], set()
    for name, u in items:
        n = scraper.normalize_url(u)
        if not n:
            invalid.append(u); continue
        root = re.match(r"^(https?://[^/]+)", n).group(1)
        key = scraper.domain_of(root)
        status = "DUPLICATE" if key in seen else ("ALREADY_IN_APP" if db.get_company_by_website(root) else "NEW")
        seen.add(key)
        rows.append({"name": name, "website": root, "status": status})
    return {"rows": rows, "invalid": invalid}


def suggest_companies(criteria, n=10):
    """Returns dict(suggestions=[{name, website, why}], mode, note). Suggestions are NOT verified facts."""
    if not gemini_service.available():
        return {"suggestions": [], "mode": "none", "note": "Needs a Gemini key. Use the CSV/list upload instead."}
    base = (f"Find up to {n} real companies matching: {criteria}\nOnly include companies you are confident exist and have a public website. "
            "Do not invent companies or domains. Return ONLY a JSON array: [{\"name\": str, \"website\": str, \"why\": str (<=20 words)}].")
    text, srcs = gemini_service.generate_grounded(base)
    mode, note = "web_search", "From live web search. Still unverified: the research step checks each site."
    if text is None:
        err = gemini_service.last_error
        text = gemini_service.generate(base, temperature=0.3)
        mode, note = "model_memory", f"Live search unavailable ({err}). These come from the model's memory: they may be outdated or wrong. Research will verify each site."
    if text is None:
        return {"suggestions": [], "mode": "none", "note": f"Gemini failed: {gemini_service.last_error}"}
    m = re.search(r"\[.*\]", text, re.S)
    try: arr = json.loads(m.group(0)) if m else []
    except Exception: arr = []
    out, seen = [], set()
    for a in arr if isinstance(arr, list) else []:
        if not isinstance(a, dict): continue
        nu = scraper.normalize_url(str(a.get("website", "")))
        if not nu: continue
        root = re.match(r"^(https?://[^/]+)", nu).group(1)
        if root in seen: continue
        seen.add(root)
        out.append({"name": str(a.get("name", ""))[:80], "website": root, "why": str(a.get("why", ""))[:200],
                    "status": "ALREADY_IN_APP" if db.get_company_by_website(root) else "NEW"})
    return {"suggestions": out[:n], "mode": mode, "note": note, "sources": srcs[:5]}


# ───────────── Funding-news discovery (Session 2, Rubric 1: Series A-C, funded in the last 18 months)
import urllib.parse, xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import requests

NEWS_VERBS = r"(?:raises|raised|closes|secures|lands|bags|nabs|announces|gets|scores|banks)"
STAGE_RX = re.compile(r"(?<![-\w])Series\s+([ABC])\b", re.I)
AMOUNT_RX = re.compile(r"[$₹€£]\s?[\d.,]+\s?(?:M|Mn|million|B|billion|Cr|crore|k)?", re.I)


def _company_from_title(title):
    t = re.sub(r"\s+-\s+[^-]+$", "", title).strip()  # drop " - Source"
    m = re.match(rf"^(?:Exclusive:\s*|Breaking:\s*)?(.+?)\s+{NEWS_VERBS}\b", t, re.I)
    if not m: return None
    name = re.split(r"-based\s+", m.group(1))[-1].strip(" ,:'\"")
    if len(name) < 2 or len(name.split()) > 4 or name.lower().startswith(("the ", "why ", "how ", "this ")): return None
    return name


def _fetch_news(query):
    url = "https://news.google.com/rss/search?q=" + urllib.parse.quote(query) + "&hl=en-US&gl=US&ceid=US:en"
    r = requests.get(url, headers={"User-Agent": "Mozilla/5.0 (research prototype)"}, timeout=20)
    r.raise_for_status()
    return ET.fromstring(r.text).iter("item")


def _resolve_websites(rows):
    """Ask Gemini for each company's domain, then VERIFY by fetching the homepage and checking the name appears."""
    if not rows or not gemini_service.available(): return
    listing = "\n".join(f"- {r['name']}: {r['headline'][:120]}" for r in rows)
    js = gemini_service.generate_json("For each company below, return JSON {\"<name>\": \"<primary website domain>\" or null}. Use null unless you are confident. Do not guess.\n" + listing)
    if not isinstance(js, dict): return
    for r in rows:
        dom = js.get(r["name"])
        n = scraper.normalize_url(str(dom)) if dom else None
        if not n: continue
        root = re.match(r"^(https?://[^/]+)", n).group(1)
        res = scraper.fetch_page(root)
        token = re.sub(r"\W", "", r["name"].split()[0]).lower()
        if res["ok"] and token and token in re.sub(r"\W", "", (res["title"] + " " + res["text"][:600]).lower()):
            r["website"], r["verified"] = root, "✓ homepage matches name"
        else:
            r["website"], r["verified"] = root, "? unverified guess: check before running" if res["ok"] else "? site not readable"


def discover_from_news(keywords="", months=18, n=12):
    """Real, live discovery from public funding news (Google News RSS). Returns Series A-C announcements within `months`."""
    kw = keywords.strip()
    queries = [f'("Series A" OR "Series B" OR "Series C") raises SaaS {kw} when:{months * 30}d',
               f'raises Series security OR compliance OR enterprise software {kw} when:{months * 30}d']
    cutoff = datetime.now(timezone.utc) - timedelta(days=months * 30)
    found, err = {}, None
    for q in queries:
        try:
            for it in _fetch_news(q):
                title = it.findtext("title") or ""
                st = STAGE_RX.search(title)
                name = _company_from_title(title)
                if not st or not name or re.search(r"pre-series", title, re.I): continue
                try: when = parsedate_to_datetime(it.findtext("pubDate"))
                except Exception: continue
                if when < cutoff: continue
                src = it.find("source")
                row = {"name": name, "website": "", "stage": f"Series {st.group(1).upper()}", "funded": when.strftime("%Y-%m-%d"),
                       "amount": (AMOUNT_RX.search(title) or [""])[0], "headline": re.sub(r"\s+-\s+[^-]+$", "", title)[:140],
                       "source": src.text if src is not None else "", "verified": "", "news_link": it.findtext("link")}
                if name.lower() not in found or when > datetime.strptime(found[name.lower()]["funded"], "%Y-%m-%d").replace(tzinfo=timezone.utc):
                    found[name.lower()] = row
        except Exception as e:
            err = f"{type(e).__name__}"
    rows = sorted(found.values(), key=lambda r: r["funded"], reverse=True)[:n]
    _resolve_websites(rows)
    for r in rows:
        r["status"] = "ALREADY_IN_APP" if r["website"] and db.get_company_by_website(r["website"]) else ("NEW" if r["website"] else "NO_WEBSITE")
    note = (f"Live from Google News funding announcements (Series A-C, last {months} months): {len(rows)} companies. "
            "Website domains are Gemini guesses, each checked against the real homepage. Fix any '?' rows by typing the correct website, or untick them.")
    if err and not rows: note = f"News search failed ({err}). Try again or use the CSV upload."
    return {"suggestions": rows, "mode": "funding_news", "note": note}
