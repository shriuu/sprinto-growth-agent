"""SQLite access: parameterized SQL, generic CRUD, auto-init."""
import sqlite3
from pathlib import Path
from utils import config
from database.models import SCHEMA, TABLES, PKS, MIGRATIONS


def get_conn():
    Path(config.DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(config.DB_PATH, timeout=30)      # the live run writes from several threads
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    with get_conn() as c:
        c.executescript(SCHEMA)
        for table, cols in MIGRATIONS.items():  # add columns to databases created by an older version
            have = {r["name"] for r in c.execute(f"PRAGMA table_info({table})")}
            for col, typ in cols.items():
                if col not in have:
                    c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")


def _check(table):
    if table not in TABLES:
        raise ValueError(f"unknown table {table}")


def _cols(conn, table):
    return {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}


def insert(table, **vals):
    _check(table)
    init_db()
    with get_conn() as c:
        vals = {k: v for k, v in vals.items() if k in _cols(c, table)}
        cols = ", ".join(vals)
        q = ", ".join("?" for _ in vals)
        cur = c.execute(f"INSERT INTO {table} ({cols}) VALUES ({q})", tuple(vals.values()))
        return cur.lastrowid


def get(table, row_id):
    _check(table)
    with get_conn() as c:
        r = c.execute(f"SELECT * FROM {table} WHERE {PKS[table]} = ?", (row_id,)).fetchone()
        return dict(r) if r else None


def update(table, row_id, **vals):
    _check(table)
    if not vals:
        return
    with get_conn() as c:
        vals = {k: v for k, v in vals.items() if k in _cols(c, table)}
        sets = ", ".join(f"{k} = ?" for k in vals)
        c.execute(f"UPDATE {table} SET {sets} WHERE {PKS[table]} = ?", (*vals.values(), row_id))


def delete(table, row_id):
    _check(table)
    with get_conn() as c:
        c.execute(f"DELETE FROM {table} WHERE {PKS[table]} = ?", (row_id,))


def query(sql, params=()):
    with get_conn() as c:
        return [dict(r) for r in c.execute(sql, params).fetchall()]


def list_where(table, order_by=None, **filters):
    _check(table)
    with get_conn() as c:
        cols = _cols(c, table)
        bad = [k for k in filters if k not in cols]
        if bad:
            raise ValueError(f"bad filter columns {bad}")
        where = " AND ".join(f"{k} = ?" for k in filters)
        sql = f"SELECT * FROM {table}" + (f" WHERE {where}" if where else "")
        if order_by:
            if order_by.split()[0] not in cols:
                raise ValueError("bad order_by")
            sql += f" ORDER BY {order_by}"
        return [dict(r) for r in c.execute(sql, tuple(filters.values())).fetchall()]


def count(table, **filters):
    return len(list_where(table, **filters))


def get_company_by_website(website):
    r = query("SELECT * FROM companies WHERE website = ?", (website,))
    return r[0] if r else None
