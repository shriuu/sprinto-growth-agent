"""Reply Management Agent: classify pasted replies, recommend next action. Never sends anything."""
import re
from datetime import date, timedelta
from database import db
from services import gemini_service

CATS = ["INTERESTED", "NOT INTERESTED", "FOLLOW UP LATER", "OUT OF OFFICE", "REQUEST FOR INFORMATION", "WRONG PERSON / REFERRAL", "UNCLEAR"]
RX = {
    "OUT OF OFFICE": r"out of (?:the )?office|automatic reply|auto-?reply|on (?:annual )?leave|away (?:until|from)|i am currently away|will return on|limited access to email",
    "NOT INTERESTED": r"not interested|no thanks|no,? thank you|unsubscribe|remove me|stop (?:emailing|contacting)|do not contact|don'?t contact|not a (?:fit|priority)|not looking",
    "WRONG PERSON / REFERRAL": r"wrong person|not the right person|right person (?:would|is)|reach out to|forward(?:ed|ing)? (?:this|your)|someone else|looping in|cc'?ing|best contact|handled by",
    "FOLLOW UP LATER": r"follow up (?:in|after|next)|reach out (?:again )?(?:in|after|next)|circle back|check back|not (?:right )?now|next (?:quarter|month|year)|after (?:the )?(?:holidays|audit|launch|q[1-4])|(?:later|in) (?:this|next) (?:year|quarter)",
    "REQUEST FOR INFORMATION": r"pricing|how much|more (?:info|information|details)|send (?:me |over )?(?:some |the )?(?:info|details|deck|materials)|case stud|brochure|how does (?:it|this) work|what (?:does|is|are)|can you share",
    "INTERESTED": r"interested|sounds (?:good|great|interesting)|let'?s (?:talk|chat|connect|schedule)|happy to (?:chat|talk|connect)|book a (?:time|call)|works for me|i'?m available|would love to|yes\b|set up a (?:call|meeting)",
}
MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"]


def parse_follow_up_date(text, today=None):
    today = today or date.today()
    t = text.lower()
    m = re.search(r"\b(20\d\d)-(\d\d)-(\d\d)\b", t)
    if m:
        try: return date(int(m[1]), int(m[2]), int(m[3])).isoformat()
        except ValueError: pass
    m = re.search(r"in (\d+|a|one|two|three) (day|week|month)s?", t)
    if m:
        n = {"a": 1, "one": 1, "two": 2, "three": 3}.get(m[1]) or int(m[1])
        return (today + timedelta(days=n * {"day": 1, "week": 7, "month": 30}[m[2]])).isoformat()
    if "next week" in t: return (today + timedelta(days=7)).isoformat()
    if "next month" in t: return (today + timedelta(days=30)).isoformat()
    if "next quarter" in t: return (today + timedelta(days=90)).isoformat()
    for i, mon in enumerate(MONTHS, 1):
        if re.search(rf"\b(?:in|after|until|around|early|mid|late|by)\s+{mon}\b", t):
            y = today.year + (1 if i < today.month else 0)
            return date(y, i, 1).isoformat()
    return None


def _deterministic(text):
    t = text.lower()
    order = ["OUT OF OFFICE", "NOT INTERESTED", "WRONG PERSON / REFERRAL", "FOLLOW UP LATER", "REQUEST FOR INFORMATION", "INTERESTED"]  # priority
    hits = [c for c in order if re.search(RX[c], t)]
    if "NOT INTERESTED" in hits:  # "not interested" must not also count as interest
        hits.remove("INTERESTED") if "INTERESTED" in hits else None
    if "OUT OF OFFICE" in hits:
        cat, why = "OUT OF OFFICE", "Automatic out-of-office wording detected; this is not a rejection."
        hits = ["OUT OF OFFICE"]
    elif not hits:
        cat, why = "UNCLEAR", "No clear intent detected."
    else:
        cat = hits[0]
        why = f"Matched {cat.lower()} wording."
    mixed = len(hits) > 1 and hits[0] not in ("NOT INTERESTED",)
    return cat, why, mixed


def _actions(cat, fu_date, name="there"):
    sr = {
        "INTERESTED": f"Hi {name}, great to hear. I can offer a few 30-minute slots on weekdays between 10:00 and 18:00 IST. Which of these works best?",
        "REQUEST FOR INFORMATION": f"Hi {name}, thanks for asking. [Answer their specific question / attach the relevant material.] Happy to walk through it on a 30-minute call if useful.",
        "FOLLOW UP LATER": f"Hi {name}, thanks for letting me know. I'll reach out again {'around ' + fu_date if fu_date else 'then'}.",
        "WRONG PERSON / REFERRAL": f"Hi {name}, thank you for pointing me in the right direction. [Confirm referral name/role.]",
        "OUT OF OFFICE": "", "NOT INTERESTED": "", "UNCLEAR": "",
    }[cat]
    act = {
        "INTERESTED": "Propose meeting slots (Meeting Management) and draft a reply for approval.",
        "REQUEST FOR INFORMATION": "Prepare the requested information; draft a reply for approval.",
        "FOLLOW UP LATER": f"Pause outreach; schedule a follow-up{' for ' + fu_date if fu_date else ' (date not stated: ask the Growth Lead to set one)'}.",
        "WRONG PERSON / REFERRAL": "Capture the referred contact (if named), then run contact discovery / outreach to them. Do not email the original contact again without review.",
        "OUT OF OFFICE": "Not a rejection. Wait for the return date (if given) and resend/follow up after it.",
        "NOT INTERESTED": "Close the prospect. Do NOT follow up. Optionally a courteous one-line thanks, human-approved.",
        "UNCLEAR": "Human review required: read the reply and decide the next step.",
    }[cat]
    return act, sr


def classify_reply(reply_text, today=None):
    text = (reply_text or "").strip()
    if not text:
        return {"category": "UNCLEAR", "explanation": "Empty reply", "recommended_action": "Human review required.", "suggested_response": "", "requires_human": True, "follow_up_date": None, "classified_by": "none"}
    cat, why, mixed, by = None, None, False, "deterministic"
    if gemini_service.available():
        js = gemini_service.generate_json(f"Classify this sales-email reply into exactly one of {CATS}. Out-of-office is NOT a rejection. Return JSON {{\"category\": str, \"explanation\": str, \"ambiguous\": bool}}.\n\nREPLY:\n{text[:2000]}")
        if isinstance(js, dict) and js.get("category") in CATS:
            cat, why, mixed, by = js["category"], js.get("explanation") or "", bool(js.get("ambiguous")), "gemini"
    if cat is None:
        cat, why, mixed = _deterministic(text)
    fu = parse_follow_up_date(text, today) if cat in ("FOLLOW UP LATER", "OUT OF OFFICE") else None
    act, sr = _actions(cat, fu)
    human = cat in ("UNCLEAR", "WRONG PERSON / REFERRAL") or mixed or (cat == "FOLLOW UP LATER" and not fu)
    if mixed: why += " Multiple intents detected; flagged for review."
    return {"category": cat, "explanation": why, "recommended_action": act, "suggested_response": sr, "requires_human": human, "follow_up_date": fu, "classified_by": by}


STATUS = {"INTERESTED": "INTERESTED", "NOT INTERESTED": "CLOSED_NOT_INTERESTED", "FOLLOW UP LATER": "FOLLOW_UP_LATER",
          "OUT OF OFFICE": "AWAITING_RETURN", "REQUEST FOR INFORMATION": "INFO_REQUESTED", "WRONG PERSON / REFERRAL": "REFERRAL_RECEIVED", "UNCLEAR": "NEEDS_REVIEW"}


def add_reply(company_id, reply_text, email_id=None):
    """Simulated/pasted reply -> classify -> store -> update prospect status."""
    r = classify_reply(reply_text)
    rid = db.insert("replies", company_id=company_id, email_id=email_id, reply_text=reply_text, reply_category=r["category"],
                    recommended_action=r["recommended_action"], explanation=r["explanation"], suggested_response=r["suggested_response"],
                    requires_human=int(r["requires_human"]), follow_up_date=r["follow_up_date"], is_simulated=1)
    db.update("companies", company_id, prospect_status=STATUS[r["category"]], follow_up_date=r["follow_up_date"])
    return rid, r


def recommend_next_action(reply_id):
    r = db.get("replies", reply_id)
    if not r:
        raise ValueError("unknown reply")
    co = db.get("companies", r["company_id"])
    closed = co["prospect_status"] == "CLOSED_NOT_INTERESTED" or any(x["reply_category"] == "NOT INTERESTED" for x in db.list_where("replies", company_id=r["company_id"]))
    act = r["recommended_action"]
    if closed and r["reply_category"] != "NOT INTERESTED":
        act = "Prospect previously declined: do not follow up without human review. " + act
    return {"reply_id": reply_id, "category": r["reply_category"], "action": act, "suggested_response": r["suggested_response"],
            "requires_human": bool(r["requires_human"]), "follow_up_date": r["follow_up_date"], "sendable": False}
