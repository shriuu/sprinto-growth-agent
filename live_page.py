"""One screen for demo day: everything the agent is doing, updating on its own."""
import html, json
from datetime import datetime
from zoneinfo import ZoneInfo
import altair as alt
import pandas as pd
import streamlit as st

from utils import config
from database import db
from services import mailbox, runner
from agents import outreach_agent, qualification_agent as qa

IST = ZoneInfo(config.MEETING_TZ)
E = lambda s: html.escape(str(s or ""))
CHIP = {"Interested": "g", "Needs more info": "b", "Hesitant": "y", "Not interested": "n", "Out of office": "n", "Blocked": "r"}
CSS = """<style>
.stApp{background:#efe7d8}.block-container{max-width:1500px;padding:1.2rem 1.5rem}
[data-testid="stSidebar"]{min-width:165px!important;max-width:165px!important}
.t{table-layout:fixed}.c th:nth-child(1){width:13%}.c th:nth-child(2){width:39%}.c th:nth-child(3){width:14%}.c th:nth-child(4){width:14%}.c th:nth-child(5){width:20%}
[data-testid="stVerticalBlockBorderWrapper"]{background:#fff;border-radius:12px}
.bar{background:#17150f;color:#fff;border-radius:8px;padding:.5rem .8rem;font-weight:600;font-size:.9rem}
.num{display:inline-block;background:#9a6a1f;color:#fff;border-radius:50%;width:1.5rem;height:1.5rem;line-height:1.5rem;text-align:center;font-size:.8rem;margin-right:.5rem}
.h{font-weight:700;margin-bottom:.4rem}.muted{color:#6b7280;font-size:.8rem}
table.t{width:100%;border-collapse:collapse;font-size:.82rem}.t th{text-align:left;color:#6b7280;font-weight:500;border-bottom:1px solid #e5e0d3;padding:.3rem .4rem}
.t td{border-bottom:1px solid #eee8da;padding:.4rem;vertical-align:top;overflow-wrap:anywhere}
.tile{background:#f5efe2;border-radius:10px;padding:.6rem .8rem}.tile b{font-size:1.7rem;display:block;line-height:1.2}.tile span{color:#6b7280;font-size:.78rem}
.chip{display:inline-block;border-radius:99px;padding:.05rem .6rem;font-size:.75rem;font-weight:600}
.g{background:#dcefdc;color:#1f6b2b}.b{background:#dde8f8;color:#1f4a8a}.y{background:#fbefc9;color:#7a5a00}.n{background:#e8e8e8;color:#444}.r{background:#f9dcda;color:#8c231c}.demo{background:#fbefc9;color:#7a5a00;font-size:.68rem;white-space:nowrap}
.msg{border:1px solid #e8e2d3;border-radius:10px;padding:.55rem .75rem;margin-bottom:.5rem;font-size:.85rem}.msg.in{background:#f5efe2}
.msg small{display:flex;justify-content:space-between;color:#6b7280}
.quote{border-left:3px solid #9a6a1f;background:#f5efe2;padding:.4rem .7rem;font-style:italic;font-size:.85rem}
</style>"""


def head(n, title): st.markdown(f"<div class='h'><span class='num'>{n}</span>{title}</div>", unsafe_allow_html=True)


def clock(utc):
    try: return datetime.fromisoformat(utc).replace(tzinfo=ZoneInfo("UTC")).astimezone(IST).strftime("%H:%M:%S")
    except (TypeError, ValueError): return ""


def safe(text):
    import re
    return re.sub(r"([\\`*_\[\]()#!|~$])", lambda m: f"&#{ord(m[1])};", html.escape(text or "")).replace("\n", "<br>")


def fit_companies():
    return [c for c in db.list_where("companies", order_by="qualification_score desc") if c["qualification_status"] in (qa.FIT, qa.REVIEW) and c["research_status"] != "FAILED"]


def why(co):
    det = json.loads(co["qualification_detail"] or "{}")
    dims = sorted((d for d in det.get("dimensions", []) if d.get("points") and d.get("evidence")), key=lambda d: -d["points"])[:2]
    bits = []
    for d in dims:
        link = f" <a href='{E(d['source_url'])}' target='_blank'>source</a>" if str(d.get("source_url", "")).startswith("http") else ""
        bits.append(f"{E(d['dimension'].replace('_', ' '))} +{d['points']}{link}")
    return f"Score {co['qualification_score'] or 0:.0f}. " + ", ".join(bits)


@st.fragment(run_every=2)
def companies_panel():
    head(1, "ICP-fit companies (minimum 3)")
    rows = []
    for co in fit_companies():
        emails = db.list_where("emails", company_id=co["company_id"], order_by="email_id desc")
        ct = db.get("contacts", emails[0]["contact_id"]) if emails else None
        real = ct and not ct["is_simulated"]
        addr = ct["email"] if real and ct["email"] != mailbox.RECIPIENT else ""
        rows.append(f"<tr><td><b>{E(co['name'])}</b></td><td>{why(co)}</td><td>{E(ct['name']) if real else 'No named contact'}</td><td>{E(ct['designation']) if real else ''}</td>"
                    f"<td>{E(addr) or 'not found by Hunter'} <span class='chip demo'>Demo only</span></td></tr>")
    body = "".join(rows) or "<tr><td colspan=5 class='muted'>No companies yet. Start a run.</td></tr>"
    with st.container(height=330, border=False):
        st.markdown(f"<table class='t c'><tr><th>Company</th><th>Why it fits (with sources)</th><th>Contact</th><th>Designation</th><th>Email ID</th></tr>{body}</table>", unsafe_allow_html=True)
    ids = [c["company_id"] for c in fit_companies() if db.list_where("emails", company_id=c["company_id"])]
    if ids != st.session_state.get("live_ids"):
        st.session_state["live_ids"] = ids; st.rerun(scope="app")


def review_panel():
    head(2, "Review and send")
    ids = [c["company_id"] for c in fit_companies() if db.list_where("emails", company_id=c["company_id"])]
    if not ids: st.markdown("<p class='muted'>Drafts appear here as companies qualify.</p>", unsafe_allow_html=True); return
    if st.session_state.get("live_pick") not in ids: st.session_state["live_pick"] = ids[0]
    cid = st.radio("Company", ids, format_func=lambda i: db.get("companies", i)["name"], horizontal=True, key="live_pick", label_visibility="collapsed")
    em = db.list_where("emails", company_id=cid, order_by="email_id desc")[0]
    k, sent = em["email_id"], em["sent_status"] != "NOT_SENT"
    st.markdown(f"<span class='muted'>To (hard-coded)</span><br><b>{mailbox.RECIPIENT}</b>", unsafe_allow_html=True)
    subj = st.text_input("Subject", em["subject"], key=f"ls{k}", disabled=sent)
    body = st.text_area("Message", em["body"], height=170, key=f"lb{k}", disabled=sent)
    if sent: st.success("Sent. The reply will appear below."); return
    try:
        if st.button("Approve and send", type="primary", key=f"lsend{k}", disabled=not mailbox.configured(), width="stretch"):
            if (subj, body) != (em["subject"], em["body"]): outreach_agent.save_email_edit(k, subj, body, "")
            ok, msg = mailbox.send_outreach(k); st.session_state["flash"] = msg
            nxt = [i for i in ids if i != cid and db.list_where("emails", company_id=i, sent_status="NOT_SENT")]
            if ok and nxt: st.session_state["live_next"] = nxt[0]
            st.rerun()
    except outreach_agent.RuleViolation as ex: st.error(str(ex))
    st.markdown("<p class='muted'>Nothing is sent until a person clicks Send.</p>", unsafe_allow_html=True)


def _mail(cid=None):
    q = "select * from mail_log where company_id>0" + (" and company_id=?" if cid else "") + " order by mail_id"
    return db.query(q, (cid,) if cid else ())


def reply_seconds(mail):
    waiting, gaps = {}, []
    for m in mail:
        if m["direction"] == "IN": waiting[m["company_id"]] = m["created_at"]
        elif m["status"] == "SENT" and m["company_id"] in waiting:
            gap = (datetime.fromisoformat(m["created_at"]) - datetime.fromisoformat(waiting.pop(m["company_id"]))).total_seconds()
            gaps.append(max(gap, 0))
    return round(sum(gaps) / len(gaps)) if gaps else None


@st.fragment(run_every=2)
def counters():
    head(3, "Counters")
    mail = _mail(); secs = reply_seconds(mail)
    s = runner.STATE
    values = [(len(db.list_where("companies")), "Companies shortlisted"), (len(fit_companies()), "ICP fit"),
              (sum(m["direction"] == "OUT" and m["status"] == "SENT" for m in mail), "Emails sent"), (sum(m["direction"] == "IN" for m in mail), "Replies received"),
              (len(db.list_where("meetings", meeting_status="CONFIRMED")), "Meetings booked"), (f"{secs} s" if secs is not None else "–", "Average agent reply time")]
    for col, (v, label) in zip(st.columns(6), values): col.markdown(f"<div class='tile'><b>{v}</b><span>{label}</span></div>", unsafe_allow_html=True)
    if s["running"]: st.progress(s["done"] / max(s["total"], 1), text=f"Researching: {s['done']} of {s['total']} companies finished")


@st.fragment(run_every=2)
def conversations():
    left, mid, right = st.columns([1, 2.1, 1.3])
    mail = _mail()
    latest = {}
    for m in mail: latest[m["company_id"]] = m["mail_id"]
    ids = sorted(latest, key=lambda i: db.list_where("mail_log", company_id=i, order_by="mail_id")[0]["mail_id"])
    with left.container(border=True, height=430):
        head(4, "Conversations")
        if not ids: st.markdown("<p class='muted'>Appear after you send.</p>", unsafe_allow_html=True); cid = None
        else:
            def title(i):
                mine = [m for m in mail if m["company_id"] == i]
                label = next((m["label"] for m in reversed(mine) if m["direction"] == "IN"), "Awaiting reply")
                return f"{db.get('companies', i)['name']} · {label} · {len(mine)}"
            if st.session_state.get("live_conv") not in ids: st.session_state["live_conv"] = ids[0]
            cid = st.radio("Conversation", ids, format_func=title, key="live_conv", label_visibility="collapsed")
    thread = [m for m in mail if m["company_id"] == cid]
    with mid.container(border=True, height=430):
        head(4, f"Full email chain - {E(db.get('companies', cid)['name'])}" if cid else "Full email chain")
        for m in thread:
            out = m["direction"] == "OUT"
            who = ("Agent to prospect" if m["status"] == "SENT" else "Agent, not delivered") if out else "Prospect to agent"
            st.markdown(f"<div class='msg {'out' if out else 'in'}'><small><span>{who}</span><span>{clock(m['created_at'])}</span></small>{safe(m['body'])}</div>", unsafe_allow_html=True)
    with right.container(border=True, height=430):
        head(5, "Agent's reading of the last reply")
        last = next((m for m in reversed(thread) if m["direction"] == "IN"), None)
        if not last: st.markdown("<p class='muted'>No reply yet.</p>", unsafe_allow_html=True); return
        label = last["label"] or "Hesitant"
        others = " ".join(f"<span class='chip n'>{x}</span>" for x in ("Interested", "Needs more info", "Hesitant", "Not interested") if x != label)
        st.markdown(f"<span class='muted'>Label</span><br><span class='chip {CHIP.get(label, 'n')}'>{E(label)}</span><br><span class='muted'>Other labels:</span> {others}"
                    f"<br><br><span class='muted'>Reason</span><br>{E(last['reason'])}<br><br><span class='muted'>Exact words that decided it</span>"
                    f"<div class='quote'>{safe(last['quote'])}</div>", unsafe_allow_html=True)


@st.fragment(run_every=2)
def bottom():
    a, b, c = st.columns([1.4, 1.1, 1.1])
    with a.container(border=True, height=340):
        head(6, "Action log")
        rows = db.list_where("activity", order_by="activity_id desc")[:40]
        body = "".join(f"<tr><td class='muted' style='width:5.2rem'>{clock(r['created_at'])}</td><td>{E(r['text'])}</td></tr>" for r in rows)
        st.markdown(f"<table class='t'>{body}</table>" if rows else "<p class='muted'>Nothing yet.</p>", unsafe_allow_html=True)
    with b.container(border=True, height=340):
        head(7, "Meetings")
        meets = db.list_where("meetings", meeting_status="CONFIRMED", order_by="start_time")
        body = "".join(f"<tr><td><b>{E(db.get('companies', m['company_id'])['name'])}</b></td><td>{datetime.fromisoformat(m['start_time']).strftime('%a %d %b, %H:%M')}</td>"
                       f"<td><span class='chip {'g' if m['invite_sent'] else 'n'}'>{'Sent' if m['invite_sent'] else 'Not sent'}</span></td></tr>" for m in meets)
        st.markdown(f"<table class='t'><tr><th>Company</th><th>Time (IST)</th><th>Invite</th></tr>{body}</table>" if meets else "<p class='muted'>None booked yet.</p>", unsafe_allow_html=True)
    with c.container(border=True, height=340):
        head(8, "Disagreement score")
        rows = db.list_where("corrections", order_by="correction_id")
        vals = [round((r["disagreement"] or 0) / 100, 2) for r in rows]
        if not vals: st.markdown("<p class='muted'>How far each approved email differs from the agent's draft. 0 = sent as written, 1 = rejected.</p>", unsafe_allow_html=True); return
        st.markdown(f"<span style='font-size:1.8rem;font-weight:700'>{sum(vals) / len(vals):.2f}</span> <span class='muted'>average across {len(vals)} reviewed drafts</span>", unsafe_allow_html=True)
        d = pd.DataFrame({"Draft": range(1, len(vals) + 1), "Score": vals})
        line = alt.Chart(d).mark_line(color="#17150f", strokeWidth=2, point=alt.OverlayMarkDef(size=70, color="#9a6a1f")).encode(
            x=alt.X("Draft:O", title="Draft number", axis=alt.Axis(labelAngle=0)), y=alt.Y("Score:Q", scale=alt.Scale(domain=[0, 1]), title=None), tooltip=["Draft", "Score"])
        rule = alt.Chart(pd.DataFrame({"y": [0.5]})).mark_rule(color="#9ca3af", strokeDash=[4, 4]).encode(y="y:Q")
        st.altair_chart((rule + line).properties(height=170), width="stretch")
        st.markdown("<p class='muted'>0 = sent as written, 1 = rejected. Above 0.5, review how drafts are written.</p>", unsafe_allow_html=True)


def render():
    st.markdown(CSS, unsafe_allow_html=True)
    if "live_next" in st.session_state: st.session_state["live_pick"] = st.session_state.pop("live_next")
    title, action = st.columns([4, 1])
    title.markdown(f"<h1 style='margin:0'>Sprinto outreach agent - live results</h1><p class='muted'>Sending as <b>{E(config.GMAIL_ADDRESS) or 'not connected'}</b> · "
                   f"all emails go to {mailbox.RECIPIENT} · updates without refresh</p>", unsafe_allow_html=True)
    with action.popover("New run", width="stretch", disabled=runner.STATE["running"]):
        st.write("Clears companies, emails and meetings, then researches these sites again.")
        sites = st.text_area("Websites, one per line", "\n".join(runner.TARGETS), height=200)
        if st.button("Clear and start", type="primary"):
            runner.reset(); runner.start([s.strip() for s in sites.splitlines() if s.strip()][:12])
            for k in ("live_ids", "live_pick", "live_conv"): st.session_state.pop(k, None)
            st.rerun()
    for col, (n, label) in zip(st.columns(3), [(1, "ICP-fit companies"), (2, "Review and send"), (3, "Live conversations and results")]):
        col.markdown(f"<div class='bar'><span class='num'>{n}</span>{label}</div>", unsafe_allow_html=True)
    left, right = st.columns([2, 1])
    with left.container(border=True): companies_panel()
    with right.container(border=True): review_panel()
    with st.container(border=True): counters()
    conversations()
    bottom()
