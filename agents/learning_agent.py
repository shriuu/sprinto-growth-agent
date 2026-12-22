"""Learning memory: detect recurring edit patterns, persist with recurrence+confidence, expose active preferences."""
import difflib, json, re
from database import db
from utils import config

RULES = {
    "generic_opening": "Open with a specific, verified detail about the company or recipient; avoid generic openers.",
    "pitch_too_early": "Do not pitch the product in the opening lines; lead with relevance to their situation.",
    "long_meeting_request": "Keep the meeting request to one short, low-friction sentence.",
    "unsupported_personalization": "Only reference facts present in the evidence; remove speculative praise or claims.",
    "excessive_length": "Keep emails short (about 90 words or fewer).",
}
PITCH = re.compile(r"sprinto|automat|platform|our (?:product|solution)|we help|we (?:offer|provide)", re.I)
UNSUPPORTED = re.compile(r"\d+\s?%|\b\d{3,}\b|congrat|impressive|love what|amazing|great work|recently (?:raised|launched)", re.I)


def _sents(t):
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", t or "") if s.strip()]


def _norm(s):
    return re.sub(r"\W+", " ", s.lower()).strip()


def detect_corrections(original, corrected):
    o, c = _sents(original), _sents(corrected)
    if _norm(original) == _norm(corrected):
        return []
    types, cn = [], {_norm(x) for x in c}
    removed = [(i, s) for i, s in enumerate(o) if _norm(s) not in cn]
    ow, cw = len(original.split()), len(corrected.split())
    if ow > 70 and cw < 0.75 * ow:
        types.append("excessive_length")
    body_o = [s for s in o if not re.match(r"^(hi|hello|dear)\b", s, re.I)]
    body_c = [s for s in c if not re.match(r"^(hi|hello|dear)\b", s, re.I)]
    if body_o and body_c and difflib.SequenceMatcher(None, _norm(body_o[0]), _norm(body_c[0])).ratio() < 0.6:
        types.append("generic_opening")
    if any(i <= 3 and PITCH.search(s) for i, s in removed):
        types.append("pitch_too_early")
    if o and c:
        lo, lc = len(o[-1].split()), len(c[-1].split())
        if lo > 14 and lc <= 0.65 * lo or (_norm(o[-1]) not in cn and lo > 14 and lc < lo):
            types.append("long_meeting_request")
    if any(UNSUPPORTED.search(re.sub(r'ISO ?27001|SOC ?2', '', s)) and i <= len(o) - 2 for i, s in removed):
        types.append("unsupported_personalization")
    return list(dict.fromkeys(types))


def _bump(rule_key, delta, before, after):
    rows = db.list_where("learning_memory", rule_key=rule_key)
    if rows:
        r = rows[0]
        rec = max(0, r["recurrence"] + delta)
        if rec == 0:
            db.delete("learning_memory", r["memory_id"]); return
        db.update("learning_memory", r["memory_id"], recurrence=rec, confidence=min(0.95, round(0.3 + 0.25 * (rec - 1), 2)),
                  example_before=before or r["example_before"], example_after=after or r["example_after"], updated_at=db.query("select datetime('now') t")[0]["t"])
    elif delta > 0:
        db.insert("learning_memory", correction_type=rule_key, original_text=before, corrected_text=after, learning_rule=RULES[rule_key],
                  recurrence=1, confidence=0.3, rule_key=rule_key, example_before=before, example_after=after)


def record_edit(email_id, original_text, corrected_text):
    """Log an edit, update memory. Re-saving the same email replaces its previous contribution (no double counting)."""
    prev = db.list_where("edit_log", email_id=email_id)
    for p in prev:
        for t in json.loads(p["detected_types"] or "[]"):
            _bump(t, -1, None, None)
        db.delete("edit_log", p["edit_id"])
    types = detect_corrections(original_text, corrected_text)
    snippet = lambda t: " ".join(t.split())[:240]
    for t in types:
        _bump(t, +1, snippet(original_text), snippet(corrected_text))
    db.insert("edit_log", email_id=email_id, original_text=original_text, corrected_text=corrected_text, detected_types=json.dumps(types))
    return types


def active_preferences():
    """Only rules seen at least LEARNING_MIN_RECURRENCE times are applied (one edit is not a universal preference)."""
    return [r for r in db.list_where("learning_memory", order_by="recurrence DESC") if r["recurrence"] >= config.LEARNING_MIN_RECURRENCE]
