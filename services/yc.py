"""Business-software companies from the Y Combinator directory, read from its free public mirror (github.com/yc-oss/api, rebuilt daily).
Only the website is taken from here: every company is still researched and scored from its own pages."""
import re
import requests
from services.scraper import domain_of

URL = "https://yc-oss.github.io/api/companies/all.json"
SIZE = (5, 1000)
# handling money, health or staff data gets a company asked for SOC 2 or ISO 27001; being hired by enterprises does too
LIKELY = re.compile(r"\bai\b|artificial intelligence|machine learning|llm|agent|agency|fintech|finance|bank|payment|health|medical|insur|hr\b|recruit|payroll|legal|enterprise|analytics|customer|sales|workflow|saas|api", re.I)
VENDOR = re.compile(r"secur|complian|soc ?2|audit", re.I)      # they sell it, so they are rarely prospects
last_error = None


def candidates(rows):
    """Active business-software companies of any year with a website, likeliest first. Consumer companies are left out."""
    ok = [r for r in rows if r.get("status") == "Active" and r.get("website") and SIZE[0] <= (r.get("team_size") or 0) <= SIZE[1]
          and r.get("industry") != "Consumer"]
    def text_of(r): return " ".join([str(r.get("one_liner", "")), str(r.get("subindustry", "")), " ".join(r.get("tags") or [])])
    ok = [r for r in ok if not VENDOR.search(text_of(r))]
    def rank(r):
        text = text_of(r)
        return (len(set(m.lower() for m in LIKELY.findall(text))), bool(r.get("isHiring")), r.get("team_size") or 0)
    return sorted(ok, key=rank, reverse=True)


def find(n=12, skip=()):
    """Up to n new websites; empty if the list cannot be read (last_error says why)."""
    global last_error
    try:
        r = requests.get(URL, timeout=30)
        r.raise_for_status()
        rows, last_error = r.json(), None
    except Exception as e:
        last_error = f"Y Combinator list: {type(e).__name__}"; return []
    seen, out = {domain_of(u) for u in skip}, []
    for row in candidates(rows):
        d = domain_of(row["website"])
        if d and d not in seen: seen.add(d); out.append({"name": row["name"], "website": row["website"]})
        if len(out) == n: break
    return out
