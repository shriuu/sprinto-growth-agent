"""Load the researched shortlist into an empty database (a fresh deployment has no disk history)."""
import json
from pathlib import Path
from database import db

SEED = Path(__file__).resolve().parent.parent / "data" / "seed.json"


def load_if_empty():
    db.init_db()
    if db.count("companies") or not SEED.exists(): return
    data = json.loads(SEED.read_text())
    with db.get_conn() as c:
        for table in ("companies", "contacts", "evidence", "emails"):
            for row in data.get(table, []):
                c.execute(f"insert into {table} ({','.join(row)}) values ({','.join('?' * len(row))})", list(row.values()))
