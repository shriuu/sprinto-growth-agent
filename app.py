"""Sprinto Growth: outbound pipeline for compliance sales. Every number on screen comes from the database."""
import html, json, os, re
from datetime import datetime
from zoneinfo import ZoneInfo
import altair as alt
import pandas as pd
import streamlit as st

try:      # a hosted deployment keeps keys in Streamlit secrets; expose them before config is read
    for _k, _v in st.secrets.items():
        if isinstance(_v, (str, int, float, bool)): os.environ.setdefault(_k, str(_v))
except Exception:
    pass

from utils import config
import live_page
import evals_view
import clients_view
import pages
import pipeline_view
import report_view
import selection
from database import db, seed
from services import mailbox, pipeline, gemini_service, followups
from agents import discovery_agent, outreach_agent, qualification_agent as qa

st.set_page_config(page_title="Sprinto Growth", layout="wide")
st.markdown("""<style>
.block-container{padding-top:2.2rem;padding-bottom:3rem;max-width:1160px}
h1{font-size:1.55rem!important;font-weight:650!important;letter-spacing:-.01em}
h2,h3{font-size:1.02rem!important;font-weight:620!important}
[data-testid="stMetricValue"]{font-size:1.7rem}
[data-testid="stSidebar"] [role="radiogroup"] label>div>div:not([data-testid="stMarkdownContainer"]){display:none}
[data-testid="stSidebar"] [role="radiogroup"] label{padding:.42rem .7rem;border-radius:7px;width:100%}
[data-testid="stSidebar"] [role="radiogroup"] label:has(input:checked),[data-testid="stSidebar"] [role="radiogroup"] label[data-selected="true"]{background:#e6ecfb;font-weight:620}
[data-testid="stHeaderActionElements"],footer{display:none}
.muted{color:#6b7280;font-size:.86rem}
.mail{border:1px solid #e5e7eb;border-radius:10px;padding:.85rem 1rem;margin-bottom:.7rem;overflow-wrap:anywhere}
.mail.in{background:#f6f7f9;margin-right:12%}.mail.out{margin-left:12%}
.mail small{display:block;color:#6b7280;margin-bottom:.4rem}
</style>""", unsafe_allow_html=True)

IST = ZoneInfo(config.MEETING_TZ)
FIT = {"ICP FIT": "Qualified", "REVIEW REQUIRED": "Review", "NOT A FIT": "Not a fit"}


@st.cache_resource
def _boot():       # once per server: load the starting companies and begin answering replies
    db.init_db()           # adds any new columns to an older database
    seed.load_if_empty()
    if mailbox.configured() and not os.getenv("DISABLE_POLLER"): return mailbox.start_poller()


_boot()


def when(utc):
    try: return datetime.fromisoformat(utc).replace(tzinfo=ZoneInfo("UTC")).astimezone(IST).strftime("%d %b, %H:%M")
    except (ValueError, TypeError): return ""


def person(ct):
    if not ct: return "No contact"
    if ct["is_simulated"]: return f"No named contact ({ct['designation'].replace(' (simulated)', '')})"
    return f"{ct['name']}, {ct['designation']}"


def needs_person(cid):
    """Why a human has to look at this conversation, or ''."""
    runs = db.list_where("agent_runs", company_id=cid, order_by="run_id desc")
    out = (runs[0]["outcome"] or "") if runs else ""
    return out.split(": ", 1)[-1] if out.startswith(("ESCALATED", "ABORTED")) else ""


def found_email(ct):
    """The address Hunter found, shown for reference. Nothing is ever sent to it."""
    if not ct or ct["is_simulated"] or not ct["email"] or ct["email"] == mailbox.RECIPIENT: return ""
    return ct["email"]


def next_follow_up(cid):
    p = followups.plan(cid)
    if not p: return ""
    what = "close" if p["kind"] == "close" else f"{p['number']} of {p['of']}"
    return f"{p['due'].astimezone(IST):%d %b} ({what})"


def pipeline_rows():
    rows = []
    for co in db.list_where("companies", order_by="qualification_score desc"):
        cid = co["company_id"]
        mails = db.list_where("mail_log", company_id=cid)
        emails = db.list_where("emails", company_id=cid, order_by="email_id desc")
        ct = db.get("contacts", emails[0]["contact_id"]) if emails else None
        if db.list_where("meetings", company_id=cid, meeting_status="CONFIRMED"): stage = "Meeting booked"
        elif co["prospect_status"] in ("NOT_INTERESTED", "CLOSED_NOT_INTERESTED"): stage = "Closed, do not contact"
        elif co["prospect_status"] == "NO_REPLY": stage = "Closed, no reply"
        elif needs_person(cid): stage = "Needs you"
        elif any(m["direction"] == "IN" for m in mails): stage = "In conversation"
        elif any(m["direction"] == "OUT" and m["status"] == "SENT" for m in mails): stage = "Sent"
        elif co["qualification_status"] == "NOT A FIT": stage = "Disqualified"
        elif emails: stage = "Rejected draft" if emails[0]["approval_status"] == "REJECTED" else "Awaiting approval"
        else: stage = "Researched"
        rows.append({"id": cid, "Company": co["name"], "Website": co["website"], "Fit": FIT.get(co["qualification_status"], "Not scored"),
                     "Score": int(co["qualification_score"] or 0), "Stage": stage, "Next follow-up": next_follow_up(cid), "Contact": person(ct), "Email (Hunter)": found_email(ct)})
    return rows


# ───────────────────────── navigation
st.sidebar.markdown("<div class='brand'><span>S</span><div><b>Sprinto Growth</b><small>Outreach agent</small></div></div>", unsafe_allow_html=True)
st.markdown(live_page.BASE_CSS, unsafe_allow_html=True)
# in the order the work happens: run it, then look at companies, replies, calls and the totals
MENU = {"Live": ("bolt", "Live"), "Companies": ("account_tree", "Agent pipeline"), "Intent": ("forum", "Replies"), "Clients": ("handshake", "Clients"),
        "Calendar": ("event", "Calls"), "Dashboard": ("bar_chart", "Weekly report"), "Disagreement": ("rule", "Disagreement"), "Cost": ("payments", "Cost"), "Evals": ("task_alt", "Evals")}
page = st.sidebar.radio("Menu", list(MENU), format_func=lambda k: f':material/{MENU[k][0]}: {MENU[k][1]}', key="nav", label_visibility="collapsed")
st.sidebar.markdown(f"<p class='muted' style='margin-top:2rem'>"
                    f"Email {'connected' if mailbox.configured() else 'not connected'}</p>", unsafe_allow_html=True)
if "flash" in st.session_state: st.toast(st.session_state.pop("flash"))


# ───────────────────────── Dashboard
def dashboard():
    st.title("Weekly report")
    report_view.render()
    st.subheader("Right now")
    rows = pipeline_rows()
    sent = {m["company_id"] for m in db.list_where("mail_log", direction="OUT", status="SENT")}
    replied = {m["company_id"] for m in db.list_where("mail_log", direction="IN")}
    meetings = db.list_where("meetings", meeting_status="CONFIRMED", order_by="start_time")
    cells = [("Researched", len(rows)), ("Pursuing", sum(r["Fit"] in ("Qualified", "Review") for r in rows)),
             ("To approve", sum(r["Stage"] == "Awaiting approval" for r in rows)), ("Contacted", len(sent)),
             ("Replied", len(replied)), ("Meetings", len(meetings))]
    for col, (label, n) in zip(st.columns(3) + st.columns(3), cells): col.metric(label, n, border=True)
    if not rows: st.info("Add a company on the Companies page to begin."); return

    waiting = [(r["Company"], needs_person(r["id"])) for r in rows if r["Stage"] == "Needs you"]
    if waiting:
        st.subheader("Needs you")
        for name, why in waiting: st.warning(f"**{name}**: {why}")



# ───────────────────────── Companies
def add_and_open(urls):
    last = None
    for u in urls:
        with st.status(u, expanded=True) as box:
            cid, err = pipeline.add_company(u, note=st.write)
            box.update(label=f"{u}: {err or 'done'}", state="error" if err else "complete", expanded=False)
        last = cid or last
    if last: st.session_state["open_next"] = last; st.rerun()


def companies():
    st.markdown(live_page.CSS, unsafe_allow_html=True)
    st.title("Agent pipeline")
    with st.expander("Add companies", expanded=not db.count("companies")):
        with st.form("add", clear_on_submit=True, border=False):
            url = st.text_input("Website", placeholder="company.com")
            if st.form_submit_button("Research") and url.strip(): st.session_state["queue"] = [url.strip()]
        up = st.file_uploader("Or upload a list (CSV with a website column)", type=["csv", "txt"])
        if up and st.button("Research the list"):
            found = discovery_agent.parse_company_list(up.getvalue())
            if found["error"]: st.error(found["error"])
            else: st.session_state["queue"] = [r["website"] for r in found["rows"] if r.get("website")][:10]
    if st.session_state.get("queue"): add_and_open(st.session_state.pop("queue"))

    rows = pipeline_rows()
    if not rows: return
    st.subheader("All companies, stage by stage")
    pipeline_view.funnel()
    st.subheader("One company, step by step")
    ids, names = [r["id"] for r in rows], {r["id"]: f"{r['Company']}  ·  {r['Score']}  ·  {r['Fit']}" for r in rows}
    if "open_next" in st.session_state: st.session_state["company"] = st.session_state.pop("open_next")
    cid = st.selectbox("Company", ids, format_func=names.get, **selection.bind("open", ids))
    co = db.get("companies", cid)
    row = next(r for r in rows if r["id"] == cid)

    st.subheader(co["name"])
    st.markdown(f"<span class='muted'>{co['website']}  ·  {row['Stage']}  ·  {row['Contact']}</span>", unsafe_allow_html=True)
    if co["description"]: st.write(co["description"])
    if co["qualification_status"] == "NOT A FIT": st.warning(co["qualification_reason"])
    elif co["research_status"] == "FAILED": st.warning("The website could not be read. Treat any draft as generic.")
    people = [{"Name": c["name"], "Role": c["designation"], "Email (Hunter)": found_email(c)} for c in db.list_where("contacts", company_id=cid, order_by="role_rank") if found_email(c)]
    if people: st.dataframe(pd.DataFrame(people), hide_index=True, width="stretch")
    pipeline_view.render(cid)
    st.markdown("<p class='muted'>Review and send the email on the Live page.</p>", unsafe_allow_html=True)
    st.divider()
    pages.scoring({r["id"] for r in rows})
    with st.expander("Ranked by score, with the next step for each"): live_page.ranking("companies")


{"Live": live_page.render, "Intent": pages.intent, "Calendar": pages.calendar, "Disagreement": pages.disagreement, "Cost": pages.cost, "Dashboard": dashboard, "Companies": companies, "Clients": clients_view.render, "Evals": evals_view.render}[page]()
