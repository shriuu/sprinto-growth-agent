"""One company's journey through the agent, stage by stage, built only from what was recorded."""
import html, json
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import streamlit as st
from database import db
from agents import qualification_agent as qa
from services.nextstep import next_step

IST = ZoneInfo("Asia/Kolkata")
E = lambda t: html.escape(str(t or ""))
BADGE = {"done": ("#2e6b3f", "#e3f0e6"), "check": ("#8a5a00", "#fbeecb"), "stopped": ("#9b2c14", "#f7ddd6"), "waiting": ("#6d685e", "#ebe7dc")}
MARK = {"MET": "✓", "PARTIAL": "~", "NEGATIVE": "✕", "UNKNOWN": "?"}

CSS = """<style>
.pl{font-family:inherit;color:#10302b}.st{display:flex;gap:14px}.rail{display:flex;flex-direction:column;align-items:center}
.dot{width:30px;height:30px;border-radius:50%;display:flex;align-items:center;justify-content:center;font-weight:700;font-size:13px;flex:none}
.line{flex:1;width:2px;background:#d5daea;margin:4px 0}.st:last-child .line{display:none}
.box{flex:1;background:#fff;border:1px solid #dbe1ee;border-radius:8px;padding:12px 16px;margin-bottom:12px}
.hd{display:flex;justify-content:space-between;gap:12px;font-weight:700}.tag{font-size:12px;font-weight:600;border-radius:10px;padding:2px 10px;white-space:nowrap}
.sum{margin:4px 0 0;color:#4a5578;font-size:14px}.box table{width:100%;border-collapse:collapse;margin-top:8px;font-size:13px}
.box td{border-top:1px solid #e9ecf5;padding:6px 8px 6px 0;vertical-align:top}.box td:first-child{white-space:nowrap;font-weight:600}
</style>"""


def when(utc):
    try: return datetime.fromisoformat(utc).replace(tzinfo=timezone.utc).astimezone(IST).strftime("%d %b, %H:%M IST")
    except (TypeError, ValueError): return ""


def link(url): return f"<a href='{E(url)}' target='_blank' rel='noopener'>source</a>" if str(url or "").startswith(("http://", "https://")) else ""


def table(rows): return "<table>" + "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows) + "</table>" if rows else ""


# which recorded facts feed each of the six signals
FEEDS = {"enterprise_buyer_pressure": ("enterprise_customers", "customer_security_questionnaire", "enterprise_pricing"),
         "active_compliance_intent": ("compliance_in_progress", "hiring_compliance_security", "compliance_mention", "security_program"),
         "growth_momentum": ("funding_stage", "open_roles", "hiring_activity", "growth_signal"),
         "certification_gap": ("security_program", "certification_held"),
         "security_sensitive_buyers": ("security_sensitive_buyers",), "cloud_native_stack": ("cloud_native",)}


def proof(signal, evidence, limit=3):
    """(quotes with links, how strong the proof is). No facts means it says so: nothing is filled in."""
    facts, seen = [], set()
    for r in sorted(evidence, key=lambda r: -(r["confidence"] or 0)):
        text = " ".join((r["evidence_text"] or "").split())
        if r["status"] == "FOUND" and r["parameter"] in FEEDS.get(signal, ()) and text.lower() not in seen: seen.add(text.lower()); facts.append(r)
    if not facts: return "<i>No evidence found on their site.</i>", "none"
    pages = len({r["source_url"] for r in facts})
    body = "<br>".join(f"“{E(r['evidence_text'][:220])}” {link(r['source_url'])}" for r in facts[:limit])
    if len(facts) > limit: body += f"<br><span style='color:#6b748f'>+ {len(facts) - limit} more</span>"
    return body, "strong" if len(facts) >= 2 and pages >= 2 else "single source" if len(facts) == 1 else "one page"


def stages(cid):
    """[(title, state, summary, detail_html)] in the order the agent works."""
    co = db.get("companies", cid)
    det = json.loads(co["qualification_detail"] or "{}")
    dims = det.get("dimensions", [])
    evidence = db.list_where("evidence", company_id=cid)
    pages = {}
    for r in evidence:
        if r["source_url"]: pages[r["source_url"]] = pages.get(r["source_url"], False) or r["status"] == "FOUND"
    read = [u for u, ok in pages.items() if ok]
    out = [("Discovered", "done", f"{co['website']} · added {when(co['created_at'])}", "")]
    failed = co["research_status"] == "FAILED"
    out.append(("Website research", "stopped" if failed else "done",
                "The website could not be read." if failed else f"{len(read)} pages read, {sum(r['status'] == 'FOUND' for r in evidence)} facts recorded.",
                table([(E(r["source_type"]), "read" if pages[r["source_url"]] else "not available", link(r["source_url"]))
                       for r in {r["source_url"]: r for r in evidence if r["source_url"]}.values()])))
    checks = [d for d in dims if d.get("points") is None]
    bad = any(d["status"] == "NEGATIVE" for d in checks)
    unsure = any(d["status"] in ("UNKNOWN", "PARTIAL") for d in checks)
    out.append(("Qualifying checks", "waiting" if not checks else "stopped" if bad else "check" if unsure else "done",
                "Not run." if not checks else "A check failed." if bad else "Passed, with items to confirm." if unsure else "All passed.",
                table([(MARK.get(d["status"], "?"), E(d["dimension"].replace("_", " ").capitalize()),
                        E(d["evidence"] or d.get("note") or d.get("missing") or "No evidence"), link(d.get("source_url"))) for d in checks])))
    signals = [d for d in dims if d.get("points") is not None]
    proofs = {d["dimension"]: proof(d["dimension"], evidence) for d in signals}
    backed = sum(strength != "none" for _, strength in proofs.values())
    out.append(("Evidence and score", "waiting" if not signals else "done" if backed >= 3 else "check",
                f"{co['qualification_score'] or 0:.0f} out of 100. Evidence found for {backed} of 6 signals" + ("." if backed >= 3 else ": too little to trust the score without a look."),
                table([(E(d["dimension"].replace("_", " ").capitalize()), f"<b>{d['points']:.0f}</b> / {d['max']}", proofs[d["dimension"]][0], proofs[d["dimension"]][1]) for d in signals])))
    status = co["qualification_status"]
    dropped = status == qa.NOT_FIT
    out.append(("Shortlist decision", "stopped" if dropped else "done" if status == qa.FIT else "check" if status else "waiting",
                "Dropped." if dropped else "Shortlisted." if status == qa.FIT else "Shortlisted, for a person to check." if status else "Not decided.",
                f"<p class='sum'>{E(co['qualification_reason'])}</p>"))

    people = [c for c in db.list_where("contacts", company_id=cid, order_by="role_rank") if not c["is_simulated"]]
    out.append(("Decision-maker", "done" if people else "stopped" if dropped else "check",
                f"{len(people)} named contact{'s' if len(people) != 1 else ''} found." if people else "Not looked for: company dropped." if dropped else "No named person found.",
                table([(E(c["name"]), E(c["designation"]), E(c["email"]), E(c["discovery_source"])) for c in people])))
    emails = db.list_where("emails", company_id=cid, order_by="email_id desc")
    em = emails[0] if emails else None
    out.append(("Email draft", "done" if em else "stopped" if dropped else "waiting", f"“{em['subject']}”" if em else "No draft.",
                f"<p class='sum'>{E(em['angle_reason'].split(' | Recipient')[0])}</p>" if em and em["angle_reason"] else ""))
    mail = db.list_where("mail_log", company_id=cid, order_by="mail_id")
    sent = [m for m in mail if m["direction"] == "OUT" and m["status"] == "SENT"]
    fix = db.list_where("corrections", company_id=cid, order_by="correction_id desc")
    score = f" Disagreement score {(fix[0]['disagreement'] or 0) / 100:.2f}." if fix else ""
    rejected = bool(em) and em["approval_status"] == "REJECTED"
    out.append(("Human approval and send", "done" if sent else "stopped" if rejected or dropped else "waiting",
                (f"Approved and sent {when(sent[0]['created_at'])}." if sent else "Rejected by a person." if rejected else "Waiting for a person to approve.") + score, ""))
    replies = [m for m in mail if m["direction"] == "IN"]
    out.append(("Replies", "done" if replies else "waiting", f"{len(replies)} received." if replies else "No reply yet.",
                table([(when(m["created_at"]), E(m["label"]), E(m["reason"])) for m in replies])
                + ("<p>The emails themselves are on the Live page.</p>" if replies else "")))
    meets = db.list_where("meetings", company_id=cid, meeting_status="CONFIRMED", order_by="start_time")
    out.append(("Meeting", "done" if meets else "waiting",
                f"Booked for {datetime.fromisoformat(meets[0]['start_time']).strftime('%a %d %b, %H:%M')} IST." if meets else "None booked.", ""))
    return out


def render(cid):
    body = "".join(
        f"<div class='st'><div class='rail'><div class='dot' style='color:{BADGE[state][0]};background:{BADGE[state][1]}'>{n}</div><div class='line'></div></div>"
        f"<div class='box'><div class='hd'><span>{title}</span><span class='tag' style='color:{BADGE[state][0]};background:{BADGE[state][1]}'>"
        f"{ {'done': 'Done', 'check': 'Check', 'stopped': 'Stopped', 'waiting': 'Waiting'}[state] }</span></div><p class='sum'>{E(summary)}</p>{detail}</div></div>"
        for n, (title, state, summary, detail) in enumerate(stages(cid), 1))
    ahead = f"<div style='background:#10302b;color:#fff;border-left:6px solid #ea580c;border-radius:12px;padding:12px 16px;margin-bottom:14px;font-weight:600'>Next action: {E(next_step(cid))}</div>"
    st.html(CSS + f"<div class='pl'>{ahead}{body}</div>")


def funnel_counts():
    """How many companies reached each stage, from what was recorded."""
    cos = db.list_where("companies")
    ids = {c["company_id"] for c in cos}
    have = lambda rows: len({r["company_id"] for r in rows} & ids)
    fit = [c for c in cos if c["qualification_status"] != "NOT A FIT" and (c["qualification_score"] or 0) >= qa.REVIEW_AT]
    return [("Discovered", len(cos)), ("Researched", sum(c["research_status"] not in (None, "FAILED", "PENDING") for c in cos)),
            ("Shortlisted", len(fit)), ("Drafted", have(db.list_where("emails"))), ("Sent", have(db.list_where("mail_log", direction="OUT", status="SENT"))),
            ("Replied", have(db.list_where("mail_log", direction="IN"))), ("Call booked", have(db.list_where("meetings", meeting_status="CONFIRMED")))]


def funnel():
    cells = "".join(f"<div style='flex:1;min-width:96px;background:#fff;border:1px solid #dbe1ee;border-top:4px solid #2f7168;border-radius:8px;padding:10px 12px'>"
                    f"<div style='font-size:26px;font-weight:700;color:#10302b'>{n}</div><div style='font-size:13px;color:#4a5578'>{i}. {name}</div></div>"
                    for i, (name, n) in enumerate(funnel_counts(), 1))
    st.markdown(f"<div style='display:flex;gap:8px;flex-wrap:wrap;margin-bottom:12px'>{cells}</div>", unsafe_allow_html=True)
