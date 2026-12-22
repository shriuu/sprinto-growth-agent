"""Session 3 feedback loop: Act -> Signal -> Capture -> Store -> Retrieve -> Apply, plus the disagreement score.
A correction is ONE record with three parts: what the system produced, what the human sent instead, and the context that says when it applies."""
import difflib, json, math, re
from collections import Counter
from datetime import datetime
from database import db
from services import gemini_service

SEGMENT_WORDS = {"fintech": r"fintech|bank|payment|lending|insur", "healthtech": r"health|clinic|patient|pharma|medical",
                 "security": r"security|cyber|identity|compliance", "devtools": r"developer|api|devops|engineering|infrastructure|open.?source",
                 "hr/finance ops": r"hr |payroll|accounting|finance|invoice|expense"}
SCORE_FLOOR = 0.35      # below this, pass NOTHING to the drafter
TOP_K = 5
MIN_N, FLAG_AT = 5, 40   # show the disagreement score only after N outputs; flag when it goes above this


def segment_of(co):
    txt = " ".join(str(co.get(k) or "") for k in ("industry", "description", "name")).lower()
    for seg, rx in SEGMENT_WORDS.items():
        if re.search(rx, txt): return seg
    return "other"


def _context(email):
    co, ct = db.get("companies", email["company_id"]), db.get("contacts", email["contact_id"]) if email.get("contact_id") else None
    m = re.match(r"\[([a-z_]+)", email.get("personalization_evidence") or "")
    ctx = {"stage": co.get("funding_stage") or "unknown", "segment": segment_of(co), "trigger_signal": m.group(1) if m else "none",
           "contact_role": (ct or {}).get("designation") or "unknown"}
    ctx["situation"] = (f"stage {ctx['stage']}; segment {ctx['segment']}; trigger {ctx['trigger_signal']}; recipient {ctx['contact_role']}; "
                        f"company {co.get('name')}: {(co.get('description') or '')[:200]}")
    return ctx


def change_pct(a, b):
    """Share of text changed (word level), 0-100."""
    return round((1 - difflib.SequenceMatcher(None, (a or "").split(), (b or "").split()).ratio()) * 100, 1)


def record_decision(email_id, decision, why="", final_subject=None, final_body=None):
    """Capture + Store. decision: APPROVED / EDITED / REJECTED. One record per email: a later decision replaces the earlier one."""
    em = db.get("emails", email_id)
    prev = db.list_where("corrections", email_id=email_id)
    if decision == "APPROVED" and prev and prev[0]["decision"] == "EDITED":
        return prev[0]["correction_id"]          # approving an already-edited draft keeps the correction
    fb = final_body if final_body is not None else em["body"]
    fs = final_subject if final_subject is not None else em["subject"]
    pct = change_pct(em["original_body"], fb)
    if decision == "REJECTED": kind, dis = "REJECTED", 100.0
    elif pct == 0 and fs == em["original_subject"]: kind, dis = "APPROVED_UNTOUCHED", 0.0
    else: kind, dis = "EDITED", max(pct, 1.0)
    ctx = _context(em)
    emb = gemini_service.embed(ctx["situation"] + " " + (why or ""))
    vals = dict(email_id=email_id, company_id=em["company_id"], decision=kind, generated_subject=em["original_subject"], generated_body=em["original_body"],
                final_subject=fs, final_body=fb, change_pct=pct, disagreement=dis, why=why or "", embedding=json.dumps(emb) if emb else None, **ctx)
    if prev:
        db.update("corrections", prev[0]["correction_id"], created_at=datetime.utcnow().isoformat(sep=" ", timespec="seconds"), **vals); return prev[0]["correction_id"]
    return db.insert("corrections", **vals)


# ── Retrieve: the two searchers (word matcher + meaning matcher), filtered by segment, reranked by recency
def _tok(t): return re.findall(r"[a-z0-9]+", (t or "").lower())


STOP = {"stage", "segment", "trigger", "recipient", "company", "the", "and", "for", "of", "a", "to", "in", "is", "with", "unknown", "none", "other"}


def _keyword_scores(query, docs):
    """The 'word matcher': share of the query's (idf-weighted) terms that appear in each past situation, 0-1.
    Absolute, not scaled to the best document, so an unrelated situation scores ~0 and the floor can reject it."""
    q = {w for w in _tok(query) if w not in STOP and len(w) > 2}
    N = max(len(docs), 1)
    toks = [set(_tok(d)) for d in docs]
    idf = {w: math.log(1 + (N + 1) / (1 + sum(1 for t in toks if w in t))) for w in q}
    tot = sum(idf.values()) or 1
    return [sum(idf[w] for w in q if w in t) / tot for t in toks]


def _cos(a, b):
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(x * x for x in b))
    return sum(x * y for x, y in zip(a, b)) / (na * nb) if na and nb else 0.0


def retrieve(company_id, contact_id, k=TOP_K, floor=SCORE_FLOOR):
    """Top-k most similar past CORRECTIONS (edited/rejected only). Returns [] when nothing clears the floor."""
    co = db.get("companies", company_id)
    ct = db.get("contacts", contact_id) if contact_id else None
    fake = {"company_id": company_id, "contact_id": contact_id, "personalization_evidence": ""}
    ctx = _context(fake)
    cands = [c for c in db.list_where("corrections") if c["decision"] in ("EDITED", "REJECTED") and c["company_id"] != company_id]
    seg = [c for c in cands if c["segment"] == ctx["segment"]]
    cands = seg or cands                            # filter by segment first; if the segment has none yet, widen
    if not cands: return []
    qtext = ctx["situation"]
    docs = [(c["situation"] or "") + " " + (c["why"] or "") for c in cands]
    kw = _keyword_scores(qtext, docs)
    qv = gemini_service.embed(qtext) if any(c["embedding"] for c in cands) else None
    out = []
    for c, k_s in zip(cands, kw):
        sem = _cos(qv, json.loads(c["embedding"])) if qv and c["embedding"] else None
        score = 0.5 * k_s + 0.5 * sem if sem is not None else k_s
        if score < floor: continue
        age = (datetime.utcnow() - datetime.fromisoformat(c["created_at"])).days
        out.append({**c, "score": round(score, 3), "keyword": round(k_s, 3), "semantic": None if sem is None else round(sem, 3),
                    "rank_score": score / (1 + max(age, 0) / 90)})   # rerank: favour recent corrections (lessons go stale)
    out.sort(key=lambda c: -c["rank_score"])
    return out[:k]


def examples_for_prompt(items):
    """Apply: the retrieved records are EVIDENCE (what was drafted in similar situations, and what the human sent), not rules."""
    blocks = []
    for i, c in enumerate(items, 1):
        fin = "[the human REJECTED this draft]" if c["decision"] == "REJECTED" else c["final_body"]
        blocks.append(f"Example {i} (situation: {c['situation'][:160]})\nSystem drafted:\n{c['generated_body']}\nHuman sent instead:\n{fin}\nWhy: {c['why'] or '(no reason given)'}")
    return "\n\n".join(blocks)


# ── Measure: the disagreement score
def disagreement_report(group_by="segment", min_n=MIN_N, flag_at=FLAG_AT):
    rows = db.list_where("corrections")
    n = len(rows)
    overall = {"n": n, "edit_frequency": 0.0, "avg_change_pct_of_edited": 0.0, "rejection_rate": 0.0, "score": None}
    if n:
        edited = [r for r in rows if r["decision"] == "EDITED"]
        overall.update(edit_frequency=round(100 * len(edited) / n, 1), rejection_rate=round(100 * sum(r["decision"] == "REJECTED" for r in rows) / n, 1),
                       avg_change_pct_of_edited=round(sum(r["change_pct"] for r in edited) / len(edited), 1) if edited else 0.0)
        if n >= min_n: overall["score"] = round(sum(r["disagreement"] for r in rows) / n, 1)
    groups = {}
    for r in rows:
        wk = datetime.fromisoformat(r["created_at"]).strftime("%G-W%V")
        groups.setdefault((r[group_by] or "unknown", wk), []).append(r["disagreement"])
    table = [{group_by: g, "week": w, "outputs": len(v), "disagreement": round(sum(v) / len(v), 1) if len(v) >= min_n else None,
              "status": ("⚠ above %d: keep human review" % flag_at if sum(v) / len(v) > flag_at else "ok") if len(v) >= min_n else f"not enough data ({len(v)}/{min_n})"}
             for (g, w), v in sorted(groups.items())]
    return {"overall": overall, "table": table, "min_n": min_n, "flag_at": flag_at}
