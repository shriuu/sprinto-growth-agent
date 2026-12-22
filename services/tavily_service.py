"""Tavily web search: live results with their source links."""
import requests
from utils import config
from services import usage

last_error = None


def available(): return bool(config.TAVILY_API_KEY)


def search(query, max_results=10, **extra):
    """List of {title, url, content}; empty on any failure (last_error says why)."""
    global last_error
    if not available(): return []
    try:
        r = requests.post("https://api.tavily.com/search", headers={"Authorization": f"Bearer {config.TAVILY_API_KEY}"},
                          json={"query": query, "max_results": max_results, **extra}, timeout=30)
        if r.status_code != 200:
            last_error = f"Tavily HTTP {r.status_code}"; return []
        last_error = None
        usage.record("Tavily", "search")
        return [x for x in r.json().get("results", []) if x.get("url")]
    except Exception as e:
        last_error = f"Tavily error: {type(e).__name__}"; return []
