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
import pages
import selection
from database import db, seed
from services import mailbox, pipeline, gemini_service, followups
from agents import discovery_agent, feedback_agent, outreach_agent, qualification_agent as qa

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


def safe(text):
    """Show an outsider's text as plain text: no HTML, no markdown links or images."""
    return re.sub(r"([\\`*_\[\]()#!|~])", lambda m: f"&#{ord(m[1])};", html.escape(text, quote=False)).replace("\n", "<br>")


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
st.sidebar.markdown("### Sprinto Growth")
st.markdown(live_page.BASE_CSS, unsafe_allow_html=True)
MAIN, MORE = ["Live", "Intent", "Calendar", "Disagreement", "Cost"], ["Dashboard", "Companies", "Inbox", "Quality"]
menu = MAIN + (MORE if st.session_state.get("more") else [])
page = st.sidebar.radio("Menu", menu, key="nav", label_visibility="collapsed")
st.sidebar.toggle("More pages", key="more")
st.sidebar.markdown(f"<p class='muted' style='margin-top:2rem'>"
                    f"Email {'connected' if mailbox.configured() else 'not connected'}</p>", unsafe_allow_html=True)
if "flash" in st.session_state: st.toast(st.session_state.pop("flash"))


# ───────────────────────── Dashboard
def dashboard():
    st.title("Dashboard")
    rows = pipeline_rows()
    sent = {m["company_id"] for m in db.list_where("mail_log", direction="OUT", status="SENT")}
    replied = {m["company_id"] for m in db.list_where("mail_log", direction="IN")}
    meetings = db.list_where("meetings", meeting_status="CONFIRMED", order_by="start_time")
    cells = [("Researched", len(rows)), ("Pursuing", sum(r["Fit"] in ("Qualified", "Review") for r in rows)),
             ("To approve", sum(r["Stage"] == "Awaiting approval" for r in rows)), ("Contacted", len(sent)),
             ("Replied", len(replied)), ("Meetings", len(meetings))]
    for col, (label, n) in zip(st.columns(6), cells): col.metric(label, n, border=True)
    if not rows: st.info("Add a company on the Companies page to begin."); return

    names = {r["id"]: r["Company"] for r in rows}
    chosen = st.selectbox("Company", list(names), format_func=names.get, **selection.bind("dash_pick", list(names)))
    row = next(r for r in rows if r["id"] == chosen)
    st.markdown(f"**{row['Company']}** · score {row['Score']} · {row['Fit']} · {row['Stage']} · {row['Contact']}")

    waiting = [(r["Company"], needs_person(r["id"])) for r in rows if r["Stage"] == "Needs you"]
    if waiting:
        st.subheader("Needs you")
        for name, why in waiting: st.warning(f"**{name}**: {why}")

    with st.container(border=True, key="card_rank_dash"): live_page.ranking("dash")

    left, right = st.columns([3, 2], gap="large")
    with left:
        st.subheader("Fit score by company")
        d = pd.DataFrame(rows)[["Company", "Score", "Fit"]]
        bars = alt.Chart(d).mark_bar(color="#2a5bd7", cornerRadiusEnd=4, height=16).encode(
            x=alt.X("Score:Q", scale=alt.Scale(domain=[0, 100]), title=None), y=alt.Y("Company:N", sort="-x", title=None),
            tooltip=["Company", "Score", "Fit"])
        lines = alt.Chart(pd.DataFrame({"x": [qa.REVIEW_AT, qa.QUALIFY_AT]})).mark_rule(color="#9ca3af", strokeDash=[4, 4]).encode(x="x:Q")
        st.altair_chart((bars + lines).properties(height=max(180, 30 * len(d))), width="stretch")
        st.caption(f"Dashed lines: review from {qa.REVIEW_AT}, qualified from {qa.QUALIFY_AT}. Certified or late-stage companies are disqualified whatever the score.")
    with right:
        st.subheader("Upcoming meetings")
        if not meetings: st.markdown("<p class='muted'>None booked yet.</p>", unsafe_allow_html=True)
        for m in meetings:
            st.markdown(f"**{db.get('companies', m['company_id'])['name']}**  \n{datetime.fromisoformat(m['start_time']).strftime('%a %d %b, %H:%M IST')}")
        st.subheader(f"Activity: {row['Company']}")
        feed = db.query("select * from mail_log where company_id=? order by mail_id desc limit 6", (chosen,))
        if not feed: st.markdown("<p class='muted'>No emails yet.</p>", unsafe_allow_html=True)
        for m in feed:
            verb = "Reply from" if m["direction"] == "IN" else ("Email sent to" if m["status"] == "SENT" else "Send failed for")
            st.markdown(f"{verb} **{db.get('companies', m['company_id'])['name']}** <span class='muted'>{when(m['created_at'])}</span>", unsafe_allow_html=True)

    st.subheader("Pipeline")
    table = pd.DataFrame(rows).drop(columns="id")
    table.insert(0, "Selected", ["▶" if r["id"] == chosen else "" for r in rows])
    st.dataframe(table, hide_index=True, width="stretch",
                 column_config={"Website": st.column_config.LinkColumn(display_text=r"https?://(.*)"),
                                "Score": st.column_config.ProgressColumn(min_value=0, max_value=100, format="%d")})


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
    st.title("Companies")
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
    email_tab, fit_tab = st.tabs(["Email", "Why this score"])
    with email_tab: email_view(cid)
    with fit_tab:
        det = json.loads(co["qualification_detail"] or "{}")
        dims = [{"Signal": d["dimension"].replace("_", " ").capitalize(), "Points": d["points"], "Out of": d["max"], "Evidence": d["evidence"], "Source": d["source_url"] or None}
                for d in det.get("dimensions", []) if d.get("points") is not None]
        if dims: st.dataframe(pd.DataFrame(dims), hide_index=True, width="stretch", column_config={"Source": st.column_config.LinkColumn(display_text="Open")})
        else: st.markdown("<p class='muted'>No scored evidence.</p>", unsafe_allow_html=True)
        for flag in det.get("flags", []): st.markdown(f"<p class='muted'>{flag}</p>", unsafe_allow_html=True)


def email_view(cid):
    emails = db.list_where("emails", company_id=cid, order_by="email_id desc")
    if not emails:
        cts = db.list_where("contacts", company_id=cid, order_by="role_rank")
        if cts and st.button("Write draft", type="primary"): outreach_agent.generate_email(cid, cts[0]["contact_id"]); st.rerun()
        elif not cts: st.markdown("<p class='muted'>No draft: this company was disqualified or has no contact.</p>", unsafe_allow_html=True)
        return
    em = emails[0]; k = em["email_id"]
    sent = em["sent_status"] != "NOT_SENT"
    st.markdown(f"**To** {mailbox.RECIPIENT}")
    subj = st.text_input("Subject", em["subject"], key=f"s{k}", disabled=sent)
    body = st.text_area("Message", em["body"], height=270, key=f"b{k}", disabled=sent)
    if sent: st.success("Sent. Replies appear in the Inbox."); return
    why = st.text_input("Reason for changes (optional, used to improve future drafts)", key=f"w{k}")
    changed = (subj, body) != (em["subject"], em["body"])
    a, b, c, d, _ = st.columns([1.3, 1, 1, 1.1, 3])
    try:
        if a.button("Approve and send", type="primary", disabled=not mailbox.configured()):
            if changed: outreach_agent.save_email_edit(k, subj, body, why)
            ok, msg = mailbox.send_outreach(k); st.session_state["flash"] = msg; st.rerun()
        if b.button("Save", disabled=not changed): outreach_agent.save_email_edit(k, subj, body, why); st.session_state["flash"] = "Saved"; st.rerun()
        if c.button("Reject", disabled=em["approval_status"] == "REJECTED"): outreach_agent.reject_email(k, why); st.session_state["flash"] = "Rejected"; st.rerun()
        if d.button("Rewrite"): outreach_agent.generate_email(cid, em["contact_id"]); st.rerun()
    except outreach_agent.RuleViolation as ex: st.error(str(ex))
    used = len(json.loads(em["retrieved_corrections"] or "[]"))
    if used: st.markdown(f"<p class='muted'>Informed by {used} earlier correction{'s' if used > 1 else ''}.</p>", unsafe_allow_html=True)


# ───────────────────────── Inbox
@st.fragment(run_every=5)
def thread(cid):
    for m in db.list_where("mail_log", company_id=cid, order_by="mail_id"):
        out = m["direction"] == "OUT"
        head = ("Sprinto agent" if m["status"] == "SENT" else "Not delivered") if out else "Prospect"
        text = safe(m["body"])
        st.markdown(f"<div class='mail {'out' if out else 'in'}'><small>{head}  ·  {when(m['created_at'])}</small>{text}</div>", unsafe_allow_html=True)
    why = needs_person(cid)
    if why: st.warning(f"Needs you: {why}")
    nxt = followups.plan(cid)
    if nxt:
        label = "Close as no reply" if nxt["kind"] == "close" else f"Follow-up {nxt['number']} of {nxt['of']}"
        with st.expander(f"{label}, due {nxt['due'].astimezone(IST):%d %b}"):
            if nxt["body"]: st.text(nxt["body"])
            if st.button("Close now" if nxt["kind"] == "close" else "Send now", key=f"fu{cid}"):
                st.session_state["flash"] = followups.send_next(cid)[1]; st.rerun(scope="app")
    runs = db.list_where("agent_runs", company_id=cid, order_by="run_id desc")
    if not runs: return
    s = json.loads(runs[0]["state"])
    for col, (label, v) in zip(st.columns(4), [("Reply", s["reply_status"].replace("_", " ")), ("Meeting", s["meeting_status"].replace("_", " ")),
                                              ("Round", s["reply_round"]), ("CRM", "logged" if s["crm_logged"] else "open")]):
        col.metric(label, str(v).capitalize())
    with st.expander("Agent activity"):
        steps = [{"Step": t.get("tool") or t.get("node"), "Attempt": t.get("attempt", ""), "Result": t.get("error") or t.get("category") or ("ok" if t.get("ok") else ""),
                  "Action": t.get("action", "")} for t in json.loads(runs[0]["trace"])]
        st.dataframe(pd.DataFrame(steps).astype(str), hide_index=True, width="stretch")


def inbox():
    st.title("Inbox")
    ids = [r["company_id"] for r in db.query("select company_id, max(mail_id) m from mail_log where company_id>0 group by company_id order by m desc")]
    others = [r["company_id"] for r in db.query("select distinct company_id from emails") if r["company_id"] not in ids]
    if not ids + others: st.info("No conversations yet."); return
    cid = st.selectbox("Conversation", ids + others, format_func=lambda i: db.get("companies", i)["name"] + ("" if i in ids else "  ·  nothing sent yet"), **selection.bind("conv", ids + others))
    thread(cid)
    with st.expander("Test a prospect reply"):
        say = None
        for col, (label, text) in zip(st.columns(5), [("Interested", "Sounds interesting. Can we set up a call?"), ("Maybe", "Maybe next quarter, let's see how things go."), ("Remove me", "Not a fit, please remove us."),
                                                     ("Asks for details", "Can you send more information about what Sprinto does?"), ("Not interested", "Not interested, thanks.")]):
            if col.button(label): say = text
        with st.form("rf", clear_on_submit=True, border=False):
            typed = st.text_input("Reply text", placeholder="Let's do Monday 4 January 2027 at 11:00 IST")
            if st.form_submit_button("Submit") and typed.strip(): say = typed
        if say:
            with st.spinner("Replying"): mailbox.handle_reply(cid, say)
            st.rerun()


# ───────────────────────── Quality
def quality():
    st.title("Quality")
    rep = feedback_agent.disagreement_report(); o = rep["overall"]
    for col, (label, v) in zip(st.columns(4), [("Drafts reviewed", o["n"]), ("Edited", f"{o['edit_frequency']:.0f}%"), ("Rejected", f"{o['rejection_rate']:.0f}%"),
                                              ("Disagreement", o["score"] if o["score"] is not None else "–")]):
        col.metric(label, v, border=True)
    st.markdown(f"<p class='muted'>Disagreement runs from 0 (approved untouched) to 100 (rejected). Shown after {rep['min_n']} reviews; above {rep['flag_at']} keep a person in the loop.</p>", unsafe_allow_html=True)
    if rep["table"]: st.dataframe(pd.DataFrame(rep["table"]), hide_index=True, width="stretch")
    cos = {c["company_id"]: c["name"] for c in db.list_where("companies", order_by="qualification_score desc")}
    chosen = st.selectbox("Company", list(cos), format_func=cos.get, **selection.bind("qual_pick", list(cos))) if cos else None
    st.subheader(f"Corrections: {cos[chosen]}" if chosen else "Corrections")
    cr = db.list_where("corrections", company_id=chosen, order_by="correction_id desc") if chosen else []
    if cr: st.dataframe(pd.DataFrame(cr)[["decision", "change_pct", "segment", "stage", "contact_role", "why", "created_at"]], hide_index=True, width="stretch")
    else: st.markdown("<p class='muted'>Approve, edit or reject a draft to start the record.</p>", unsafe_allow_html=True)
    st.subheader("Do not contact")
    with st.form("dnc", clear_on_submit=True, border=False):
        a, b = st.columns([4, 1])
        dom = a.text_input("Domain", placeholder="customer.com", label_visibility="collapsed")
        if b.form_submit_button("Add") and dom.strip(): outreach_agent.add_do_not_contact(dom.strip())
    blocked = db.list_where("do_not_contact")
    if blocked: st.dataframe(pd.DataFrame(blocked)[["domain", "reason"]], hide_index=True, width="stretch")


{"Live": live_page.render, "Intent": pages.intent, "Calendar": pages.calendar, "Disagreement": pages.disagreement, "Cost": pages.cost, "Dashboard": dashboard, "Companies": companies, "Inbox": inbox, "Quality": quality}[page]()
