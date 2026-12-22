"""Sprinto Growth Intelligence Agent: Streamlit dashboard. Every number comes from SQLite."""
import json, time
from datetime import date, datetime, time as dtime, timedelta
import os
import pandas as pd
import streamlit as st

try:      # a hosted deployment keeps keys in Streamlit secrets; expose them before config is read
    for _k, _v in st.secrets.items():
        if isinstance(_v, (str, int, float, bool)): os.environ.setdefault(_k, str(_v))
except Exception:
    pass

from utils import config
from database import db, seed
from services import mailbox
import demo
from services import gemini_service, hunter_service, calendar_service
from agents import discovery_agent, research_agent, qualification_agent as qa, contact_agent, outreach_agent, reply_agent, scheduling_agent as sched, learning_agent, feedback_agent, reply_graph

st.set_page_config(page_title="Sprinto Growth Agent", page_icon="📈", layout="wide")
db.init_db()
st.markdown("""<style>
.block-container{padding-top:2rem;max-width:1200px}
.stDeployButton,footer{display:none!important}
.pill{display:inline-block;padding:2px 10px;border-radius:999px;font-size:.78rem;font-weight:600;white-space:nowrap}
.pill.fit{background:rgba(34,176,92,.18);color:#22b05c}.pill.review{background:rgba(245,166,35,.2);color:#f5a623}
.pill.nofit{background:rgba(160,160,160,.22);color:#9aa0a6}.pill.none{background:rgba(91,91,214,.18);color:#8b8bf0}
.dots{letter-spacing:3px;color:#5B5BD6;font-size:1.05rem}.dots .off{color:rgba(128,128,128,.45)}
.brand{font-size:1.25rem;font-weight:700;letter-spacing:.2px}.brand span{color:#5B5BD6}
.hero{font-size:1.05rem;opacity:.85;margin-bottom:.4rem}
</style>""", unsafe_allow_html=True)
if st.session_state.get("flash"): st.toast(st.session_state.pop("flash"), icon="✅")


def flash(msg): st.session_state["flash"] = msg


def badge(status):
    cls = {"ICP FIT": "fit", "REVIEW REQUIRED": "review", "NOT A FIT": "nofit"}.get(status, "none")
    return f"<span class='pill {cls}'>{status if status != 'NOT_QUALIFIED' else 'NOT QUALIFIED'}</span>"

PAGES = ["Live demo", "Start here", "Company Intelligence", "Contact Discovery", "Outreach Studio", "Reply Management", "Meeting Management", "Learning Memory", "Executive Dashboard"]
LABELS = {"Live demo": "★ Live demo", "Start here": "▶ Start here", "Company Intelligence": "1 · Review companies", "Contact Discovery": "2 · Contacts", "Outreach Studio": "3 · Review & approve emails",
          "Reply Management": "4 · Replies", "Meeting Management": "5 · Meetings", "Learning Memory": "Learning memory", "Executive Dashboard": "Dashboard (overview)"}
GUIDE = {  # what to do on each page, and where "Next" goes
    "Company Intelligence": ("Check why each company was judged FIT / REVIEW / NOT A FIT. Open the evidence to confirm the sources are real.", "Contact Discovery"),
    "Contact Discovery": ("Check the decision-maker found for each qualified company. Anything marked 'review' or SIMULATED is not a verified email.", "Outreach Studio"),
    "Outreach Studio": ("Read the draft, edit it if needed, then Approve. Nothing goes out until you approve; all email is routed to the judging inbox.", "Reply Management"),
    "Reply Management": ("When a prospect replies, paste it here. The app classifies it and tells you what to do next.", "Meeting Management"),
    "Meeting Management": ("For interested prospects, pick a valid slot (weekday, 10:00-18:00 IST, 30 min, no back-to-back) and confirm.", "Executive Dashboard"),
}
if "nav" not in st.session_state: st.session_state["nav"] = "Live demo"


@st.cache_resource
def _boot():       # once per server: load the shortlist and start answering replies
    seed.load_if_empty()
    return mailbox.start_poller() if mailbox.configured() else None


_boot()


def go(p): st.session_state["nav"] = p


st.sidebar.markdown("<div class='brand'>Sprinto <span>Growth Agent</span></div>", unsafe_allow_html=True)
page = st.sidebar.radio("Navigate", PAGES, key="nav", format_func=LABELS.get, label_visibility="collapsed")
demo_mode = st.sidebar.toggle("Demo mode (simulated contact fallback)", value=True,
                              help="When no real contact is found, create a clearly labelled SIMULATED contact so the workflow can be demoed.")
st.sidebar.divider()
st.sidebar.markdown("**System status**")
hs = st.session_state.get("health")
row = lambda ok, name, detail: st.sidebar.markdown(f"{'🟢' if ok else '🔴'} **{name}** <small>{detail}</small>", unsafe_allow_html=True)
if hs:
    row(hs["gemini"]["ok"], "Gemini", hs["gemini"]["detail"]); row(hs["hunter"]["ok"], "Hunter.io", hs["hunter"]["detail"])
else:
    st.sidebar.markdown(f"{'🟡' if gemini_service.available() else '⚪'} **Gemini** <small>{'key set, not tested' if gemini_service.available() else 'off (templates)'}</small>  \n"
                        f"{'🟡' if hunter_service.available() else '⚪'} **Hunter.io** <small>{'key set, not tested' if hunter_service.available() else 'off'}</small>", unsafe_allow_html=True)
st.sidebar.markdown(f"{'🟢' if config.gcal_enabled() else '🟠'} **Calendar** <small>{'Google' if config.gcal_enabled() else 'simulated'}</small>  \n{'🟢' if mailbox.configured() else '⚪'} **Email sending** <small>{'Gmail → judging inbox only' if mailbox.configured() else 'not connected'}</small>", unsafe_allow_html=True)
if st.sidebar.button("Check connections", width="stretch"):
    with st.spinner("Testing Gemini and Hunter…"):
        h = {"gemini": {"ok": False, "detail": "no key"}, "hunter": {"ok": False, "detail": "no key"}}
        if gemini_service.available():
            t0 = time.time(); out = gemini_service.generate("Reply with the single word: ok")
            h["gemini"] = {"ok": out is not None, "detail": f"{config.GEMINI_MODEL} · {time.time()-t0:.1f}s" if out else (gemini_service.last_error or "failed")}
        if hunter_service.available():
            acc = hunter_service.account()
            h["hunter"] = {"ok": acc["ok"], "detail": f"{acc['available']-acc['used']} of {acc['available']} searches left" if acc["ok"] else acc["error"]}
        st.session_state["health"] = h
    st.rerun()
_n = lambda q: db.query(q)[0]["n"]
st.sidebar.caption(f"{_n('select count(*) n from companies')} companies · {_n(chr(39).join(['select count(*) n from emails where approval_status=', 'PENDING', '']))} drafts awaiting approval")


def df(rows, cols=None):
    d = pd.DataFrame(rows)
    return d[[c for c in cols if c in d.columns]] if cols and not d.empty else d


def company_picker(label="Company", where="", key=None):
    rows = db.query(f"SELECT company_id, name, website, qualification_status FROM companies {where} ORDER BY company_id DESC")
    if not rows:
        st.info("No companies yet. Add URLs on the Company Intelligence page.")
        return None
    opts = {r["company_id"]: f"{r['name']} ({r['website']}) · {r['qualification_status']}" for r in rows}
    return st.selectbox(label, list(opts), format_func=opts.get, key=key)


def fmt_dt(iso): return datetime.fromisoformat(iso).strftime("%a %d %b %Y, %H:%M IST") if iso else ""



STEPS = ["Research", "Qualify", "Contact", "Draft email", "Your approval", "Reply", "Meeting"]


def journey(co):
    """Where is this company in the journey? -> (step 1-7, what happens next, page to open, needs_you)"""
    cid = co["company_id"]
    if co["research_status"] in ("PENDING", None): return 1, "Research not run yet", "Start here", False
    if co["research_status"] == "FAILED": return 1, "Site could not be read: check manually or retry", "Company Intelligence", True
    if co["qualification_status"] == "NOT A FIT": return 2, "Not a fit: nothing more to do", "Company Intelligence", False
    if co["prospect_status"] == "MEETING_BOOKED": return 7, "Meeting booked", "Meeting Management", False
    if co["prospect_status"] == "CLOSED_NOT_INTERESTED": return 6, "Declined: do not follow up", "Reply Management", False
    if not db.list_where("contacts", company_id=cid):
        if co.get("prospect_status") == "CONTACT_TRIAGE": return 3, "Nobody on the ladder found: find a contact manually (human triage)", "Contact Discovery", True
        return 3, "Find the decision-maker", "Contact Discovery", True
    emails = db.list_where("emails", company_id=cid)
    if not emails: return 4, "Generate the first email", "Outreach Studio", True
    last = emails[-1]
    replies = db.list_where("replies", company_id=cid)
    if replies:
        cat = replies[-1]["reply_category"]
        if cat == "INTERESTED": return 7, "Interested! Book a meeting", "Meeting Management", True
        return 6, f"Reply received ({cat.title()}): see recommended action", "Reply Management", bool(replies[-1]["requires_human"])
    if last["approval_status"] == "PENDING": return 5, "Review, edit and approve the email draft", "Outreach Studio", True
    if last["approval_status"] == "REJECTED": return 5, "Draft rejected: regenerate or edit", "Outreach Studio", True
    if last["sent_status"] == "NOT_SENT": return 5, "Approved: send it yourself, then click 'I sent this myself'", "Outreach Studio", True
    return 6, "Waiting for a reply: paste it when it arrives", "Reply Management", False


def banner(p):
    text, nxt = GUIDE[p]
    st.caption(f"💡 {text}")
    return nxt


def next_button(p):
    nxt = GUIDE[p][1]
    st.button(f"Next: {LABELS[nxt]} →", on_click=go, args=(nxt,), key=f"next_{p}")


def dots(step):
    return "<span class='dots'>" + "".join("●" if i <= step else "<span class='off'>●</span>" for i in range(1, 8)) + "</span>"


def run_pipeline(url, box):
    """Research -> qualify -> contact -> draft with live step-by-step feedback in `box` (an st.status)."""
    t0 = time.time()
    box.write("🔎 **Reading public pages** (polite delays, respects robots.txt)")
    live, seen = box.empty(), []

    def on_page(pt, ok, err):
        seen.append(f"{'✓' if ok else '✗'} {pt}" + ("" if ok else f" ({err})")); live.caption("  ·  ".join(seen))
    r = research_agent.research_company(url, on_page=on_page)
    if r.get("status") == "INVALID_URL":
        box.update(label=f"❌ {url}: not a valid URL", state="error", expanded=False)
        return {"company": url, "result": "Invalid URL", "state": "error"}
    name = r.get("name") or url
    box.write(f"✓ Read {sum(p['ok'] for p in r['pages'])}/{len(r['pages'])} pages · {len(r['evidence'])} evidence items" + (f" · {len(r['failures'])} pages unavailable" if r["failures"] else ""))
    box.write("🧮 **Qualifying** against the ICP rubric")
    q = qa.qualify_company(r["company_id"])
    box.write(f"✓ **{q['decision']}** · score {q['score']:.0f}/100 · {q['explanation'].split(': ', 1)[-1][:140]}")
    if q["decision"] == qa.NOT_FIT or not r["ok"]:
        box.update(label=f"{'⚠️' if not r['ok'] else '⛔'} {name} · {q['decision']} · stopped ({time.time()-t0:.0f}s)", state="error" if not r["ok"] else "complete", expanded=False)
        return {"company": name, "result": f"{q['decision']}: stopped", "state": "stop"}
    box.write("👤 **Finding the decision-maker** (company site + Hunter.io)")
    c = contact_agent.find_contacts(r["company_id"], demo_mode=demo_mode)
    if c.get("hunter_error"): box.warning(f"Hunter: {c['hunter_error']}")
    if c["status"] != "FOUND":
        box.write(f"✗ {c['status']}: turn on Demo mode or check Hunter")
        box.update(label=f"🟡 {name} · {q['decision']} · no contact found ({time.time()-t0:.0f}s)", state="complete", expanded=True)
        return {"company": name, "result": f"{q['decision']}: no contact", "state": "warn"}
    b = c["best"]
    box.write(f"✓ {b['name']} · {b['designation']} · {mailbox.RECIPIENT}" + (" · ⚠ SIMULATED" if b["is_simulated"] else ""))
    box.write("✍️ **Writing the email draft**")
    e = outreach_agent.generate_email(r["company_id"], b["contact_id"])
    box.write(f"✓ Draft written by {e['generated_by'].title()} · waiting for your approval (nothing is sent)")
    box.update(label=f"✅ {name} · {q['decision']} · draft ready ({time.time()-t0:.0f}s)", state="complete", expanded=False)
    return {"company": name, "result": f"{q['decision']}: draft ready", "state": "ok"}


# ───────────────────────── Start here
if page == "Live demo":
    demo.render()

elif page == "Start here":
    st.title("Sprinto Growth Agent")
    st.markdown("<div class='hero'>Paste company websites. The agent researches them, decides who fits, finds the right person and <b>drafts the email</b>. "
                "You review and approve. <b>Nothing is sent until you approve it.</b></div>", unsafe_allow_html=True)
    st.markdown("  →  ".join(f"**{i}** {lab}" + (" *(you)*" if i == 5 else "") for i, lab in enumerate(STEPS, 1)))

    def run_batch(lines):
        done = []
        head = st.empty()
        for i, u in enumerate(lines):
            head.markdown(f"**Processing {i + 1} of {len(lines)}…**")
            with st.status(f"⏳ {u}", expanded=True) as box:
                done.append(run_pipeline(u, box))
        head.empty()
        ok = sum(d["state"] == "ok" for d in done)
        (st.success if ok else st.warning)(f"Finished {len(done)} companies · {ok} draft(s) ready for your approval · scroll down to “Needs you”.")
        st.toast(f"Done: {ok} draft(s) ready for approval", icon="✅")

    def pick_and_run(rows, key):
        d = pd.DataFrame(rows); d.insert(0, "Run", (d["status"] == "NEW") & (d["website"] != ""))
        show = [c for c in d.columns if c not in ("news_link",)]
        edited = st.data_editor(d[show], hide_index=True, width="stretch", key=f"ed_{key}", disabled=[c for c in show if c not in ("Run", "website")],
                                column_config={"Run": st.column_config.CheckboxColumn("Run"), "website": st.column_config.TextColumn("website (editable)")})
        chosen = [w for w in edited[edited["Run"]]["website"].tolist() if str(w).strip()]
        st.caption(f"{len(chosen)} selected · each uses 1 Hunter search · companies already in the app are unticked.")
        if st.button(f"Run {len(chosen)} selected", type="primary", key=f"run_{key}", disabled=not chosen): run_batch(chosen)

    t1, t2, t3 = st.tabs(["Paste URLs", "Upload CSV / list", "Find companies"])
    with t1:
        with st.form("start"):
            urls = st.text_area("Company website URLs, one per line", placeholder="https://example.com\nanother-company.io", height=110)
            go_btn = st.form_submit_button("Run the agent", type="primary")
        if go_btn:
            lines = [u for u in urls.splitlines() if u.strip()]
            if not lines: st.warning("Paste at least one URL first.")
            else: run_batch(lines)
    with t2:
        st.caption("CSV with a column named website, url or domain (optional: company/name), or a .txt with one URL per line.")
        up = st.file_uploader("Upload file", type=["csv", "txt"])
        if up:
            res = discovery_agent.parse_company_list(up.getvalue())
            if res.get("error"): st.error(res["error"])
            else:
                if res["invalid"]: st.warning(f"Skipped {len(res['invalid'])} invalid entries: " + ", ".join(res["invalid"][:5]))
                if res["rows"]: pick_and_run(res["rows"], "csv")
    with t3:
        src = st.radio("Source", ["Recent funding news (live, recommended)", "Ask AI (from model memory)"], horizontal=True, label_visibility="collapsed")
        if src.startswith("Recent"):
            st.caption("Finds companies that announced a Series A, B or C in the last 18 months (public news), the shortlist rule from Session 2.")
            kw = st.text_input("Optional keywords", placeholder="security, fintech, healthcare, india…", key="news_kw")
            n = st.slider("How many", 5, 25, 12, key="news_n")
            if st.button("Find companies from funding news", type="primary"):
                with st.spinner("Reading funding news, then checking each company's website (about 20-40s)…"):
                    st.session_state["suggest"] = discovery_agent.discover_from_news(kw, n=n)
        else:
            crit = st.text_input("Describe the companies you want", placeholder="B2B SaaS startups selling to banks or healthcare")
            n = st.slider("How many suggestions", 3, 15, 8)
            if st.button("Ask AI") and crit.strip():
                with st.spinner("Asking Gemini…"): st.session_state["suggest"] = discovery_agent.suggest_companies(crit, n)
        sg = st.session_state.get("suggest")
        if sg:
            (st.info if sg["mode"] in ("web_search", "funding_news") else st.warning)(sg["note"])
            if sg["suggestions"]: pick_and_run(sg["suggestions"], "ai")
            elif sg["mode"] == "funding_news": st.warning("No Series A-C announcements matched. Try different keywords.")

    st.subheader("Your pipeline")
    cos = db.query("SELECT * FROM companies ORDER BY company_id DESC")
    if not cos:
        st.info("No companies yet. Paste a few websites above and click **Run the agent**.")
    todo = [(co,) + journey(co) for co in cos]
    mine = [t for t in todo if t[4]]
    if mine:
        st.markdown(f"##### 🔔 Needs you · {len(mine)}")
        for co, step, nxt, target, _ in mine:
            with st.container(border=True):
                a, b, c = st.columns([3, 5, 1.6], vertical_alignment="center")
                a.markdown(f"**{co['name']}**<br>{badge(co['qualification_status'])}", unsafe_allow_html=True)
                b.markdown(f"{dots(step)} <small>step {step}/7</small><br>{nxt}", unsafe_allow_html=True)
                c.button("Open →", key=f"todo{co['company_id']}", on_click=go, args=(target,), type="primary", width="stretch")
    rest = [t for t in todo if not t[4]]
    if rest:
        st.markdown("##### Nothing to do right now")
        for co, step, nxt, target, _ in rest:
            with st.container(border=True):
                a, b = st.columns([3, 6], vertical_alignment="center")
                a.markdown(f"**{co['name']}**<br>{badge(co['qualification_status'])}", unsafe_allow_html=True)
                b.markdown(f"{dots(step)} <small>step {step}/7</small><br><small>{nxt}</small>", unsafe_allow_html=True)


# ───────────────────────── Executive Dashboard
elif page == "Executive Dashboard":
    st.title("Executive Dashboard")
    n = lambda sql: db.query(sql)[0]["n"]
    m = [("Companies researched", n("SELECT COUNT(*) n FROM companies WHERE research_status IN ('OK','PARTIAL')")),
         ("ICP FIT", n("SELECT COUNT(*) n FROM companies WHERE qualification_status='ICP FIT'")),
         ("Review required", n("SELECT COUNT(*) n FROM companies WHERE qualification_status='REVIEW REQUIRED'")),
         ("Contacts discovered", n("SELECT COUNT(*) n FROM contacts WHERE is_simulated=0")),
         ("Emails awaiting approval", n("SELECT COUNT(*) n FROM emails WHERE approval_status='PENDING'")),
         ("Emails sent (human-confirmed)", n("SELECT COUNT(*) n FROM emails WHERE sent_status LIKE 'SENT%'")),
         ("Interested replies", n("SELECT COUNT(*) n FROM replies WHERE reply_category='INTERESTED'")),
         ("Meetings booked", n("SELECT COUNT(*) n FROM meetings WHERE meeting_status='CONFIRMED'"))]
    for row in (m[:4], m[4:]):
        for col, (label, val) in zip(st.columns(4), row):
            col.metric(label, val)
    sim = n("SELECT COUNT(*) n FROM contacts WHERE is_simulated=1")
    if sim: st.caption(f"{sim} SIMULATED demo contact(s) are not counted in 'Contacts discovered'. Replies are pasted/simulated; calendar is {calendar_service.mode()}.")
    c1, c2 = st.columns(2)
    with c1:
        st.subheader("Qualification distribution")
        d = db.query("SELECT qualification_status s, COUNT(*) n FROM companies GROUP BY qualification_status")
        if d: st.bar_chart(pd.DataFrame(d).set_index("s"))
        else: st.write("No data yet.")
    with c2:
        st.subheader("Prospect status")
        d = db.query("SELECT prospect_status s, COUNT(*) n FROM companies GROUP BY prospect_status")
        if d: st.bar_chart(pd.DataFrame(d).set_index("s"))
    st.subheader("Pipeline")
    rows = db.query("SELECT name, website, qualification_status, ROUND(qualification_score) score, prospect_status, research_status FROM companies ORDER BY qualification_score DESC")
    st.dataframe(df(rows), width="stretch", hide_index=True)

# ───────────────────────── Company Intelligence
elif page == "Company Intelligence":
    st.title("Company Intelligence")
    banner(page)
    st.caption("To add more companies, use Start here.")
    cid = company_picker()
    if cid:
        co = db.get("companies", cid)
        a, b, c = st.columns(3)
        a.metric("Decision", co["qualification_status"]); b.metric("Score /100 (70+ fit · 40–69 review · <40 drop)", co["qualification_score"] if co["qualification_score"] is not None else "–")
        c.metric("Research", co["research_status"])
        st.markdown(f"**{co['name']}** · {co['website']}  \n{co['description'] or '_No description extracted._'}  \nFunding stage: **{co['funding_stage'] or 'unknown (not inferred)'}**")
        if co["research_status"] in ("FAILED", "PARTIAL"):
            st.warning(f"Scraping warnings: {co['research_notes']}. Failed pages are not evidence; review manually.")
        if st.button("Re-run research + qualification", key="rerun"):
            research_agent.research_company(co["website"], force=True); qa.qualify_company(cid); st.rerun()
        if co.get("research_trace"):
            with st.expander(f"How the research loop worked ({co['researched_at'] or ''})", expanded=False):
                for t in json.loads(co["research_trace"]): st.markdown(f"- {t}")
                st.caption("Fetches the homepage, then only the page that answers a missing fact. Max 4 extra fetches to qualify. Re-researching within 7 days is free (cached).")
        st.subheader("Qualification rationale")
        st.write(co["qualification_reason"] or "Not qualified yet.")
        if co["qualification_detail"]:
            det = json.loads(co["qualification_detail"])
            st.dataframe(df(det["dimensions"], ["stage", "dimension", "status", "points", "max", "evidence", "source_url", "confidence", "missing", "criteria"]),
                         width="stretch", hide_index=True, column_config={"source_url": st.column_config.LinkColumn("source_url")})
        st.subheader("Evidence map")
        em = research_agent.get_evidence_map(cid)
        if em: st.dataframe(df(em, ["parameter", "claim", "source_url", "page_type", "confidence", "status"]), width="stretch", hide_index=True,
                            column_config={"source_url": st.column_config.LinkColumn("source_url")})
        else: st.info("No evidence stored.")
    with st.expander("ICP rubric: 3 gates (any short-circuit stops) + 6 scored signals = 100"):
        st.dataframe(pd.DataFrame([{"dimension": k, "stage": v[0], "criteria": v[1], "max points": str(qa.MAX_POINTS.get(k, "gate"))} for k, v in qa.CRITERIA.items()]), hide_index=True, width="stretch")

    st.divider(); next_button("Company Intelligence")

# ───────────────────────── Contact Discovery
elif page == "Contact Discovery":
    st.title("Contact Discovery")
    banner(page)
    st.caption("Ladder: 1 Head of Security / CISO / Head of Compliance → 2 Head of IT / Dir. Infrastructure → 3 CTO / VP Engineering → 4 Founder / CEO. Under ~50 people: CTO or Founder first. Nobody on the ladder = human triage, never a junior role. Never invents names or emails.")
    cid = company_picker("Qualified company", "WHERE qualification_status IN ('ICP FIT','REVIEW REQUIRED')")
    if cid and st.button("Find decision-maker", type="primary"):
        r = contact_agent.find_contacts(cid, demo_mode=demo_mode)
        if r["status"] == "FOUND":
            b = r["best"]; (st.warning if b["is_simulated"] else st.success)(f"Best: {b['name']} · {b['designation']} · {mailbox.RECIPIENT} ({b['discovery_source']})")
            if r.get("early_stage_rule"): st.info(f"Early-stage rule applied: about {r['headcount']} people, so the CTO / Founder is ranked first.")
        else: st.warning(f"{r['status']}: {r.get('reason', '')}")
    rows = db.query(f"""SELECT c.contact_id, co.name company, c.name, c.designation, c.role_rank, '{mailbox.RECIPIENT}' AS sends_to,
                       c.discovery_source, CASE WHEN c.is_simulated=1 THEN '⚠ SIMULATED' ELSE 'real source' END label,
                       CASE WHEN c.needs_review=1 THEN 'review' ELSE '' END review FROM contacts c JOIN companies co USING(company_id) ORDER BY co.name, c.role_rank""")
    st.dataframe(df(rows), width="stretch", hide_index=True)

    st.divider(); next_button("Contact Discovery")

# ───────────────────────── Outreach Studio
elif page == "Outreach Studio":
    st.title("Outreach Studio")
    banner(page)
    cid = company_picker(where="WHERE qualification_status != 'NOT A FIT' AND company_id IN (SELECT company_id FROM contacts)")
    if cid:
        contacts = db.list_where("contacts", company_id=cid, order_by="role_rank")
        copts = {c["contact_id"]: f"{c['name']} · {c['designation']}{' [SIMULATED]' if c['is_simulated'] else ''}" for c in contacts}
        ct = st.selectbox("Recipient", list(copts), format_func=copts.get)
        active = learning_agent.active_preferences()
        if active: st.caption("Learned preferences that will be applied: " + "; ".join(p["learning_rule"] for p in active))
        if st.button("Generate email", type="primary"):
            try: e = outreach_agent.generate_email(cid, ct); st.session_state["email_sel"] = e["email_id"]; st.rerun()
            except outreach_agent.RuleViolation as ex: st.error(f"Blocked by a fixed rule: {ex}")
    emails = db.query("SELECT e.email_id, co.name, e.subject, e.approval_status, e.sent_status, e.generated_by FROM emails e JOIN companies co USING(company_id) ORDER BY e.email_id DESC")
    if emails:
        eo = {e["email_id"]: f"#{e['email_id']} {e['name']} · {e['approval_status']}" for e in emails}
        sel = st.selectbox("Open email", list(eo), format_func=eo.get, index=list(eo).index(st.session_state["email_sel"]) if st.session_state.get("email_sel") in eo else 0)
        em = db.get("emails", sel)
        l, r = st.columns([3, 2])
        with l:
            st.markdown(f"**To:** `{mailbox.RECIPIENT}`")
            subj = st.text_input("Subject", em["subject"], key=f"s{sel}_{em['subject']}")
            body = st.text_area("Body", em["body"], height=300, key=f"b{sel}_{len(em['body'])}")
            why = st.text_input("Why did you change it? (optional, but it is what makes the system learn the right lesson)", key=f"why{sel}", placeholder="e.g. too generic; this segment cares about audit timelines")
            b1, b2, b3, b4 = st.columns(4)
            if b1.button("Save edit"):
                out = outreach_agent.save_email_edit(sel, subj, body, why)
                st.success("Saved. Learned: " + (", ".join(out["learned"]) or "no recurring pattern detected") + ". Re-approval required.")
            if b2.button("Approve", type="primary"):
                try:
                    if (subj, body) != (em["subject"], em["body"]): outreach_agent.save_email_edit(sel, subj, body, why)
                    outreach_agent.approve_email(sel); flash("Approved and stored as feedback. Send it yourself (or to the test inbox), then click “I sent this myself”."); st.rerun()
                except outreach_agent.RuleViolation as ex: st.error(f"Blocked by a fixed rule: {ex}")
            if b3.button("Reject"): outreach_agent.reject_email(sel, why); flash("Draft rejected and stored as feedback."); st.rerun()
            if em["approval_status"] == "APPROVED" and em["sent_status"] == "NOT_SENT":
                if mailbox.configured() and st.button(f"Send now (to {mailbox.RECIPIENT})"):
                    ok, msg = mailbox.send_outreach(sel); flash(msg); st.rerun()
                elif not mailbox.configured(): st.caption("Gmail is not connected. Copy the email and send it yourself.")
                if b4.button("I sent this myself ✔"): outreach_agent.mark_sent(sel); flash("Recorded as sent. Company status: contacted."); st.rerun()
        with r:
            st.metric("Approval", em["approval_status"]); st.metric("Sent", "NOT SENT" if em["sent_status"] == "NOT_SENT" else ("Sent" if em["sent_status"] == "SENT_TEST_INBOX" else "Human-confirmed"))
            st.markdown(f"**Generated by:** {em['generated_by']}")
            st.markdown("**Personalization evidence**"); st.code(em["personalization_evidence"] or "–", language=None)
            st.markdown(f"**Angle reason:** {em['angle_reason']}")
            st.markdown(f"**Learned preferences applied:** {', '.join(json.loads(em['applied_preferences'] or '[]')) or 'none'}")
            rc = json.loads(em.get("retrieved_corrections") or "[]")
            st.markdown("**Past corrections retrieved for this draft** (top 5 above the score floor)")
            if rc: st.dataframe(pd.DataFrame(rc)[["score", "decision", "situation"]], hide_index=True, width="stretch"); st.caption("Passed to the drafter as evidence, not rules." if em["generated_by"] == "gemini" else "Template draft: examples were retrieved but only Gemini drafts use them.")
            else: st.caption("None passed: no past correction was similar enough, so nothing was injected.")
        with st.expander("Original generated version / edit history"):
            st.text(f"{em['original_subject']}\n\n{em['original_body']}")
            st.dataframe(df(db.list_where("edit_log", email_id=sel), ["created_at", "detected_types"]), hide_index=True)
        st.dataframe(df(emails), width="stretch", hide_index=True)

    st.divider(); next_button("Outreach Studio")

# ───────────────────────── Reply Management
elif page == "Reply Management":
    st.title("Reply Management")
    banner(page)
    st.caption("Replies are pasted by you (simulated). Suggested responses are drafts and are never sent.")
    cid = company_picker(where="WHERE company_id IN (SELECT company_id FROM emails)")
    if cid:
        emails = db.list_where("emails", company_id=cid)
        reply = st.text_area("Paste the incoming reply", height=120)
        ra, rb = st.columns([1, 1])
        if ra.button("Run reply agent", type="primary") and reply.strip():
            out = reply_graph.run_reply_agent(cid, reply); st.session_state["agent_run"] = out["run_id"]; flash(out["outcome"][:90]); st.rerun()
        if rb.button("Only classify") and reply.strip():
            rid, r = reply_agent.add_reply(cid, reply, emails[-1]["email_id"] if emails else None); st.session_state["reply_sel"] = rid; flash(f"Reply classified: {r['category'].title()}"); st.rerun()
    run_id = st.session_state.get("agent_run") or (db.query("select max(run_id) m from agent_runs")[0]["m"])
    if run_id:
        run = db.get("agent_runs", run_id); stt = json.loads(run["state"]); co_n = db.get("companies", run["company_id"])["name"]
        st.subheader(f"Reply agent · {co_n}"); (st.success if run["outcome"].startswith("DONE") else st.warning if run["outcome"].startswith("WAITING") else st.error)(run["outcome"])
        c1, c2, c3 = st.columns(3)
        c1.metric("reply_status", stt["reply_status"]); c2.metric("meeting_status", stt["meeting_status"]); c3.metric("reply_round", f"{stt['reply_round']} / {reply_graph.MAX_ROUNDS}")
        c4, c5, c6 = st.columns(3)
        c4.metric("calendar_checked", str(stt["calendar_checked"])); c5.metric("crm_logged", str(stt["crm_logged"])); c6.metric("times_proposed", len(stt["times_proposed"]))
        for d in stt.get("outbox", []): st.text_area(f"Draft #{d['draft_id']}: {d['status']}", d["subject"] + "\n\n" + d["body"], height=130, key=f"ob{run_id}_{d['draft_id']}")
        with st.expander("Trace: every tool call, retry and decision"): st.dataframe(pd.DataFrame(json.loads(run["trace"])).astype(str), hide_index=True, width="stretch")
        with st.expander("Tools (4-part descriptions), edges and the retry table"):
            st.dataframe(pd.DataFrame([{"tool": k, **v} for k, v in reply_graph.TOOL_SPECS.items()]), hide_index=True, width="stretch")
            st.dataframe(pd.DataFrame(reply_graph.EDGES, columns=["from", "to", "when"]), hide_index=True, width="stretch")
            st.markdown("| | No downstream demand | Human can supply | No substitute |\n|---|---|---|---|\n| **Transient** | retry then skip | retry then escalate | retry to cap then abort |\n| **Permanent** | skip | escalate now | abort now |")
    rows = db.query("""SELECT r.reply_id, co.name company, r.reply_category, r.requires_human, r.follow_up_date, co.prospect_status, r.reply_text
                       FROM replies r JOIN companies co USING(company_id) ORDER BY r.reply_id DESC""")
    if rows:
        st.dataframe(df(rows), width="stretch", hide_index=True)
        ro = {r["reply_id"]: f"#{r['reply_id']} {r['company']} · {r['reply_category']}" for r in rows}
        rid = st.selectbox("Inspect reply", list(ro), format_func=ro.get)
        a, full = reply_agent.recommend_next_action(rid), db.get("replies", rid)
        st.markdown(f"**Category:** {a['category']}  ·  **Human review required:** {'YES' if a['requires_human'] else 'no'}")
        st.write(full["explanation"]); st.info(f"**Recommended next action:** {a['action']}")
        if a["suggested_response"]: st.text_area("Suggested response (draft, not sent)", a["suggested_response"], height=100, key=f"sr{rid}")
        if a["follow_up_date"]: st.write(f"Follow-up date: **{a['follow_up_date']}**")
        if a["category"] == "INTERESTED": st.success("Go to Meeting Management to propose slots.")

    st.divider(); next_button("Reply Management")

# ───────────────────────── Meeting Management
elif page == "Meeting Management":
    st.title("Meeting Management")
    banner(page)
    mode = calendar_service.mode()
    (st.success if mode == "GOOGLE_CALENDAR" else st.warning)(f"Calendar: {'Google Calendar (events only; attendee invites not emailed)' if mode == 'GOOGLE_CALENDAR' else 'SIMULATED: no real calendar events or invitations are created'}")
    st.caption(f"{config.MEETING_MINUTES}-minute calls · weekdays · {config.DAY_START_HOUR}:00-{config.DAY_END_HOUR}:00 {config.MEETING_TZ} · {config.MIN_GAP_MINUTES}-minute gap (no back-to-back)")
    cid = company_picker()
    if cid:
        contacts = db.list_where("contacts", company_id=cid, order_by="role_rank")
        ct = contacts[0]["contact_id"] if contacts else None
        replies = db.list_where("replies", company_id=cid)
        if replies:
            last = replies[-1]["reply_text"]
            st.write(f"Meeting intent in latest reply: **{'yes' if sched.detect_meeting_intent(last) else 'no'}**")
            times, flags = sched.parse_proposed_times(last)
            for f in flags: st.warning(f)
            if times: st.write("Times proposed in reply: " + ", ".join(fmt_dt(t.isoformat()) for t in times))
        d = st.date_input("Day", value=datetime.now(sched.IST).date() + timedelta(days=1))
        slots = sched.get_available_slots(d)
        st.write("**Available slots:** " + (", ".join(s.strftime("%H:%M") for s in slots) if slots else "none (weekend, past or fully booked)"))
        c1, c2 = st.columns(2)
        t = c1.time_input("Proposed start (IST)", value=dtime(11, 0), step=300)
        start = datetime.combine(d, t, sched.IST)
        v = sched.validate_meeting_slot(start)
        (c2.success if v["valid"] else c2.error)("Valid slot" if v["valid"] else " · ".join(v["reasons"]))
        b1, b2 = st.columns(2)
        if b1.button("Save as proposed") and v["valid"]: sched.propose_slot(cid, ct, start); st.rerun()
        if b2.button("Confirm meeting", type="primary"):
            r = sched.respond_to_proposal(cid, ct, start)
            if r["ok"]: flash("Meeting confirmed. " + r["note"]); st.rerun()
            else: st.error("Rejected: " + " · ".join(r["reasons"])); st.info("Alternatives: " + ", ".join(fmt_dt(a.isoformat()) for a in r["alternatives"]))
    rows = db.query("SELECT m.meeting_id, co.name company, m.start_time, m.end_time, m.meeting_status, m.calendar_source, m.invite_sent calendar_event_created FROM meetings m JOIN companies co USING(company_id) ORDER BY m.start_time")
    st.dataframe(df(rows), width="stretch", hide_index=True)

    st.divider(); next_button("Meeting Management")

# ───────────────────────── Learning Memory
elif page == "Learning Memory":
    st.title("Learning Memory")
    st.caption(f"A pattern becomes an active preference only after it recurs {config.LEARNING_MIN_RECURRENCE}× (one edit is not a universal rule). Active rules are injected into future drafts.")
    rows = db.list_where("learning_memory", order_by="recurrence DESC")
    if not rows: st.info("No edits recorded yet. Edit an email in Outreach Studio.")
    for r in rows:
        r["status"] = "ACTIVE" if r["recurrence"] >= config.LEARNING_MIN_RECURRENCE else f"candidate ({r['recurrence']}/{config.LEARNING_MIN_RECURRENCE})"
    st.dataframe(df(rows, ["correction_type", "learning_rule", "recurrence", "confidence", "status", "updated_at"]), width="stretch", hide_index=True)
    for r in rows:
        with st.expander(f"Example: {r['correction_type']}"):
            st.markdown("**Before**"); st.text(r["example_before"]); st.markdown("**After (Growth Lead edit)**"); st.text(r["example_after"])
    st.subheader("Disagreement score: how often humans overrule the draft")
    rep_ = feedback_agent.disagreement_report(); o = rep_["overall"]
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Outputs reviewed", o["n"]); m2.metric("Edit frequency", f"{o['edit_frequency']}%"); m3.metric("Avg change when edited", f"{o['avg_change_pct_of_edited']}%")
    m4.metric("Disagreement (0 = always approved, 100 = always rejected)", o["score"] if o["score"] is not None else f"needs {rep_['min_n']}+")
    st.caption(f"Approved untouched = 0 · edited = share of text changed · rejected = 100. Shown per segment per week only after {rep_['min_n']} outputs; flagged above {rep_['flag_at']}: keep a human in the loop there.")
    if rep_["table"]: st.dataframe(pd.DataFrame(rep_["table"]), hide_index=True, width="stretch")
    cr = db.list_where("corrections", order_by="correction_id DESC")
    if cr:
        with st.expander(f"Stored corrections ({len(cr)}): system draft vs what the human sent, with the situation"):
            st.dataframe(df(cr, ["correction_id", "decision", "change_pct", "segment", "stage", "trigger_signal", "contact_role", "why", "created_at"]), hide_index=True, width="stretch")
    st.subheader("Fixed rules (code, not learned)")
    st.caption("A lesson says 'usually'; a rule says 'always'. Never email an existing customer: add their domain here.")
    d1, d2 = st.columns([3, 1]); dom = d1.text_input("Do-not-contact domain", placeholder="customer.com", label_visibility="collapsed")
    if d2.button("Add") and dom.strip(): outreach_agent.add_do_not_contact(dom.strip()); st.rerun()
    if db.list_where("do_not_contact"): st.dataframe(df(db.list_where("do_not_contact"), ["domain", "reason"]), hide_index=True, width="stretch")
    st.subheader("Edit log"); st.dataframe(df(db.list_where("edit_log", order_by="edit_id DESC"), ["edit_id", "email_id", "detected_types", "created_at"]), hide_index=True, width="stretch")
