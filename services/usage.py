"""What each paid service was asked to do, so the Cost tab can add it up. Never lets counting break a call."""
from database import db

# list prices in US dollars; editable on the Cost tab, check them against the provider's current page
PRICES = {"gpt-4o-mini": (0.15, 0.60), "gpt-4.1-mini": (0.40, 1.60)}      # per million tokens: input, output


def record(provider, model="", in_tokens=0, out_tokens=0):
    try: db.insert("usage", provider=provider, model=model, in_tokens=int(in_tokens or 0), out_tokens=int(out_tokens or 0))
    except Exception: pass


def totals():
    return db.query("select provider, model, count(*) calls, sum(in_tokens) in_tokens, sum(out_tokens) out_tokens from usage group by provider, model order by provider")
