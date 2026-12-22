"""What each paid service was asked to do, so the Cost tab can add it up. Never lets counting break a call."""
from database import db

# list prices in US dollars; editable on the Cost tab, check them against the provider's current page
PRICES = {"gpt-4o-mini": (0.15, 0.60), "gpt-4.1-mini": (0.40, 1.60)}      # per million tokens: input, output


def _conn():
    """Makes its own table: a server that reloaded new code may still hold the old database layout."""
    c = db.get_conn()
    c.execute("CREATE TABLE IF NOT EXISTS usage (usage_id INTEGER PRIMARY KEY AUTOINCREMENT, provider TEXT, model TEXT, in_tokens INTEGER, out_tokens INTEGER, created_at TEXT DEFAULT CURRENT_TIMESTAMP)")
    return c


def record(provider, model="", in_tokens=0, out_tokens=0):
    try:
        with _conn() as c: c.execute("INSERT INTO usage (provider, model, in_tokens, out_tokens) VALUES (?, ?, ?, ?)", (provider, model, int(in_tokens or 0), int(out_tokens or 0)))
    except Exception: pass


def totals():
    with _conn() as c:
        return [dict(r) for r in c.execute("select provider, model, count(*) calls, sum(in_tokens) in_tokens, sum(out_tokens) out_tokens from usage group by provider, model order by provider")]
