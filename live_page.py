"""One screen for demo day: everything the agent is doing, updating on its own."""
import html, json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import altair as alt
import pandas as pd
import streamlit as st

from utils import config
import selection
from database import db
from services.nextstep import next_step
from services import mailbox, runner, tavily_service, calendar_service, history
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
.hl{color:#b3391f}
.lede{color:#5d574b;max-width:46rem;margin-bottom:.8rem}
.step{border-top:2px solid #1b1a17;padding-top:.35rem;font-size:.72rem;letter-spacing:.14em;text-transform:uppercase;color:#1b1a17;margin:.4rem 0}
.h{font-family:'Fraunces',Georgia,serif;font-weight:700;font-size:1.05rem;border-bottom:1px solid #e3dccd;padding-bottom:.45rem;margin-bottom:.55rem}
.num{display:inline-block;color:#b3391f;margin-right:.55rem;font-style:italic}
.muted{color:#8a8272;font-size:.8rem}
table.t{width:100%;border-collapse:collapse;font-size:.82rem}.t th{text-align:left;color:#8a8272;font-weight:600;font-size:.68rem;text-transform:uppercase;letter-spacing:.08em;border-bottom:1px solid #1b1a17;padding:.3rem .4rem}
.t td{border:none;border-bottom:1px solid #eee7d8;padding:.6rem .4rem;vertical-align:top;overflow-wrap:anywhere}.t tr,.t th{border:none}
.t tr.sel td{background:#f8f1e2}.t tr.sel td:first-child{box-shadow:inset 3px 0 #b3391f}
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
.journey{display:flex;gap:.5rem;margin:.2rem 0 .5rem}.journey div{flex:1;border-top:3px solid #d8d0bd;padding-top:.35rem;font-size:.8rem;color:#8a8272}
.journey div b{display:block;font-family:'Fraunces',Georgia,serif;font-size:1.05rem;color:#1b1a17}.journey .done{border-top-color:#1b1a17}.journey .now{border-top-color:#b3391f}.journey .now b{color:#b3391f}
.next{background:#1b1a17;color:#fffdf8;border-radius:4px;padding:.6rem .9rem;font-size:.92rem;margin-bottom:1rem}
table.cal{width:100%;border-collapse:collapse;font-size:.76rem;table-layout:fixed}.cal th{font-size:.7rem;color:#8a8272;text-align:left;padding:.25rem .3rem;border-bottom:1px solid #1b1a17}
.cal td{border:1px solid #eee7d8;padding:.18rem .35rem;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.cal td.tm{color:#8a8272;border-left:none;width:3.6rem}
.cal td.booked{background:#b3391f;color:#fff;font-weight:600}.cal td.held{background:#fbedbe;color:#6f5200}.cal td.busy{background:#d8d0bd;color:#4b473e}.cal td.open{color:#1f5b25}.cal td.past{color:#c6bfae}
.quote{border-left:3px solid #b3391f;background:#f8f1e2;padding:.5rem .8rem;font-family:'Fraunces',Georgia,serif;font-style:italic;font-size:.95rem}
</style>"""


def head(n, title): st.markdown(f"<div class='h'><span class='num'>{n}</span>{title}</div>", unsafe_allow_html=True)


def clock(utc):
    try: return datetime.fromisoformat(utc).replace(tzinfo=ZoneInfo("UTC")).astimezone(IST).strftime("%H:%M:%S")
    except (TypeError, ValueError): return ""


def safe(text):
    import re
    return re.sub(r"([\\`*_\[\]()#!|~$])", lambda m: f"&#{ord(m[1])};", html.escape(text or "", quote=False)).replace("\n", "<br>")


def fit_companies():
    return [c for c in db.list_where("companies", order_by="qualification_score desc") if c["qualification_status"] in (qa.FIT, qa.REVIEW) and c["research_status"] != "FAILED" and (c["qualification_score"] or 0) >= qa.REVIEW_AT]


def why(co):
    det = json.loads(co["qualification_detail"] or "{}")
    dims = sorted((d for d in det.get("dimensions", []) if d.get("points") and d.get("evidence")), key=lambda d: -d["points"])[:2]
    bits = []
    for d in dims:
        link = f" <a href='{E(d['source_url'])}' target='_blank'>source</a>" if str(d.get("source_url", "")).startswith("http") else ""
        bits.append(f"<span class='why'>{E(d['dimension'].replace('_', ' ').capitalize())} <b>+{d['points']}</b>{link}</span>")
    return "".join(bits)


def progress_text():
    s = runner.STATE
    what = "Step 1 of 2, scoring every company" if s["phase"] == "Scoring" else "Step 2 of 2, contacts and drafts for the ones that fit"
    return f"{what}: {s['done']} of {s['total']} done"


def journey_state():
    """(steps, index of the one that needs attention, one sentence saying what to do)."""
    fits = fit_companies()
    mail = _mail()
    sent = {m["company_id"] for m in mail if m["direction"] == "OUT" and m["status"] == "SENT"}
    replied = {m["company_id"] for m in mail if m["direction"] == "IN"}
    meets = db.list_where("meetings", meeting_status="CONFIRMED")
    waiting = [c for c in fits if c["company_id"] not in sent and db.list_where("emails", company_id=c["company_id"])]
    steps = [("Find companies", f"{len(fits)} fit"), ("Review and send", f"{len(sent)} sent"), ("Replies", f"{len(replied)} replied"), ("Calls", f"{len(meets)} booked")]
    if runner.STATE["running"]: return steps, 0, progress_text() + ". Nothing to do yet."
    if not fits: return steps, 0, "Click New run (top right) to find companies."
    if waiting: return steps, 1, f"Read the draft for {waiting[0]['name']} and click Approve and send. {len(waiting)} waiting."
    if not replied: return steps, 2, "All sent. Replies appear on their own; the agent answers them."
    return steps, 3, "Replies are being handled. Booked calls show on the Calendar tab."


@st.fragment(run_every=2)
def headline():
    n, total = len(fit_companies()), len(db.list_where("companies"))
    st.markdown(f"<div class='hero'>List of companies</div><div class='lede'>{n} fit, picked from {total} researched.</div>", unsafe_allow_html=True)
    steps, now, todo = journey_state()
    st.markdown("<div class='journey'>" + "".join(f"<div class='{'now' if i == now else 'done' if i < now else ''}'><b>{i + 1}. {a}</b>{b}</div>" for i, (a, b) in enumerate(steps))
                + f"</div><div class='next'><b>Next:</b> {E(todo)}</div>", unsafe_allow_html=True)


@st.cache_data(ttl=60, show_spinner=False)
def _google_busy(first, last):
    """Real calendar's busy blocks, asked at most once a minute."""
    return calendar_service.busy_intervals(datetime.fromisoformat(first), datetime.fromisoformat(last))


def call_days(now, n=5):
    out, d = [], now.date()
    while len(out) < n:
        if d.weekday() < 5 and (d != now.date() or now.hour < config.DAY_END_HOUR - 1): out.append(d)
        d += timedelta(days=1)
    return out


def slot_grid(days, now, meetings, busy, names):
    """Rows of (time, [(css class, text) per day]). Booked beats held beats busy beats open."""
    spans = [(datetime.fromisoformat(m["start_time"]), datetime.fromisoformat(m["end_time"]), m) for m in meetings]
    rows = []
    for k in range((config.DAY_END_HOUR - config.DAY_START_HOUR) * 60 // config.MEETING_MINUTES):
        cells = []
        for d in days:
            a = datetime(d.year, d.month, d.day, config.DAY_START_HOUR, tzinfo=IST) + timedelta(minutes=k * config.MEETING_MINUTES)
            b = a + timedelta(minutes=config.MEETING_MINUTES)
            hit = [m for s, e, m in spans if a < e and b > s]
            booked = next((m for m in hit if m["meeting_status"] == "CONFIRMED"), None)
            held = next((m for m in hit if m["meeting_status"] == "PROPOSED"), None)
            if booked: cells.append(("booked", names.get(booked["company_id"], "Booked")))
            elif a <= now: cells.append(("past", "–"))
            elif held: cells.append(("held", f"Offered: {names.get(held['company_id'], '')}"))
            elif any(a < e and b > s for s, e in busy): cells.append(("busy", "Busy"))
            else: cells.append(("open", "Open"))
        rows.append((f"{a:%H:%M}", cells))
    return rows


@st.fragment(run_every=5)
def call_calendar():
    st.markdown("<div class='h'>Next five working days</div>", unsafe_allow_html=True)
    now = datetime.now(IST)
    days = call_days(now)
    meetings = [m for m in db.list_where("meetings") if m["meeting_status"] in ("CONFIRMED", "PROPOSED")]
    first = datetime(days[0].year, days[0].month, days[0].day, tzinfo=IST)
    last = datetime(days[-1].year, days[-1].month, days[-1].day, tzinfo=IST) + timedelta(days=1)
    real = calendar_service.mode() == "GOOGLE_CALENDAR"
    busy = _google_busy(first.isoformat(), last.isoformat()) if real else []
    names = {c["company_id"]: c["name"] for c in db.list_where("companies")}
    heads = "".join(f"<th>{d:%a %d %b}</th>" for d in days)
    body = "".join(f"<tr><td class='tm'>{t}</td>" + "".join(f"<td class='{c}'>{E(x)}</td>" for c, x in cells) + "</tr>" for t, cells in slot_grid(days, now, meetings, busy, names))
    st.markdown(f"<p class='muted'>30-minute calls, IST. {'Busy times come from your Google Calendar.' if real else 'Google Calendar is not connected, so only calls booked here are shown.'}</p>"
                f"<table class='cal'><tr><th></th>{heads}</tr>{body}</table>", unsafe_allow_html=True)


def added_at(utc):
    """When a company was added, in IST (stored in UTC)."""
    try: return datetime.fromisoformat(utc).replace(tzinfo=ZoneInfo("UTC")).astimezone(IST).strftime("%d %b, %H:%M IST")
    except Exception: return ""


def new_from_search():
    """Companies this run found beyond the typed list, newest first, dropped ones included."""
    from services.scraper import domain_of
    found = {domain_of(u) for u in runner.STATE["found"]}
    rows = [c for c in db.list_where("companies", order_by="company_id desc") if domain_of(c["website"]) in found]
    if not rows: return
    body = "".join(f"<tr><td><span class='co'>{E(c['name'])}</span></td><td><a href='{E(c['website'])}'>{E(domain_of(c['website']))}</a></td><td>{added_at(c['created_at'])}</td>"
                   f"<td>{'not scored yet' if c['qualification_score'] is None else format(c['qualification_score'], '.0f')}</td></tr>" for c in rows)
    st.markdown(f"<p class='muted'><b>{len(rows)} added by live search</b></p><table class='t c'><tr><th>Company</th><th>Website</th><th>Added</th><th>Score</th></tr>{body}</table>", unsafe_allow_html=True)


@st.fragment(run_every=2)
def companies_panel():
    head(1, "ICP-fit companies")
    rows = []
    chosen = selection.current([c["company_id"] for c in fit_companies()])
    for co in fit_companies():
        emails = db.list_where("emails", company_id=co["company_id"], order_by="email_id desc")
        ct = db.get("contacts", emails[0]["contact_id"]) if emails else None
        real = ct and not ct["is_simulated"]
        addr = ct["email"] if real and ct["email"] != mailbox.RECIPIENT else ""
        mark = " class='sel'" if co["company_id"] == chosen else ""
        rows.append(f"<tr{mark}><td><span class='co'>{E(co['name'])}</span><br><span class='score'>{co['qualification_score'] or 0:.0f}</span><br><span class='muted'>Added {added_at(co['created_at'])}</span></td><td>{why(co)}</td>"
                    f"<td>{E(ct['name']) if real else 'No named contact'}</td><td>{E(ct['designation']) if real else ''}</td>"
                    f"<td>{E(addr) or 'not found by Hunter'}</td></tr>")
    body = "".join(rows) or "<tr><td colspan=5 class='muted'>No companies yet. Start a run.</td></tr>"
    with st.container(height=470, border=False):
        st.markdown(f"<table class='t c'><tr><th>Company</th><th>Why it fits (with sources)</th><th>Contact</th><th>Designation</th><th>Email ID</th></tr>{body}</table>", unsafe_allow_html=True)
    new_from_search()
    ids = [c["company_id"] for c in fit_companies() if db.list_where("emails", company_id=c["company_id"])]
    if ids != st.session_state.get("live_ids"):
        st.session_state["live_ids"] = ids; st.rerun(scope="app")


def review_panel():
    head(2, "Review and send")
    ids = [c["company_id"] for c in fit_companies() if db.list_where("emails", company_id=c["company_id"])]
    if runner.STATE["phase"] == "Scoring": st.markdown("<p class='muted'>Waiting for every company to be scored. Contacts and drafts come next.</p>", unsafe_allow_html=True); return
    if not ids: st.markdown("<p class='muted'>Drafts appear here once scoring is done.</p>", unsafe_allow_html=True); return
    cid = st.pills("Company", ids, format_func=lambda i: db.get("companies", i)["name"], label_visibility="collapsed", **selection.bind("live_pick", ids)) or selection.current(ids)
    selection.refresh_if_changed()
    em = db.list_where("emails", company_id=cid, order_by="email_id desc")[0]
    k, sent = em["email_id"], em["sent_status"] != "NOT_SENT"
    st.markdown(f"<span class='muted'>To</span><br><b>{mailbox.RECIPIENT}</b>", unsafe_allow_html=True)
    subj = st.text_input("Subject", em["subject"], key=f"ls{k}", disabled=sent)
    body = st.text_area("Message", em["body"], height=170, key=f"lb{k}", disabled=sent)
    if sent: st.success("Sent. The reply will appear below."); return
    if em["approval_status"] == "REJECTED": st.warning("Rejected. Edit it and send, or leave it.")
    elif st.button("Reject draft", key=f"lrej{k}", width="stretch"): outreach_agent.reject_email(k, "rejected on the live page"); st.rerun()
    try:
        if st.button("Approve and send", type="primary", key=f"lsend{k}", disabled=not mailbox.configured(), width="stretch"):
            if (subj, body) != (em["subject"], em["body"]): outreach_agent.save_email_edit(k, subj, body, "")
            ok, msg = mailbox.send_outreach(k); st.session_state["flash"] = msg
            nxt = [i for i in ids if i != cid and db.list_where("emails", company_id=i, sent_status="NOT_SENT")]
            if ok and nxt: st.session_state["live_next"] = nxt[0]
            st.rerun()
    except outreach_agent.RuleViolation as ex: st.error(str(ex))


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
def ranking(key="live"):
    rows = db.list_where("companies", order_by="qualification_score desc")
    st.markdown(f"<div class='h'>Every company ranked by score ({len(rows)})</div>", unsafe_allow_html=True)
    low = st.slider("Show scores from", 0, 100, 0, key=f"rank_{key}")
    shown = [c for c in rows if (c["qualification_score"] or 0) >= low]
    chosen = st.session_state.get("company")
    body = "".join(
        f"<tr{' class=sel' if c['company_id'] == chosen else ''}><td>{n}</td><td><b>{E(c['name'])}</b></td>"
        f"<td style='width:34%'><div style='display:flex;gap:.6rem;align-items:center'><div style='flex:1;background:#e6e0d2;height:9px'>"
        f"<div style='width:{c['qualification_score'] or 0:.0f}%;height:9px;background:{'#8d877b' if c['qualification_status'] == qa.NOT_FIT else '#b3391f'}'></div></div>"
        f"<b>{c['qualification_score'] or 0:.0f}</b></div></td><td>{E(next_step(c['company_id']))}</td></tr>" for n, c in enumerate(shown, 1))
    with st.container(height=340, border=False):
        st.markdown(f"<table class='t'><tr><th>#</th><th>Company</th><th>Score</th><th>Recommended next step</th></tr>{body}</table>" if shown
                    else "<p class='muted'>No company at this score.</p>", unsafe_allow_html=True)


@st.fragment(run_every=2)
def counters():
    head(3, "Counters")
    mail = _mail(); secs = reply_seconds(mail)
    meetings = db.list_where("meetings", meeting_status="CONFIRMED")
    out = [m for m in mail if m["direction"] == "OUT" and m["status"] == "SENT"]
    ins = [m for m in mail if m["direction"] == "IN"]
    total, fit = len(db.list_where("companies")), len(fit_companies())
    values = [(total, "Companies shortlisted", ""), (fit, "ICP fit", "hot"), (len(out), "Emails sent", ""),
              (len(ins), "Replies received", ""), (len(meetings), "Meetings booked", "hot"), (f"{secs} s" if secs is not None else "–", "Average agent reply time", "")]
    for col, (v, label, cls) in zip(st.columns(6), values): col.markdown(f"<div class='tile {cls}'><b>{v}</b><span>{label}</span></div>", unsafe_allow_html=True)
    s = runner.STATE
    if s["running"]: st.progress(min(s["done"] / max(s["total"], 1), 1.0), text=progress_text())


@st.fragment(run_every=2)
def conversations():
    left, mid, right = st.columns([1, 2.1, 1.3])
    mail = _mail()
    latest = {}
    for m in mail: latest[m["company_id"]] = m["mail_id"]
    mailed = sorted(latest, key=lambda i: db.list_where("mail_log", company_id=i, order_by="mail_id")[0]["mail_id"])
    ids = mailed + [c["company_id"] for c in fit_companies() if c["company_id"] not in latest]
    with left.container(border=True, height=430, key="card_conv"):
        head(4, "Conversations")
        if not ids: st.markdown("<p class='muted'>Companies appear once they are scored.</p>", unsafe_allow_html=True); cid = None
        else:
            def title(i):
                mine = [m for m in mail if m["company_id"] == i]
                label = next((m["label"] for m in reversed(mine) if m["direction"] == "IN"), "Awaiting reply" if mine else "Not sent yet")
                return f"{db.get('companies', i)['name']} · {label}" + (f" · {len(mine)}" if mine else "")
            cid = st.radio("Conversation", ids, format_func=title, label_visibility="collapsed", **selection.bind("live_conv", ids))
            selection.refresh_if_changed()
    thread = [m for m in mail if m["company_id"] == cid]
    with mid.container(border=True, height=430, key="card_thread"):
        head(4, f"Full email chain - {E(db.get('companies', cid)['name'])}" if cid else "Full email chain")
        if cid and not thread: st.markdown("<p class='muted'>Nothing sent yet. Approve the draft above.</p>", unsafe_allow_html=True)
        for m in thread:
            out = m["direction"] == "OUT"
            who = ("Agent to prospect" if m["status"] == "SENT" else "Agent, not delivered") if out else "Prospect to agent"
            st.markdown(f"<div class='msg {'out' if out else 'in'}'><small><span>{who}</span><span>{clock(m['created_at'])}</span></small>{safe(m['body'])}</div>", unsafe_allow_html=True)
    with right.container(border=True, height=430, key="card_read"):
        head(5, "Agent's reading of the last reply")
        last = next((m for m in reversed(thread) if m["direction"] == "IN"), None)
        if not last: st.markdown("<p class='muted'>No reply yet.</p>", unsafe_allow_html=True); return
        label = last["label"] or "Hesitant"
        st.markdown(f"<span class='muted'>Label</span><br><span class='chip {CHIP.get(label, 'n')}'>{E(label)}</span>"
                    f"<br><br><span class='muted'>Reason</span><br>{E(last['reason'])}<br><br><span class='muted'>Exact words that decided it</span>"
                    f"<div class='quote'>{safe(last['quote'])}</div><br><span class='muted'>Recommended next step</span><br><b>{E(next_step(cid))}</b>", unsafe_allow_html=True)


@st.fragment(run_every=2)
def bottom():
    a, b, c = st.columns([1.4, 1.1, 1.1])
    with a.container(border=True, height=340, key="card_log"):
        head(6, "Action log")
        chosen = selection.current([c["company_id"] for c in fit_companies()])
        everything = st.toggle("All companies", key="log_all") or runner.STATE["running"] or not chosen
        rows = db.list_where("activity", order_by="activity_id desc") if everything else db.list_where("activity", company_id=chosen, order_by="activity_id desc")
        rows = rows[:40]
        body = "".join(f"<tr><td class='muted' style='width:5.2rem'>{clock(r['created_at'])}</td><td>{E(r['text'])}</td></tr>" for r in rows)
        st.markdown(f"<table class='t'>{body}</table>" if rows else "<p class='muted'>Nothing yet.</p>", unsafe_allow_html=True)
    with b.container(border=True, height=340, key="card_meet"):
        head(7, "Meetings")
        meets = db.list_where("meetings", meeting_status="CONFIRMED", order_by="start_time")
        chosen = selection.current([c["company_id"] for c in fit_companies()])
        body = "".join(f"<tr{' class=sel' if m['company_id'] == chosen else ''}><td><b>{E(db.get('companies', m['company_id'])['name'])}</b></td><td>{datetime.fromisoformat(m['start_time']).strftime('%a %d %b, %H:%M')}</td>"
                       f"<td><span class='chip {'g' if m['invite_sent'] else 'n'}'>{'Sent' if m['invite_sent'] else 'Not sent'}</span></td></tr>" for m in meets)
        st.markdown(f"<table class='t'><tr><th>Company</th><th>Time (IST)</th><th>Invite</th></tr>{body}</table>" if meets else "<p class='muted'>None booked yet.</p>", unsafe_allow_html=True)
    with c.container(border=True, height=340, key="card_score"):
        head(8, "Disagreement score")
        rows = db.list_where("corrections", order_by="correction_id")
        vals = [(r["disagreement"] or 0) / 100 for r in rows]
        if not vals: st.markdown("<p class='muted'>How far each approved email differs from the agent's draft. 0 = sent as written, 1 = rejected.</p>", unsafe_allow_html=True); return
        st.markdown(f"<span style='font-size:1.8rem;font-weight:700'>{sum(vals) / len(vals):.2f}</span> <span class='muted'>average across {len(vals)} reviewed drafts</span>", unsafe_allow_html=True)
        st.markdown("<p class='muted'>0 = sent as written, 1 = rejected. See each change on the Disagreement tab.</p>", unsafe_allow_html=True)


@st.cache_data(ttl=120, show_spinner="Reading your Gmail")
def _history(shown):
    return history.load(shown)


def earlier():
    """Conversations from before this run, straight from the mailbox."""
    st.markdown("<div class='step'>Earlier conversations</div>", unsafe_allow_html=True)
    if not st.toggle("Show emails from the last three days", key="show_history"): return
    convs, problem = _history(tuple(sorted(m["msg_id"] for m in db.list_where("mail_log") if m["msg_id"])))
    if problem: st.warning(problem); return
    if not convs: st.markdown("<p class='muted'>No earlier emails found.</p>", unsafe_allow_html=True); return
    when = lambda d: d.astimezone(IST).strftime("%d %b, %H:%M")
    body = "".join(f"<tr><td><b>{E(c['company'])}</b></td><td>{when(c['when'])}</td><td>{len(c['messages'])}</td><td>{c['replies']}</td>"
                   f"<td>{c['score'] or 'not recorded'}</td></tr>" for c in convs)
    with st.container(height=320, border=True):
        st.markdown(f"<table class='t'><tr><th>Company</th><th>Last email (IST)</th><th>Emails</th><th>Replies</th><th>Disagreement</th></tr>{body}</table>", unsafe_allow_html=True)
    i = st.selectbox("Open a company", range(len(convs)), format_func=lambda i: convs[i]["company"])
    with st.container(height=420, border=True):
        for who, at, text in convs[i]["messages"]:
            out = who == "Agent"
            st.markdown(f"<div class='msg {'out' if out else 'in'}'><small><span>{'Agent to prospect' if out else 'Prospect to agent'}</span><span>{when(at)}</span></small>{safe(text)}</div>", unsafe_allow_html=True)


def render():
    st.markdown(CSS, unsafe_allow_html=True)
    if "live_next" in st.session_state: st.session_state["company"] = st.session_state.pop("live_next")
    title, action = st.columns([5, 1])
    title.markdown("<div class='kicker'>Sprinto outreach agent</div>", unsafe_allow_html=True)
    with action.popover("New run", width="stretch", disabled=runner.STATE["running"]):
        st.write("Clears companies, emails and meetings, then researches these sites again.")
        sites = st.text_area("Websites, one per line", "\n".join(runner.TARGETS), height=200)
        find = st.checkbox("Also search Tavily for newly funded companies", value=tavily_service.available(), disabled=not tavily_service.available(),
                           help=None if tavily_service.available() else "Add TAVILY_API_KEY to use this.")
        if st.button("Clear and start", type="primary"):
            runner.reset(); runner.start([s.strip() for s in sites.splitlines() if s.strip()][:30], find=find)
            for k in ("live_ids", "company"): st.session_state.pop(k, None)
            st.rerun()
    headline()
    left, right = st.columns([1.9, 1], gap="medium")
    with left.container(border=True, key="card_companies"): companies_panel()
    with right.container(border=True, key="card_review"): review_panel()
    st.markdown("<div class='step'>Live conversations and results</div>", unsafe_allow_html=True)
    with st.container(border=True, key="card_counters"): counters()
    conversations()
    bottom()
    earlier()
