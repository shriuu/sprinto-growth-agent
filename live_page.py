"""One screen for demo day: everything the agent is doing, updating on its own."""
import html, json, zlib
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import altair as alt
import pandas as pd
import streamlit as st

from utils import config
import selection
from database import db
from services.nextstep import next_step
from services import mailbox, runner, tavily_service, calendar_service, history, handoff
from agents import outreach_agent, qualification_agent as qa

IST = ZoneInfo(config.MEETING_TZ)
E = lambda s: html.escape(str(s or ""))
CHIP = {"Interested": "g", "Needs more info": "b", "Hesitant": "y", "Not interested": "n", "Out of office": "n", "Blocked": "r"}
FONTS = "@import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap');"
BASE_CSS = "<style>" + FONTS + """
html,body,[data-testid="stAppViewContainer"],button,input,textarea{font-family:'Plus Jakarta Sans',sans-serif}
h1,h2,h3{font-family:'Plus Jakarta Sans',sans-serif!important;letter-spacing:-.02em;color:#10302b}
h1{font-weight:800!important}
[data-testid="stMain"] h3{border-left:5px solid #0f766e;padding-left:.7rem!important;margin-top:1.2rem}
[data-testid="stSidebar"] [role="radiogroup"]{gap:.15rem;width:100%}
[data-testid="stSidebar"] [role="radiogroup"] label{position:relative;padding:.55rem .7rem;border-radius:10px;width:100%;margin:0;border:1px solid transparent}
[data-testid="stSidebar"] [role="radiogroup"] div,[data-testid="stSidebar"] [role="radiogroup"] label{width:100%}
[data-testid="stSidebar"] [role="radiogroup"] label p{font-weight:600;font-size:.92rem}
[data-testid="stSidebar"] [role="radiogroup"] label:hover{background:rgba(255,255,255,.08)}
[data-testid="stSidebar"] [role="radiogroup"] label:has(input:checked){background:#fff;box-shadow:0 8px 18px -10px #000}
[data-testid="stSidebar"] [role="radiogroup"] label:has(input:checked) p,[data-testid="stSidebar"] [role="radiogroup"] label:has(input:checked) span{color:#10302b!important}
[data-testid="stSidebar"] [role="radiogroup"]>div:nth-child(2),[data-testid="stSidebar"] [role="radiogroup"]>div:nth-child(7){margin-top:2rem;position:relative}
[data-testid="stSidebar"] [role="radiogroup"]>div:nth-child(2)::before,[data-testid="stSidebar"] [role="radiogroup"]>div:nth-child(7)::before{position:absolute;left:.2rem;top:-1.4rem;font-size:.66rem;font-weight:800;letter-spacing:.14em;color:#7fbfb2}
[data-testid="stSidebar"] [role="radiogroup"]>div:nth-child(2)::before{content:"PIPELINE"}
[data-testid="stSidebar"] [role="radiogroup"]>div:nth-child(7)::before{content:"CHECKS"}
.st-key-card_actions{border:2px solid #ea580c!important}.h.nA{background:#ea580c}
.brand{display:flex;gap:.6rem;align-items:center;margin-bottom:.8rem}.brand span{display:flex;align-items:center;justify-content:center;width:2.2rem;height:2.2rem;border-radius:11px;background:#2dd4bf;color:#10302b;font-weight:800;font-size:1.2rem}
.brand b{display:block;color:#fff;font-size:.98rem;line-height:1.2}.brand small{color:#9fd0c6;font-size:.72rem}
[data-testid="stMetricLabel"] *{white-space:normal!important;overflow:visible!important;text-overflow:clip!important;font-weight:600}
[data-testid="stMetric"]{background:#fff;border:1px solid #dbe1ee!important;border-top:4px solid #0f766e!important;border-radius:12px;padding:12px 16px!important;box-shadow:0 6px 18px -12px #33406b}
[class*="st-key-card_"]{background:#fff;border:1px solid #dbe1ee!important;border-top:4px solid #0f766e!important;border-radius:14px;box-shadow:0 10px 28px -18px #33406b}
.st-key-card_review{border-top-color:#ea580c!important}.st-key-card_counters{border-top-color:#b45309!important}
.st-key-card_thread{border-top-color:#2563eb!important}.st-key-card_read{border-top-color:#9333ea!important}
.st-key-card_log{border-top-color:#64748b!important}.st-key-card_meet{border-top-color:#059669!important}.st-key-card_score{border-top-color:#dc2626!important}
[class*="st-key-card_"]{margin-bottom:1.1rem}
[data-testid="stMain"] h3{background:#10302b;color:#fff!important;border-radius:10px;padding:.55rem .9rem!important;margin-top:1.8rem}
[data-testid="stMain"] h3 a{display:none}
/* every section is one clear box, its heading held at the top while the inside scrolls */
[class*="st-key-card_"]{border-width:2px!important;border-style:solid!important;border-radius:12px!important;padding:.9rem 1rem!important;background:#fff}
.st-key-card_status{border-color:#334155!important;padding-bottom:1.6rem!important}.st-key-card_actions{border-color:#ea580c!important}.st-key-card_lastrun,.st-key-card_run{border-color:#0f766e!important}
[class*="st-key-card_"] [data-testid="stElementContainer"]:has(.h){position:sticky;top:-.9rem;z-index:6;background:#fff;padding-top:.15rem}
.st-key-card_status .journey div{border:1.5px solid #cbd5e1;border-top-width:5px}.st-key-card_status .next{margin-bottom:0}
[data-testid="stExpander"] details{border:2px solid #0f766e!important;border-radius:12px;background:#fff}
</style>"""
CSS = "<style>" + FONTS + """
.block-container{max-width:1400px;padding:2rem 2rem 3rem}
[data-testid="stSidebar"]{min-width:215px!important;max-width:215px!important}
.kicker{display:inline-block;background:#e6f4f1;color:#0f766e;border-radius:20px;padding:.3rem .9rem;text-transform:uppercase;letter-spacing:.12em;font-size:.72rem;font-weight:700}
.hero{font-size:2.7rem;line-height:1.15;font-weight:800;margin:.6rem 0 .2rem;color:#10302b;letter-spacing:-.03em}
.hl{color:#0f766e}
.lede{color:#55607d;max-width:46rem;margin-bottom:.9rem;font-size:1.05rem}
.step{background:#10302b;color:#fff;border-radius:10px;padding:.6rem 1rem;font-size:.82rem;font-weight:700;letter-spacing:.12em;text-transform:uppercase;margin:1.2rem 0 .6rem}
.h{font-weight:800;font-size:1.08rem;color:#fff;background:#0f766e;border-radius:9px;padding:.65rem .8rem;margin-bottom:.8rem}
.num{display:inline-flex;align-items:center;justify-content:center;width:1.6rem;height:1.6rem;border-radius:50%;background:#fff;color:#0f766e;font-size:.85rem;margin-right:.55rem}
.st-key-card_companies{border:2px solid #0f766e!important}.st-key-card_review{border:2px solid #c2410c!important}.st-key-card_counters{border:2px solid #92400e!important}.st-key-card_conv{border:2px solid #1d4ed8!important}.st-key-card_thread{border:2px solid #1d4ed8!important}.st-key-card_read{border:2px solid #7e22ce!important}.st-key-card_log{border:2px solid #334155!important}.st-key-card_meet{border:2px solid #047857!important}.st-key-card_score{border:2px solid #b91c1c!important}.h.n1{background:#0f766e}.h.n1 .num{color:#0f766e}.h.n2{background:#c2410c}.h.n2 .num{color:#c2410c}.h.n3{background:#92400e}.h.n3 .num{color:#92400e}.h.n4{background:#1d4ed8}.h.n4 .num{color:#1d4ed8}.h.n5{background:#7e22ce}.h.n5 .num{color:#7e22ce}.h.n6{background:#334155}.h.n6 .num{color:#334155}.h.n7{background:#047857}.h.n7 .num{color:#047857}.h.n8{background:#b91c1c}.h.n8 .num{color:#b91c1c}
.muted{color:#6b748f;font-size:.82rem}
table.t{width:100%;border-collapse:collapse;font-size:.83rem}.t th{text-align:left;color:#4a5578;background:#f1f3fb;font-weight:700;font-size:.68rem;text-transform:uppercase;letter-spacing:.08em;border-bottom:2px solid #c9d0e6;padding:.45rem .5rem}
.t td{border:none;border-bottom:1px solid #e9ecf5;padding:.65rem .5rem;vertical-align:top;overflow-wrap:anywhere}.t tr,.t th{border:none}
.t tr.sel td{background:#e6f4f1}.t tr.sel td:first-child{box-shadow:inset 4px 0 #0f766e}
.co{font-weight:800;font-size:1.02rem;white-space:nowrap;color:#10302b}.score{font-size:2rem;font-weight:800;line-height:1.1;color:#0f766e}
.why{display:block;margin-bottom:.2rem}
.tile{background:#e6f4f1;border-radius:12px;padding:.7rem .9rem;margin-bottom:.6rem;border:1px solid #c5e3dd}
.tile.hot{background:#fff4e2;border-color:#f3ddb4}.tile b{font-size:2.3rem;font-weight:800;display:block;line-height:1.15;color:#10302b}.tile span{color:#4a5578;font-size:.76rem;font-weight:600}
.fun{display:grid;grid-template-columns:7rem 1fr 2rem;gap:.6rem;align-items:center;font-size:.8rem;margin:.42rem 0}.fun i{display:block;height:11px;background:#0f766e;border-radius:6px;transition:width .6s}
.fun.last i{background:#059669}.fun b{text-align:right}
.chip{white-space:nowrap;display:inline-block;border-radius:20px;padding:.12rem .65rem;font-size:.73rem;font-weight:700}
.g{background:#d5f2e3;color:#0b6b45}.b{background:#dbe7fd;color:#1d46a8}.y{background:#fdeec2;color:#7a5200}.n{background:#e9ecf4;color:#434c66}.r{background:#fbdcd8;color:#a1201a}.demo{background:#fdeec2;color:#7a5200;font-size:.64rem;white-space:nowrap}
.msg{border-right:5px solid #2563eb;border-radius:10px;background:#eaf1ff;padding:.65rem .9rem;margin:0 0 .7rem 2.2rem;font-size:.86rem}
.msg.in{border-right:none;border-left:5px solid #059669;background:#e6f6ef;margin:0 2.2rem .7rem 0}
.msg small{display:flex;justify-content:space-between;color:#1d46a8;font-weight:700;margin-bottom:.25rem}.msg.in small{color:#0b6b45}
.journey{display:flex;gap:.6rem;margin:.2rem 0 .7rem}.journey div{flex:1;background:#fff;border:1px solid #dbe1ee;border-top:5px solid #c9d0e6;border-radius:12px;padding:.55rem .8rem;font-size:.8rem;color:#6b748f}
.journey div b{display:block;font-size:1.1rem;font-weight:800;color:#10302b}.journey .done{border-top-color:#059669}.journey .now{border-top-color:#ea580c;background:#fff5ee}.journey .now b{color:#c2410c}
.next{background:#10302b;color:#fff;border-radius:12px;border-left:6px solid #ea580c;padding:.75rem 1rem;font-size:.95rem;font-weight:600;margin-bottom:1.1rem}
table.cal{width:100%;border-collapse:collapse;font-size:.76rem;table-layout:fixed}.cal th{font-size:.7rem;color:#4a5578;text-align:left;padding:.25rem .3rem;border-bottom:2px solid #c9d0e6}
.cal td{border:1px solid #e9ecf5;padding:.18rem .35rem;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.cal td.tm{color:#6b748f;border-left:none;width:3.6rem}
.cal td.booked{background:#0f766e;color:#fff;font-weight:700}.cal td.held{background:#fdeec2;color:#7a5200}.cal td.busy{background:#d5daea;color:#434c66}.cal td.open{color:#0b6b45}.cal td.past{color:#b9c0d4}
.quote{border-left:4px solid #9333ea;background:#f5ecfe;border-radius:8px;padding:.55rem .85rem;font-style:italic;font-size:.93rem}
</style>"""


def head(n, title): st.markdown(f"<div class='h n{n}'><span class='num'>{n}</span>{title}</div>", unsafe_allow_html=True)


def clock(utc):
    try: return datetime.fromisoformat(utc).replace(tzinfo=ZoneInfo("UTC")).astimezone(IST).strftime("%H:%M:%S")
    except (TypeError, ValueError): return ""


def safe(text):
    import re
    return re.sub(r"([\\`*_\[\]()#!|~$])", lambda m: f"&#{ord(m[1])};", html.escape(text or "", quote=False)).replace("\n", "<br>")


def fit_companies():
    return [c for c in db.list_where("companies", order_by="qualification_score desc") if c["qualification_status"] in (qa.FIT, qa.REVIEW) and c["research_status"] != "FAILED" and (c["qualification_score"] or 0) >= qa.REVIEW_AT]


def newest_first():
    """The fit companies with the latest arrivals on top."""
    return sorted(fit_companies(), key=lambda c: c["company_id"], reverse=True)


def to_email():
    """Fit companies never written to, in this run or an earlier one. After the first email a company moves to Replies."""
    sent = {m["company_id"] for m in db.list_where("mail_log", direction="OUT", status="SENT")}
    before = history.contacted()
    return [c for c in newest_first() if c["company_id"] not in sent and c["name"].lower() not in before]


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
    steps, now, _ = journey_state()
    st.markdown("<div class='journey'>" + "".join(f"<div class='{'now' if i == now else 'done' if i < now else ''}'><b>{i + 1}. {a}</b>{b}</div>" for i, (a, b) in enumerate(steps))
                + "</div>", unsafe_allow_html=True)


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
def week_options(now, meetings):
    """{label: the five weekdays shown}: the coming two weeks, plus any later week with a booked call."""
    monday = now.date() - timedelta(days=now.weekday())
    booked = {}
    for m in meetings:
        d = datetime.fromisoformat(m["start_time"]).date()
        if m["meeting_status"] == "CONFIRMED" and d >= now.date():
            start = d - timedelta(days=d.weekday()); booked[start] = booked.get(start, 0) + 1
    span = lambda start: f"{start:%d %b} to {start + timedelta(days=4):%d %b}"
    calls = lambda start: f"  ({booked[start]} call{'s' if booked[start] > 1 else ''} booked)" if start in booked else ""
    out = {"Next 5 working days": call_days(now)}
    near = {monday + timedelta(weeks=1): "Next week", monday + timedelta(weeks=2): "In 2 weeks"}
    for start in sorted(set(near) | {w for w in booked if w > monday}):
        label = f"{near.get(start, 'Later')}: {span(start)}{calls(start)}"
        out[label] = [start + timedelta(days=i) for i in range(5)]
    return out


def call_about(m):
    """What a booked call is for, for the person taking it: who, why, and what they said."""
    co = db.get("companies", m["company_id"])
    ct = db.get("contacts", m["contact_id"]) if m.get("contact_id") else None
    said = [x["quote"] for x in db.list_where("mail_log", company_id=m["company_id"], direction="IN", order_by="mail_id") if x.get("quote")]
    lines = [f"{co['name']}: Sprinto intro call, 30 minutes", f"{datetime.fromisoformat(m['start_time']):%a %d %b, %H:%M} IST",
             "Purpose: compliance needs (SOC 2, ISO 27001) and how Sprinto helps"]
    if ct and not ct["is_simulated"] and ct["name"]: lines.append(f"With: {ct['name']}, {ct['designation']}")
    if co.get("qualification_score") is not None: lines.append(f"Fit score: {co['qualification_score']:.0f}")
    if said: lines.append(f'They said: "{said[-1][:120]}"')
    return "\n".join(lines)


def call_calendar():
    now = datetime.now(IST)
    meetings = [m for m in db.list_where("meetings") if m["meeting_status"] in ("CONFIRMED", "PROPOSED")]
    weeks = week_options(now, meetings)
    pick = st.selectbox("Which week", list(weeks), key="cal_week")
    days = weeks.get(pick) or call_days(now)
    first = datetime(days[0].year, days[0].month, days[0].day, tzinfo=IST)
    last = datetime(days[-1].year, days[-1].month, days[-1].day, tzinfo=IST) + timedelta(days=1)
    real = calendar_service.mode() == "GOOGLE_CALENDAR"
    busy = _google_busy(first.isoformat(), last.isoformat()) if real else []
    names = {c["company_id"]: c["name"] for c in db.list_where("companies")}
    heads = "".join(f"<th>{d:%a %d %b}</th>" for d in days)
    links = {names.get(m["company_id"]): calendar_service.event_links(m)[0] for m in meetings if m["meeting_status"] == "CONFIRMED"}
    about = {names.get(m["company_id"]): E(call_about(m)).replace("\n", "&#10;") for m in meetings if m["meeting_status"] == "CONFIRMED"}
    def cell(c, x):          # a click opens the details; joining is a second, deliberate click
        if c != "booked": return E(x)
        url = links.get(x)
        join = f"<br><a href='{E(url)}' target='_blank' style='display:inline-block;margin-top:8px;padding:6px 14px;border-radius:8px;background:#fff;color:#10302b;font-weight:700;text-decoration:none'>Join call</a>" if url else ""
        return (f"<details><summary style='cursor:pointer'><b>{E(x)}</b> &#9432;</summary><div style='font-size:13px;font-weight:400;margin-top:6px'>"
                f"{about.get(x, '').replace('&#10;', '<br>')}{join}</div></details>")
    body = "".join(f"<tr><td class='tm'>{t}</td>" + "".join(f"<td class='{c}'>{cell(c, x)}</td>" for c, x in cells) + "</tr>" for t, cells in slot_grid(days, now, meetings, busy, names))
    st.markdown(f"<p class='muted'>30-minute calls, IST{'' if real else ' · Google Calendar not connected'}</p>"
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
    chosen = selection.current([c["company_id"] for c in to_email()])
    from services.scraper import domain_of
    found = {domain_of(u) for u in runner.STATE["found"]}
    for co in to_email():
        new = " <span class='chip y'>New</span>" if domain_of(co["website"]) in found else ""
        emails = db.list_where("emails", company_id=co["company_id"], order_by="email_id desc")
        ct = db.get("contacts", emails[0]["contact_id"]) if emails else None
        real = ct and not ct["is_simulated"]
        addr = ct["email"] if real and ct["email"] != mailbox.RECIPIENT else ""
        mark = " class='sel'" if co["company_id"] == chosen else ""
        rows.append(f"<tr{mark}><td><span class='co'>{E(co['name'])}</span>{new}<br><span class='score'>{co['qualification_score'] or 0:.0f}</span><br><span class='muted'>Added {added_at(co['created_at'])}</span></td><td>{why(co)}</td>"
                    f"<td>{E(ct['name']) if real else 'No named contact'}</td><td>{E(ct['designation']) if real else ''}</td>"
                    f"<td>{E(addr) or 'not found by Hunter'}</td></tr>")
    body = "".join(rows) or "<tr><td colspan=5 class='muted'>No company waiting for a first email.</td></tr>"
    with st.container(height=470, border=False):
        st.markdown(f"<table class='t c'><tr><th>Company</th><th>Why it fits (with sources)</th><th>Contact</th><th>Designation</th><th>Email ID</th></tr>{body}</table>", unsafe_allow_html=True)
    new_from_search()
    ids = [c["company_id"] for c in to_email() if db.list_where("emails", company_id=c["company_id"])]
    if ids != st.session_state.get("live_ids"):
        st.session_state["live_ids"] = ids; st.rerun(scope="app")


def review_panel():
    head(2, "Review and send")
    ids = [c["company_id"] for c in to_email() if db.list_where("emails", company_id=c["company_id"])]
    if runner.STATE["phase"] == "Scoring": st.markdown("<p class='muted'>Scoring companies…</p>", unsafe_allow_html=True); return
    if not ids: st.markdown("<p class='muted'>No draft waiting.</p>", unsafe_allow_html=True); return
    cid = st.pills("Company", ids, format_func=lambda i: db.get("companies", i)["name"], label_visibility="collapsed", **selection.bind("live_pick", ids)) or selection.current(ids)
    selection.refresh_if_changed()
    em = db.list_where("emails", company_id=cid, order_by="email_id desc")[0]
    k, sent = em["email_id"], em["sent_status"] != "NOT_SENT"
    st.markdown(f"<span class='muted'>To</span><br><b>{mailbox.RECIPIENT}</b>", unsafe_allow_html=True)
    subj = st.text_input("Subject", em["subject"], key=f"ls{k}", disabled=sent)
    body = st.text_area("Message", em["body"], height=170, key=f"lb{k}", disabled=sent)
    if sent: st.success("Sent."); return
    if em["approval_status"] == "REJECTED": st.warning("Rejected.")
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
        f"<td style='width:34%'><div style='display:flex;gap:.6rem;align-items:center'><div style='flex:1;background:#e9ecf5;height:9px'>"
        f"<div style='width:{c['qualification_score'] or 0:.0f}%;height:9px;background:{'#aab2ca' if c['qualification_status'] == qa.NOT_FIT else '#0f766e'}'></div></div>"
        f"<b>{c['qualification_score'] or 0:.0f}</b></div></td><td>{E(next_step(c['company_id']))}</td></tr>" for n, c in enumerate(shown, 1))
    with st.container(height=340, border=False):
        st.markdown(f"<table class='t'><tr><th>#</th><th>Company</th><th>Score</th><th>Recommended next step</th></tr>{body}</table>" if shown
                    else "<p class='muted'>No company at this score.</p>", unsafe_allow_html=True)


def found_table():
    """Every company the agent has looked at, newest first, with where it stands."""
    new = {w.rstrip("/") for w in runner.STATE["found"]}
    body = ""
    for c in db.list_where("companies", order_by="company_id desc"):
        site = c["website"].split("//")[-1].strip("/")
        score = c["qualification_score"]
        if score is None: result = "Reading…"
        elif c["qualification_status"] == "NOT A FIT" or score < qa.REVIEW_AT: result = "Dropped"
        else: result = "Fit" if score >= qa.QUALIFY_AT else "Review"
        site_url = c["website"].rstrip("/")
        source = "Y Combinator" if site_url in {w.rstrip("/") for w in runner.STATE["yc"]} else "Tavily search" if site_url in new else "Website list"
        body += (f"<tr><td><b>{E(c['name'])}</b><br><span class='muted'>{E(site)}</span></td><td>{source}</td>"
                 f"<td>{'–' if score is None else f'{score:.0f}'}</td><td>{result}</td></tr>")
    return f"<table class='t'><tr><th>Company</th><th>Found by</th><th>Score</th><th>Result</th></tr>{body}</table>"


@st.fragment(run_every=2)
def run_controls():
    """New run, and Stop run while one is going."""
    if runner.STATE["running"]:          # the menu is replaced, so it cannot stay open over Stop run
        st.button("New run", key="new_busy", width="stretch", disabled=True)
        stopping = runner.STATE["stop"]
        if st.button("Stopping…" if stopping else "Stop run", key="stop_run", width="stretch", disabled=stopping, icon=":material/stop_circle:", type="primary"):
            runner.stop(); st.rerun()
        return
    with st.popover("New run", width="stretch"):
        sites = st.text_area("Websites, one per line", "\n".join(runner.TARGETS), height=200)
        find = st.checkbox("Also search Tavily and Y Combinator for more companies", value=tavily_service.available(), disabled=not tavily_service.available(),
                           help=None if tavily_service.available() else "Add TAVILY_API_KEY to use this.")
        empty = st.checkbox("Start from empty (removes current companies, emails and meetings)")
        if st.button("Start run", type="primary"):
            if empty: runner.reset()
            runner.start([s.strip() for s in sites.splitlines() if s.strip()][:30], find=find)
            for k in ("live_ids", "company"): st.session_state.pop(k, None)
            st.rerun()


@st.fragment(run_every=3)
def actions():
    """Everything that is waiting on you: first emails to approve, and conversations the agent handed over."""
    waiting = [c["name"] for c in to_email() if db.list_where("emails", company_id=c["company_id"], sent_status="NOT_SENT", approval_status="PENDING")]
    handed = handoff.items()
    with st.container(border=True, key="card_actions"):
        st.markdown(f"<div class='h nA'>Needs your action ({len(handed) + bool(waiting)})</div>", unsafe_allow_html=True)
        if waiting: st.markdown(f"**First email to approve:** {E(', '.join(waiting))}")
        for item in handed:
            a, b = st.columns([6, 1])
            a.markdown(f"**{E(item['Company'])}** · {E(item['why'])}  \n<span class='muted'>They wrote: <i>{E(item['words'])}</i></span>", unsafe_allow_html=True)
            if b.button("Done", key=f"done{item['at']}", width="stretch"): handoff.mark_done(item); st.rerun()
        if not (waiting or handed): st.markdown("<p class='muted'>Nothing.</p>", unsafe_allow_html=True)


@st.fragment(run_every=2)
def last_run():
    """How the last run went, and what it found."""
    last = runner.STATE["last"]
    with st.container(border=True, key="card_lastrun"):
        if not last:
            st.markdown(f"**Last run:** none since the app started. Showing {db.count('companies')} starting companies, {len(fit_companies())} of them fit.")
            return
        at = last["started"].astimezone(IST).strftime("%d %b, %H:%M IST")
        if runner.STATE["running"]: status, chip = f"Running: {progress_text()}", "y"
        elif last["error"]: status, chip = f"Stopped with an error ({last['error']})", "r"
        elif last.get("stopped"): status, chip = f"Stopped by you after {int((last['finished'] - last['started']).total_seconds())} seconds", "r"
        else: status, chip = f"Completed in {int((last['finished'] - last['started']).total_seconds())} seconds", "g"
        st.markdown(f"**Last run:** started {at} &nbsp; <span class='chip {chip}'>{E(status)}</span>", unsafe_allow_html=True)
        if runner.STATE["running"]: return
        for col, (label, key) in zip(st.columns(5), (("Researched", "researched"), ("New from search", "new"), ("Fit", "fit"), ("Not fit", "dropped"), ("Drafts written", "drafts"))):
            col.metric(label, last[key])


@st.fragment(run_every=1)
def run_log():
    """During a run: the companies found, beside what the agent is doing right now. Kept afterwards."""
    s = runner.STATE
    rows = db.list_where("activity", order_by="activity_id desc")
    if not (s["running"] or rows or db.count("companies")): return

    def both():
        left, right = st.columns([1.3, 1])
        left.markdown(f"**Companies found: {len(db.list_where('companies'))}**")
        with left.container(height=300, border=False): st.markdown(found_table(), unsafe_allow_html=True)
        right.markdown("**Live log, newest first**")
        with right.container(height=300, border=False):
            body = "".join(f"<tr><td class='muted' style='width:5.2rem'>{clock(r['created_at'])}</td><td>{E(r['text'])}</td></tr>" for r in rows[:200])
            st.markdown(f"<table class='t'>{body}</table>", unsafe_allow_html=True)

    if s["running"]:
        with st.container(border=True, key="card_run"):
            st.markdown("<div class='h'>The agent is searching and scoring</div>", unsafe_allow_html=True)
            st.progress(min(s["done"] / max(s["total"], 1), 1.0), text=progress_text())
            both()
    else:
        with st.expander("Companies found and what the agent did", expanded=bool(s["total"])): both()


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


def past_conversations():
    """Emails from before this run, keyed like the live ones: the company's id, or a stable negative id if it is not in this run."""
    mail = db.list_where("mail_log")
    convs, loading = history.earlier([m["msg_id"] for m in mail if m["msg_id"]])
    now = {m["company_id"] for m in mail}          # a company with a conversation in this run shows only that one
    ours = {c["name"].lower(): c["company_id"] for c in db.list_where("companies") if c["name"]}
    keyed = {ours.get(c["company"].lower(), -zlib.crc32(c["company"].lower().encode()) - 1): c for c in convs}
    return {k: c for k, c in keyed.items() if k not in now}, loading


def stamp(d): return d.astimezone(IST).strftime("%d %b, %H:%M")


def direction(out, company):
    """Whose message it is."""
    return "Sprinto" if out else E(company)


def bubble(out, who, at, body):
    st.markdown(f"<div class='msg {'out' if out else 'in'}'><small><span>{who}</span><span>{at}</span></small>{safe(body)}</div>", unsafe_allow_html=True)


@st.fragment(run_every=2)
def conversations():
    left, mid, right = st.columns([1, 2.1, 1.3])
    mail = _mail()
    past, loading = past_conversations()
    latest = {}
    for m in mail: latest[m["company_id"]] = m["mail_id"]
    mailed = sorted(latest, key=lambda i: db.list_where("mail_log", company_id=i, order_by="mail_id")[0]["mail_id"])
    ids = mailed + [c["company_id"] for c in fit_companies() if c["company_id"] not in latest]
    ids += [i for i in past if i not in ids]
    name = lambda i: past[i]["company"] if i < 0 else db.get("companies", i)["name"]
    with left.container(border=True, height=430, key="card_conv"):
        head(4, "Conversations")
        if loading: st.caption("Loading…")
        if not ids: st.markdown("<p class='muted'>No companies yet.</p>", unsafe_allow_html=True); cid = None
        else:
            def title(i):
                mine = [m for m in mail if m["company_id"] == i]
                before = len(past[i]["messages"]) if i in past else 0
                if mine: label = next((m["label"] for m in reversed(mine) if m["direction"] == "IN"), "Awaiting reply")
                else: label = "Earlier" if before else "Not sent yet"
                return f"{name(i)} · {label}" + (f" · {len(mine) + before}" if mine or before else "")
            find = st.text_input("Search company", key="conv_search", placeholder="Search company", label_visibility="collapsed", icon=":material/search:").strip().lower()
            shown = [i for i in ids if find in name(i).lower()]
            if not shown: st.markdown("<p class='muted'>No company matches.</p>", unsafe_allow_html=True); cid = selection.current(ids)
            else:
                cid = st.radio("Conversation", shown, format_func=title, label_visibility="collapsed", **selection.bind("live_conv", shown))
                selection.refresh_if_changed()
    thread = [m for m in mail if m["company_id"] == cid]
    old = past.get(cid)
    with mid.container(border=True, height=430, key="card_thread"):
        head(4, f"Full email chain - {E(name(cid))}" if cid else "Full email chain")
        for who, at, body in old["messages"] if old else []:
            bubble(who == "Agent", direction(who == "Agent", name(cid)), stamp(at), body)
        if cid and not thread:
            note = "Nothing sent in this run yet." if old else "Nothing sent yet."
            st.markdown(f"<p class='muted'>{note}</p>", unsafe_allow_html=True)
        for m in thread:
            out = m["direction"] == "OUT"
            who = direction(out, name(cid)) + (" · not delivered" if out and m["status"] != "SENT" else "")
            bubble(out, who, clock(m["created_at"]), m["body"])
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
        scored = [c for c in past_conversations()[0].values() if c["score"] is not None]
        vals = [(r["disagreement"] or 0) / 100 for r in rows]
        earlier_table = "".join(f"<tr><td>{E(c['company'])}</td><td>{E(c['score'])}</td></tr>" for c in scored)
        if earlier_table: earlier_table = f"<table class='t'><tr><th>Earlier first emails</th><th>Score</th></tr>{earlier_table}</table>"
        if not vals:
            st.markdown("<p class='muted'>0 = sent as written, 1 = rejected</p>" + earlier_table, unsafe_allow_html=True); return
        st.markdown(f"<span style='font-size:1.8rem;font-weight:700'>{sum(vals) / len(vals):.2f}</span> <span class='muted'>average across {len(vals)} reviewed drafts</span>", unsafe_allow_html=True)
        st.markdown("<p class='muted'>0 = sent as written, 1 = rejected</p>" + earlier_table, unsafe_allow_html=True)


def render():
    st.markdown(CSS, unsafe_allow_html=True)
    if "live_next" in st.session_state: st.session_state["company"] = st.session_state.pop("live_next")
    title, action = st.columns([5, 1])
    title.markdown("<div class='kicker'>Sprinto outreach agent</div>", unsafe_allow_html=True)
    with action: run_controls()
    with st.container(border=True, key="card_status"): headline()
    actions()
    last_run()
    run_log()
    left, right = st.columns([1.9, 1], gap="medium")
    with left.container(border=True, height=640, key="card_companies"): companies_panel()
    with right.container(border=True, height=640, key="card_review"): review_panel()
    st.markdown("<div class='step'>Live conversations and results</div>", unsafe_allow_html=True)
    with st.container(border=True, key="card_counters"): counters()
    conversations()
    bottom()
