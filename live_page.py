"""One screen for demo day: everything the agent is doing, updating on its own."""
import html, json
from datetime import datetime
from zoneinfo import ZoneInfo
import altair as alt
import pandas as pd
import streamlit as st

from utils import config
from database import db
from services import mailbox, runner, tavily_service
from agents import outreach_agent, qualification_agent as qa

IST = ZoneInfo(config.MEETING_TZ)
E = lambda s: html.escape(str(s or ""))
CHIP = {"Interested": "g", "Needs more info": "b", "Hesitant": "y", "Not interested": "n", "Out of office": "n", "Blocked": "r"}
FONTS = "@import url('https://fonts.googleapis.com/css2?family=Fraunces:opsz,wght@9..144,500;9..144,700&display=swap');"
BASE_CSS = "<style>" + FONTS + """
h1,h2,h3{font-family:'Fraunces',Georgia,serif!important;letter-spacing:-.01em}
[data-testid="stSidebar"]{border-right:1px solid #e3dccd}
</style>"""
CSS = "<style>" + FONTS + """
.block-container{max-width:1400px;padding:2rem 2rem 3rem}
[data-testid="stSidebar"]{min-width:175px!important;max-width:175px!important}
[class*="st-key-card_"]{background:#fffdf8;border:1px solid #e3dccd!important;border-radius:6px;box-shadow:0 1px 0 #e3dccd,0 10px 30px -22px #5b4a2a}
.kicker{text-transform:uppercase;letter-spacing:.14em;font-size:.72rem;color:#8a8272;border-bottom:2px solid #1b1a17;padding-bottom:.4rem}
.hero{font-family:'Fraunces',Georgia,serif;font-size:2.9rem;line-height:1.12;font-weight:700;margin:.6rem 0 .3rem;color:#1b1a17}
.hl{color:#b3391f;font-style:italic;background:linear-gradient(transparent 62%,#fbdf8e 62%);padding:0 .15rem}
.lede{color:#5d574b;max-width:46rem;margin-bottom:.8rem}
.step{border-top:2px solid #1b1a17;padding-top:.35rem;font-size:.72rem;letter-spacing:.14em;text-transform:uppercase;color:#1b1a17;margin:.4rem 0}
.h{font-family:'Fraunces',Georgia,serif;font-weight:700;font-size:1.05rem;border-bottom:1px solid #e3dccd;padding-bottom:.45rem;margin-bottom:.55rem}
.num{display:inline-block;color:#b3391f;margin-right:.55rem;font-style:italic}
.muted{color:#8a8272;font-size:.8rem}
table.t{width:100%;border-collapse:collapse;font-size:.82rem}.t th{text-align:left;color:#8a8272;font-weight:600;font-size:.68rem;text-transform:uppercase;letter-spacing:.08em;border-bottom:1px solid #1b1a17;padding:.3rem .4rem}
.t td{border:none;border-bottom:1px solid #eee7d8;padding:.6rem .4rem;vertical-align:top;overflow-wrap:anywhere}.t tr,.t th{border:none}
.co{font-family:'Fraunces',Georgia,serif;font-weight:700;font-size:1.02rem;white-space:nowrap}.score{font-family:'Fraunces',Georgia,serif;font-size:2rem;line-height:1.1;color:#b3391f}
.why{display:block;margin-bottom:.2rem}
.tile{background:#fffdf8;border:1px solid #e3dccd;border-top:3px solid #1b1a17;border-radius:4px;padding:.55rem .8rem;margin-bottom:.6rem}
.tile.hot{border-top-color:#b3391f}.tile b{font-family:'Fraunces',Georgia,serif;font-size:2.2rem;display:block;line-height:1.15}.tile span{color:#8a8272;font-size:.76rem}
.fun{display:grid;grid-template-columns:7rem 1fr 2rem;gap:.6rem;align-items:center;font-size:.8rem;margin:.42rem 0}.fun i{display:block;height:11px;background:#1b1a17;border-radius:1px;transition:width .6s}
.fun.last i{background:#b3391f}.fun b{font-family:'Fraunces',Georgia,serif;text-align:right}
.chip{display:inline-block;border-radius:3px;padding:.05rem .5rem;font-size:.72rem;font-weight:600}
.g{background:#dcebd6;color:#1f5b25}.b{background:#dde6f3;color:#1f417a}.y{background:#fbedbe;color:#6f5200}.n{background:#ece8df;color:#4b473e}.r{background:#f6d8d2;color:#8c231c}.demo{background:#fbedbe;color:#6f5200;font-size:.64rem;white-space:nowrap}
.msg{border-left:3px solid #1b1a17;background:#fffdf8;padding:.55rem .8rem;margin-bottom:.6rem;font-size:.85rem}.msg.in{border-left-color:#b3391f;background:#f8f1e2}
.msg small{display:flex;justify-content:space-between;color:#8a8272}
.quote{border-left:3px solid #b3391f;background:#f8f1e2;padding:.5rem .8rem;font-family:'Fraunces',Georgia,serif;font-style:italic;font-size:.95rem}
</style>"""
WORDS = ["No", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve"]


def head(n, title): st.markdown(f"<div class='h'><span class='num'>{n}</span>{title}</div>", unsafe_allow_html=True)


def clock(utc):
    try: return datetime.fromisoformat(utc).replace(tzinfo=ZoneInfo("UTC")).astimezone(IST).strftime("%H:%M:%S")
    except (TypeError, ValueError): return ""


def safe(text):
    import re
    return re.sub(r"([\\`*_\[\]()#!|~$])", lambda m: f"&#{ord(m[1])};", html.escape(text or "")).replace("\n", "<br>")


def fit_companies():
    return [c for c in db.list_where("companies", order_by="qualification_score desc") if c["qualification_status"] in (qa.FIT, qa.REVIEW) and c["research_status"] != "FAILED" and (c["qualification_score"] or 0) >= 40]


def why(co):
    det = json.loads(co["qualification_detail"] or "{}")
    dims = sorted((d for d in det.get("dimensions", []) if d.get("points") and d.get("evidence")), key=lambda d: -d["points"])[:2]
    bits = []
    for d in dims:
        link = f" <a href='{E(d['source_url'])}' target='_blank'>source</a>" if str(d.get("source_url", "")).startswith("http") else ""
        bits.append(f"<span class='why'>{E(d['dimension'].replace('_', ' ').capitalize())} <b>+{d['points']}</b>{link}</span>")
    return "".join(bits)


@st.fragment(run_every=2)
def headline():
    n, total = len(fit_companies()), len(db.list_where("companies"))
    word = WORDS[n] if n < len(WORDS) else str(n)
    state = f"Researching now: {runner.STATE['done']} of {runner.STATE['total']} companies finished." if runner.STATE["running"] else f"The agent researched {total} and kept the ones below, each with its evidence."
    st.markdown(f"<div class='hero'><span class='hl'>{word}</span> {'company' if n == 1 else 'companies'} worth writing to today.</div>"
                f"<div class='lede'>{state} Nothing is sent until you approve it.</div>", unsafe_allow_html=True)


@st.fragment(run_every=2)
def companies_panel():
    head(1, "ICP-fit companies (minimum 3)")
    rows = []
    for co in fit_companies():
        emails = db.list_where("emails", company_id=co["company_id"], order_by="email_id desc")
        ct = db.get("contacts", emails[0]["contact_id"]) if emails else None
        real = ct and not ct["is_simulated"]
        addr = ct["email"] if real and ct["email"] != mailbox.RECIPIENT else ""
        rows.append(f"<tr><td><span class='co'>{E(co['name'])}</span><br><span class='score'>{co['qualification_score'] or 0:.0f}</span></td><td>{why(co)}</td>"
                    f"<td>{E(ct['name']) if real else 'No named contact'}</td><td>{E(ct['designation']) if real else ''}</td>"
                    f"<td>{E(addr) or 'not found by Hunter'}<br><span class='chip demo'>Demo only</span></td></tr>")
    body = "".join(rows) or "<tr><td colspan=5 class='muted'>No companies yet. Start a run.</td></tr>"
    with st.container(height=470, border=False):
        st.markdown(f"<table class='t c'><tr><th>Company</th><th>Why it fits (with sources)</th><th>Contact</th><th>Designation</th><th>Email ID</th></tr>{body}</table>", unsafe_allow_html=True)
    ids = [c["company_id"] for c in fit_companies() if db.list_where("emails", company_id=c["company_id"])]
    if ids != st.session_state.get("live_ids"):
        st.session_state["live_ids"] = ids; st.rerun(scope="app")


def review_panel():
    head(2, "Review and send")
    ids = [c["company_id"] for c in fit_companies() if db.list_where("emails", company_id=c["company_id"])]
    if not ids: st.markdown("<p class='muted'>Drafts appear here as companies qualify.</p>", unsafe_allow_html=True); return
    if st.session_state.get("live_pick") not in ids: st.session_state["live_pick"] = ids[0]
    cid = st.pills("Company", ids, format_func=lambda i: db.get("companies", i)["name"], key="live_pick", label_visibility="collapsed") or ids[0]
    em = db.list_where("emails", company_id=cid, order_by="email_id desc")[0]
    k, sent = em["email_id"], em["sent_status"] != "NOT_SENT"
    st.markdown(f"<span class='muted'>To</span><br><b>{mailbox.RECIPIENT}</b>", unsafe_allow_html=True)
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
    meetings = db.list_where("meetings", meeting_status="CONFIRMED")
    out = [m for m in mail if m["direction"] == "OUT" and m["status"] == "SENT"]
    ins = [m for m in mail if m["direction"] == "IN"]
    total, fit = len(db.list_where("companies")), len(fit_companies())
    left, right = st.columns([1.5, 1], gap="large")
    with left:
        values = [(total, "Companies shortlisted", ""), (fit, "ICP fit", "hot"), (len(out), "Emails sent", ""),
                  (len(ins), "Replies received", ""), (len(meetings), "Meetings booked", "hot"), (f"{secs} s" if secs is not None else "–", "Average agent reply time", "")]
        for row in (values[:3], values[3:]):
            for col, (v, label, cls) in zip(st.columns(3), row): col.markdown(f"<div class='tile {cls}'><b>{v}</b><span>{label}</span></div>", unsafe_allow_html=True)
    with right:
        steps = [("Researched", total), ("ICP fit", fit), ("Emailed", len({m["company_id"] for m in out})),
                 ("Replied", len({m["company_id"] for m in ins})), ("Meeting booked", len({m["company_id"] for m in meetings}))]
        top = max(total, 1)
        st.markdown("<div class='muted'>From research to meeting</div>" + "".join(
            f"<div class='fun{' last' if i == len(steps) - 1 else ''}'><span>{label}</span><i style='width:{100 * v / top:.0f}%'></i><b>{v}</b></div>" for i, (label, v) in enumerate(steps)), unsafe_allow_html=True)
    s = runner.STATE
    if s["running"]: st.progress(s["done"] / max(s["total"], 1), text=f"Researching: {s['done']} of {s['total']} companies finished")


@st.fragment(run_every=2)
def conversations():
    left, mid, right = st.columns([1, 2.1, 1.3])
    mail = _mail()
    latest = {}
    for m in mail: latest[m["company_id"]] = m["mail_id"]
    ids = sorted(latest, key=lambda i: db.list_where("mail_log", company_id=i, order_by="mail_id")[0]["mail_id"])
    with left.container(border=True, height=430, key="card_conv"):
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
    with mid.container(border=True, height=430, key="card_thread"):
        head(4, f"Full email chain - {E(db.get('companies', cid)['name'])}" if cid else "Full email chain")
        for m in thread:
            out = m["direction"] == "OUT"
            who = ("Agent to prospect" if m["status"] == "SENT" else "Agent, not delivered") if out else "Prospect to agent"
            st.markdown(f"<div class='msg {'out' if out else 'in'}'><small><span>{who}</span><span>{clock(m['created_at'])}</span></small>{safe(m['body'])}</div>", unsafe_allow_html=True)
    with right.container(border=True, height=430, key="card_read"):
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
    with a.container(border=True, height=340, key="card_log"):
        head(6, "Action log")
        rows = db.list_where("activity", order_by="activity_id desc")[:40]
        body = "".join(f"<tr><td class='muted' style='width:5.2rem'>{clock(r['created_at'])}</td><td>{E(r['text'])}</td></tr>" for r in rows)
        st.markdown(f"<table class='t'>{body}</table>" if rows else "<p class='muted'>Nothing yet.</p>", unsafe_allow_html=True)
    with b.container(border=True, height=340, key="card_meet"):
        head(7, "Meetings")
        meets = db.list_where("meetings", meeting_status="CONFIRMED", order_by="start_time")
        body = "".join(f"<tr><td><b>{E(db.get('companies', m['company_id'])['name'])}</b></td><td>{datetime.fromisoformat(m['start_time']).strftime('%a %d %b, %H:%M')}</td>"
                       f"<td><span class='chip {'g' if m['invite_sent'] else 'n'}'>{'Sent' if m['invite_sent'] else 'Not sent'}</span></td></tr>" for m in meets)
        st.markdown(f"<table class='t'><tr><th>Company</th><th>Time (IST)</th><th>Invite</th></tr>{body}</table>" if meets else "<p class='muted'>None booked yet.</p>", unsafe_allow_html=True)
    with c.container(border=True, height=340, key="card_score"):
        head(8, "Disagreement score")
        rows = db.list_where("corrections", order_by="correction_id")
        vals = [round((r["disagreement"] or 0) / 100, 2) for r in rows]
        if not vals: st.markdown("<p class='muted'>How far each approved email differs from the agent's draft. 0 = sent as written, 1 = rejected.</p>", unsafe_allow_html=True); return
        st.markdown(f"<span style='font-size:1.8rem;font-weight:700'>{sum(vals) / len(vals):.2f}</span> <span class='muted'>average across {len(vals)} reviewed drafts</span>", unsafe_allow_html=True)
        d = pd.DataFrame({"Draft": range(1, len(vals) + 1), "Score": vals})
        line = alt.Chart(d).mark_line(color="#1b1a17", strokeWidth=2, point=alt.OverlayMarkDef(size=70, color="#b3391f")).encode(
            x=alt.X("Draft:O", title="Draft number", axis=alt.Axis(labelAngle=0)), y=alt.Y("Score:Q", scale=alt.Scale(domain=[0, 1]), title=None), tooltip=["Draft", "Score"])
        rule = alt.Chart(pd.DataFrame({"y": [0.5]})).mark_rule(color="#9ca3af", strokeDash=[4, 4]).encode(y="y:Q")
        st.altair_chart((rule + line).properties(height=170), width="stretch")
        st.markdown("<p class='muted'>0 = sent as written, 1 = rejected. Above 0.5, review how drafts are written.</p>", unsafe_allow_html=True)


def render():
    st.markdown(CSS, unsafe_allow_html=True)
    if "live_next" in st.session_state: st.session_state["live_pick"] = st.session_state.pop("live_next")
    title, action = st.columns([5, 1])
    title.markdown("<div class='kicker'>Sprinto outreach agent · live results · updates on its own</div>", unsafe_allow_html=True)
    with action.popover("New run", width="stretch", disabled=runner.STATE["running"]):
        st.write("Clears companies, emails and meetings, then researches these sites again.")
        sites = st.text_area("Websites, one per line", "\n".join(runner.TARGETS), height=200)
        find = st.checkbox("Also search Tavily for newly funded companies", value=tavily_service.available(), disabled=not tavily_service.available(),
                           help=None if tavily_service.available() else "Add TAVILY_API_KEY to use this.")
        if st.button("Clear and start", type="primary"):
            runner.reset(); runner.start([s.strip() for s in sites.splitlines() if s.strip()][:12], find=find)
            for k in ("live_ids", "live_pick", "live_conv"): st.session_state.pop(k, None)
            st.rerun()
    headline()
    left, right = st.columns([1.9, 1], gap="medium")
    left.markdown("<div class='step'>ICP-fit companies</div>", unsafe_allow_html=True)
    right.markdown("<div class='step'>Review and send</div>", unsafe_allow_html=True)
    with left.container(border=True, key="card_companies"): companies_panel()
    with right.container(border=True, key="card_review"): review_panel()
    st.markdown("<div class='step'>Live conversations and results</div>", unsafe_allow_html=True)
    with st.container(border=True, key="card_counters"): counters()
    conversations()
    bottom()
