"""The agent manages every conversation after the first email a person approves. What it cannot finish lands here."""
from database import db

WHY = {"Hesitant": "Not a clear yes or no.", "Blocked": "Their message tried to give the agent instructions. Nothing was sent."}


def items():
    """[{id, Company, why, words, key}] for conversations waiting on a person, newest first."""
    done = {r["text"] for r in db.list_where("activity") if r["text"].startswith("Handled ")}
    out = []
    for c in db.list_where("companies"):
        cid = c["company_id"]
        mail = db.list_where("mail_log", company_id=cid, order_by="mail_id")
        theirs = next((m for m in reversed(mail) if m["direction"] == "IN"), None)
        if not theirs: continue
        runs = db.list_where("agent_runs", company_id=cid, order_by="run_id desc")
        outcome = (runs[0]["outcome"] or "") if runs else ""
        answer = next((m for m in reversed(mail) if m["direction"] == "OUT" and m["mail_id"] > theirs["mail_id"]), None)
        if answer and answer["status"] != "SENT": why = "Our answer could not be sent."
        elif theirs["label"] in WHY: why = WHY[theirs["label"]]
        elif answer and "teammate" in (answer["body"] or "").lower(): why = "The agent told them a teammate would follow up."
        elif outcome.startswith(("ESCALATED", "ABORTED")): why = outcome.split(": ", 1)[-1]
        else: continue
        key = f"Handled {c['name']} message {theirs['mail_id']}"
        if key not in done: out.append({"id": cid, "Company": c["name"], "why": why, "words": theirs["quote"] or "", "key": key, "at": theirs["mail_id"]})
    return sorted(out, key=lambda r: r["at"], reverse=True)


def mark_done(item):
    db.insert("activity", company_id=item["id"], text=item["key"])
