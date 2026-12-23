"""Tavily discovery with faked search results: only companies with a verified homepage get through."""
import os, tempfile
os.environ["SPRINTO_DB_PATH"] = tempfile.mktemp(suffix=".db")
from database import db
from services import tavily_service as T, gemini_service as G, scraper
from agents import discovery_agent as D
db.init_db()


def fake_search(q, max_results=10, **kw):
    if "official website" in q:
        return [{"title": "x", "url": "https://www.linkedin.com/company/acme"}, {"title": "Acme", "url": "https://acme.io/about"}] if q.startswith("Acme") else [{"title": "?", "url": "https://other.example/x"}]
    return [{"title": "Acme raises $12M Series A", "url": "https://news.example/acme", "content": "B2B software"},
            {"title": "Ghostly raises Series B", "url": "https://news.example/g", "content": ""}]


T.search, G.available = fake_search, lambda: True
G.generate_json = lambda prompt: [{"name": "Acme", "line": 0}, {"name": "Ghostly", "line": 1}, {"name": "Invented", "line": 0}]
scraper.fetch_page = lambda u: {"ok": True, "title": "Acme" if "acme" in u else "Something else", "text": ""}
got = D.discover_with_tavily()
assert [r["website"] for r in got] == ["https://acme.io"], got
assert got[0]["news_link"] == "https://news.example/acme"
assert D.discover_with_tavily(skip=["https://acme.io"]) == [] and D.discover_with_tavily(skip=["acme.io"]) == []
assert D._domain_is("Reco", "reco.ai") and D._domain_is("Together AI", "together.ai") and D._domain_is("Acme", "getacme.com")
assert not D._domain_is("Reco", "recodemand.com") and not D._domain_is("Centralize", "centralize.es")
print("ok tavily discovery keeps only verified companies")

# keeps searching until it has as many as asked for
T.search = lambda q, max_results=10, **kw: ([{"title": q, "url": "https://" + q.split()[0].lower() + ".com/"}] if "official website" in q
                                           else [{"title": f"Co{D.QUERIES.index(q)} raises Series A", "url": "https://news.example/n", "content": ""}])
G.generate_json = lambda prompt: [{"name": line.split()[1], "line": int(line.split(".")[0])} for line in prompt.splitlines() if " raises Series A" in line and line[0].isdigit()]
scraper.fetch_page = lambda u: {"ok": True, "title": u.split("//")[1].split(".")[0], "text": ""}
got = D.discover_with_tavily(n=5)
assert len(got) == 5 and len({r["website"] for r in got}) == 5, got
print("ok searches again until five new companies are found")
