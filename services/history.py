"""Earlier conversations, read back from the agent's own Gmail. The app's database is wiped by a restart or a new run; the mail is not."""
import email, imaplib, json, re, threading, time
from datetime import datetime, timedelta, timezone
from email.header import decode_header, make_header
from email.utils import parsedate_to_datetime
from services import mailbox as M
from utils import config

SCORE = "X-Sprinto-Disagreement"
RUN = "X-Sprinto-Run"
_seen = {}                          # Gmail uid -> message: each email is downloaded once


def recorded():
    """Scores for emails sent before the score travelled with the email: Message-ID -> score, only where it is known for certain."""
    try: return json.loads((config.ROOT / "data" / "recorded_scores.json").read_text())
    except (OSError, ValueError): return {}


def threads(messages):
    """Group mail into conversations by what answers what. Only conversations the agent started or answered are kept."""
    root = {}

    def find(i):
        while root.setdefault(i, i) != i: i = root[i]
        return i

    for m in messages:
        mine = str(m.get("Message-ID", "")).strip()
        for ref in f"{m.get('In-Reply-To', '')} {m.get('References', '')}".split(): root[find(mine)] = find(ref)
    groups, seen = {}, set()
    for m in messages:
        mid = str(m.get("Message-ID", "")).strip()
        if mid and mid not in seen: seen.add(mid); groups.setdefault(find(mid), []).append(m)
    out = []
    for group in groups.values():
        if not any(m.get(M.MARK) for m in group): continue                  # somebody else's mail: never shown
        group.sort(key=lambda m: parsedate_to_datetime(m["Date"]))
        first = group[0]
        subject = str(make_header(decode_header(first.get("Subject", ""))))
        known = recorded()
        score = next((s for m in group if (s := m.get(SCORE) or known.get(str(m.get("Message-ID", "")).strip()))), None)
        out.append({"run": next((str(m[RUN]) for m in group if m.get(RUN)), None), "ids": {str(m.get("Message-ID", "")).strip() for m in group}, "subject": M.TAG_RX.sub("", re.sub(r"^(re:\s*)+", "", subject, flags=re.I)).strip(), "when": parsedate_to_datetime(first["Date"]),
                    "score": score, "replies": sum(not m.get(M.MARK) for m in group),
                    "mids": [str(m.get("Message-ID", "")).strip() for m in group],
                    "messages": [("Agent" if m.get(M.MARK) else "Prospect", parsedate_to_datetime(m["Date"]), M.strip_quoted(M._text_of(m))) for m in group]})
    return sorted(out, key=lambda t: t["when"], reverse=True)


def company_of(conv, names):
    """Which company a conversation is about: the first known name in its subject, else in its first email."""
    for text in (conv["subject"], conv["messages"][0][2]):
        hits = [(m.start(), n) for n in names for m in [re.search(rf"\b{re.escape(n)}\b", text, re.I)] if m]
        if hits: return min(hits)[1]
    return conv["subject"]


def by_company(convs, names):
    """One entry per company, all its emails in time order, so nothing is listed twice."""
    groups = {}
    for c in convs: groups.setdefault(company_of(c, names).lower(), (company_of(c, names), []))[1].append(c)
    out = []
    for name, group in groups.values():
        messages = sorted((x for c in group for x in c["messages"]), key=lambda x: x[1])
        scores = [c["score"] for c in sorted(group, key=lambda c: c["when"]) if c["score"] is not None]
        out.append({"company": name, "when": messages[-1][1], "messages": messages, "replies": sum(c["replies"] for c in group),
                    "score": scores[-1] if scores else None})
    return sorted(out, key=lambda c: c["when"], reverse=True)


def not_shown(convs, shown):
    """Conversations already on screen in this run are not listed a second time."""
    return [c for c in convs if not c["ids"] & set(shown)]


def latest(convs, names):
    """Only the newest conversation with each company: repeated test runs would otherwise stack the same emails."""
    out = {}
    for c in sorted(convs, key=lambda c: c["messages"][-1][1], reverse=True): out.setdefault(company_of(c, names).lower(), c)
    return list(out.values())


def contacted():
    """Names of companies the agent has ever emailed, from its own Gmail. Empty until the mailbox has been read."""
    convs, _ = threads_so_far()
    names = known_names() if convs else []
    return {company_of(c, names).lower() for c in convs}


def known_names():
    from database import db
    from services import runner
    stems = {u.split(".")[0].capitalize() for u in runner.TARGETS} - {"Cal", "Plain", "Loops", "Dub"}      # also ordinary words
    return sorted(stems | {c["name"] for c in db.list_where("companies") if c["name"]} | {"openstatus"}, key=len, reverse=True)


def load(days=200):
    """(conversations, problem). Read-only: nothing in the mailbox is changed."""
    if not M.configured(): return [], "Gmail is not connected"
    try:
        box = imaplib.IMAP4_SSL("imap.gmail.com", 993, timeout=60)
        try:
            box.login(config.GMAIL_ADDRESS, config.GMAIL_APP_PASSWORD)
            box.select('"[Gmail]/All Mail"', readonly=True)
            since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%d-%b-%Y")
            ids = box.uid("search", None, f'(SINCE {since} SUBJECT "[SG-")')[1][0].split()[-1500:]
            new = [i for i in ids if i not in _seen]
            data = box.uid("fetch", b",".join(new), "(BODY.PEEK[])")[1] if new else []       # one request for all the new ones
            for i, part in zip(new, [p for p in data if isinstance(p, tuple)]):
                uid = re.search(rb"UID (\d+)", part[0])
                _seen[uid[1] if uid else i] = email.message_from_bytes(part[1])
        finally:
            try: box.logout()
            except Exception: pass
        found = threads([_seen[i] for i in ids if i in _seen])
        return found, None
    except Exception as e:
        return [], f"Could not read the mailbox: {type(e).__name__}"


_cache = {"at": 0.0, "convs": [], "problem": None, "busy": False}


def _refresh():
    try:
        convs, problem = load()
        if not problem: _cache["convs"] = convs                  # a failed read keeps what was already shown
        _cache["problem"] = problem
    finally:
        _cache.update(at=time.time(), busy=False)


def threads_so_far():
    """(every conversation read so far, still loading). Never waits on Gmail: it is read in the background, at most every ten minutes."""
    if not _cache["busy"] and time.time() - _cache["at"] > 600:
        _cache["busy"] = True
        threading.Thread(target=_refresh, daemon=True).start()
    return _cache["convs"], _cache["busy"] and not _cache["at"]


def earlier(shown, days=3):
    """(one entry per company for the last few days, still loading)."""
    convs, loading = threads_so_far()
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    convs = [c for c in not_shown(convs, shown) if c["messages"][-1][1] > cutoff]
    names = known_names() if convs else []
    return (by_company(latest(convs, names), names) if convs else []), loading
