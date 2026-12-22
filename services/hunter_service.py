"""Hunter.io domain search (optional). Never invents contacts."""
import json
from pathlib import Path
import requests
from services import usage
from utils import config

last_error = None


def available():
    return config.hunter_enabled()


def _search(domain, limit=10):  # free plan caps results at 10 per search
    """Return list of dicts(name, position, email, confidence, verification) or None on failure/no key."""
    global last_error
    last_error = None
    if not available():
        return None
    try:
        r = requests.get("https://api.hunter.io/v2/domain-search",
                         params={"domain": domain, "limit": limit, "seniority": "executive,senior", "api_key": config.HUNTER_API_KEY}, timeout=20)
        if r.status_code != 200:
            try: detail = r.json()["errors"][0]["details"]
            except Exception: detail = ""
            last_error = f"Hunter HTTP {r.status_code}: {detail}"[:200]
            return None
        usage.record("Hunter", "domain search")
        out = []
        for e in r.json().get("data", {}).get("emails", []):
            name = " ".join(x for x in [e.get("first_name"), e.get("last_name")] if x)
            out.append({"name": name or None, "position": e.get("position") or "", "email": e.get("value"),
                        "confidence": (e.get("confidence") or 0) / 100.0,
                        "verification": (e.get("verification") or {}).get("status") or "unverified"})
        return out
    except Exception as ex:
        last_error = f"Hunter error: {type(ex).__name__}"
        return None


def account():
    """Free check (does not use a search credit). Returns dict(ok, used, available, error)."""
    if not available():
        return {"ok": False, "error": "no key"}
    try:
        r = requests.get("https://api.hunter.io/v2/account", params={"api_key": config.HUNTER_API_KEY}, timeout=15)
        if r.status_code != 200:
            return {"ok": False, "error": f"HTTP {r.status_code}"}
        sr = r.json()["data"]["requests"]["searches"]
        return {"ok": True, "used": sr.get("used"), "available": sr.get("available")}
    except Exception as e:
        return {"ok": False, "error": type(e).__name__}


CACHE = Path(__file__).resolve().parent.parent / "data" / "hunter_cache.json"


def domain_search(domain, limit=10):
    """Saved answer first: the free plan has few searches and the same domains are run again and again."""
    try: saved = json.loads(CACHE.read_text())
    except Exception: saved = {}
    if domain in saved and available(): return saved[domain]
    out = _search(domain, limit)
    if out is not None and available():
        saved[domain] = out
        try: CACHE.write_text(json.dumps(saved, indent=1))
        except OSError: pass
    return out
