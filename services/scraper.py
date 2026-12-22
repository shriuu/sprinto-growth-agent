"""Polite, failure-aware public-page fetcher. Never bypasses CAPTCHAs, logins, paywalls or bot checks."""
import re, time
from urllib.parse import urlparse, urljoin
from urllib import robotparser
import requests
from bs4 import BeautifulSoup
from utils import config

_robots = {}
_last_hit = {}
BOT_MARKERS = ["captcha", "verify you are human", "are you a robot", "just a moment", "attention required", "access denied", "unusual traffic"]
LOGIN_MARKERS = ["log in to continue", "sign in to continue", "please log in", "please sign in", "login required"]


def normalize_url(url):
    """Return a clean https://host URL or None if invalid."""
    url = (url or "").strip()
    if not url or " " in url:
        return None
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    p = urlparse(url)
    host = p.hostname or ""
    if not host or not ("." in host or host == "localhost" or re.match(r"^\d+\.\d+\.\d+\.\d+$", host)):
        return None
    return f"{p.scheme.lower()}://{p.netloc.lower()}{p.path.rstrip('/')}"


def domain_of(url):
    host = urlparse(url).hostname or ""
    return host[4:] if host.startswith("www.") else host


def _allowed(url):
    p = urlparse(url)
    origin = f"{p.scheme}://{p.netloc}"
    if origin not in _robots:
        rp = robotparser.RobotFileParser()
        try:
            r = requests.get(origin + "/robots.txt", timeout=config.REQUEST_TIMEOUT, headers={"User-Agent": config.USER_AGENT})
            rp.parse(r.text.splitlines() if r.status_code == 200 else [])
        except requests.RequestException:
            rp.parse([])
        _robots[origin] = rp
    return _robots[origin].can_fetch(config.USER_AGENT, url)


MODEL_CHARS = 8000  # ~2,000 tokens: the most page text ever sent to a model
KEEP_RX = re.compile(r"saas|b2b|platform|for (?:teams|business|enterprise|compan)|demo|trusted by|customers|soc ?2|iso ?/?(?:iec )?27001|gdpr|hipaa|pci|series [a-f]\b|raised|hiring|open (?:roles|positions)|enterprise|security|compliance|founder|ceo|cto|ciso|head of", re.I)
BLOCK_TAGS = ["h1", "h2", "h3", "h4", "p", "li", "blockquote", "dd", "dt", "figcaption", "td", "summary"]


def clean_text(soup):
    """Session 2 cleaning rules: drop navigation/footers/cookie banners (removed above), drop blocks under 8 words
    (unless they carry a compliance/stage keyword), drop duplicates. Falls back to line-split text for div-only sites."""
    def keep(t, heading=False):
        n = len(t.split())
        return n >= 8 or (heading and n >= 2) or (n >= 3 and KEEP_RX.search(t))
    seen, out = set(), []
    for el in soup.find_all(BLOCK_TAGS):
        t = re.sub(r"\s+", " ", el.get_text(" ", strip=True))
        if t and t not in seen and keep(t, el.name.startswith("h")):
            seen.add(t); out.append(t)
    if sum(map(len, out)) < 400:  # div/span-only markup: use text nodes instead
        for t in (re.sub(r"\s+", " ", x).strip() for x in soup.get_text("\n").split("\n")):
            if t and t not in seen and keep(t):
                seen.add(t); out.append(t)
    return "\n".join(out)


def fail(url, error_type, msg, status=None):
    return {"url": url, "ok": False, "status": status, "text": "", "model_text": "", "title": "", "desc": "", "links": [], "error_type": error_type, "error": msg}


def fetch_page(url):
    """Fetch one page. Returns dict(ok, text, title, error_type, error). ok=False is a failure, never evidence."""
    if not _allowed(url):
        return fail(url, "robots_disallowed", "Disallowed by robots.txt; skipped")
    host = urlparse(url).netloc
    wait = config.REQUEST_DELAY_SEC - (time.time() - _last_hit.get(host, 0))
    if wait > 0:
        time.sleep(wait)
    _last_hit[host] = time.time()
    try:
        r = requests.get(url, timeout=config.REQUEST_TIMEOUT, headers={"User-Agent": config.USER_AGENT, "Accept": "text/html,*/*;q=0.5"}, allow_redirects=True)
    except requests.exceptions.Timeout:
        return fail(url, "timeout", "Request timed out")
    except requests.RequestException as e:
        return fail(url, "network_error", f"{type(e).__name__}: {str(e)[:120]}")
    s = r.status_code
    if s == 429:
        return fail(url, "rate_limited", "HTTP 429 rate limited; not retrying aggressively", s)
    if s in (401, 403, 999):
        return fail(url, "blocked", f"HTTP {s}: access restricted (login wall or bot protection); not bypassed", s)
    if s == 404 or s == 410:
        return fail(url, "not_found", f"HTTP {s}: page does not exist", s)
    if s >= 400:
        return fail(url, "http_error", f"HTTP {s}", s)
    ctype = r.headers.get("Content-Type", "")
    if "html" not in ctype.lower() and "text" not in ctype.lower():
        return fail(url, "non_text", f"Non-text content ({ctype or 'unknown'})", s)
    soup = BeautifulSoup(r.text, "html.parser")
    title = (soup.title.string or "").strip() if soup.title and soup.title.string else ""
    md = soup.find("meta", attrs={"name": "description"}) or soup.find("meta", attrs={"property": "og:description"})
    desc = (md.get("content") or "").strip() if md else ""
    links = [urljoin(r.url, a["href"]) for a in soup.find_all("a", href=True)]
    for t in soup(["script", "style", "noscript", "svg", "iframe", "nav", "footer", "header", "aside", "form", "button", "select"]):
        t.decompose()
    for t in soup.find_all(attrs={"class": re.compile(r"cookie|consent|gdpr-banner", re.I)}) + soup.find_all(attrs={"id": re.compile(r"cookie|consent", re.I)}):
        t.decompose()
    text = clean_text(soup)
    head = "\n".join(x for x in (title, desc) if x)  # the title/meta description state what the company is
    text = (head + "\n" + text) if head and head not in text else text
    low = (title + " " + text[:1500]).lower()
    if any(m in low for m in BOT_MARKERS) and len(text) < 1500:
        return fail(url, "bot_detection", "Bot-detection / challenge page detected; not bypassed", s)
    if any(m in low for m in LOGIN_MARKERS) and len(text) < 1500:
        return fail(url, "login_wall", "Login wall detected; not bypassed", s)
    if len(text) < 200:
        return fail(url, "empty_or_js_only", f"Only {len(text)} chars of text; likely JavaScript-rendered or empty", s)
    return {"url": r.url, "ok": True, "status": s, "text": text[:30000], "model_text": text[:MODEL_CHARS], "title": title, "desc": desc, "links": links, "error_type": None, "error": None}
