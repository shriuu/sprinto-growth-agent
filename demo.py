"""The judging screen: shortlist -> draft -> human approves & sends -> the agent answers replies by itself."""
import json
import streamlit as st
from database import db
from services import mailbox
from agents import outreach_agent, research_agent, contact_agent, qualification_agent as qa


def _points(co):
    det = json.loads(co["qualification_detail"] or "{}")
    return [d for d in det.get("dimensions", []) if d.get("points")]


@st.fragment(run_every=5)
def _thread(cid):
    msgs = db.list_where("mail_log", company_id=cid, order_by="mail_id")
    if not msgs: st.caption("Nothing sent yet. Approve the draft above."); return
    for m in msgs:
        with st.chat_message("assistant" if m["direction"] == "OUT" else "user"):
            who = f"Agent → {mailbox.RECIPIENT}" + ("" if m["status"] == "SENT" else "  (FAILED, not delivered)") if m["direction"] == "OUT" else "Prospect reply"
            st.caption(f"{who} · {m['created_at']} UTC")
            st.text(m["body"])
    runs = db.list_where("agent_runs", company_id=cid, order_by="run_id desc")
    if runs:
        s = json.loads(runs[0]["state"])
        st.caption(f"Agent state: {s['reply_status']} · meeting {s['meeting_status']} · round {s['reply_round']} · CRM logged {s['crm_logged']}")
        with st.expander("Every tool call the agent made"): st.json(json.loads(runs[0]["trace"]), expanded=False)


def add_company(url, note=lambda t: None):
    """Any website in -> research, verdict, contact, draft. Always ends with a draft a human can review (or a clear error)."""
    note("Reading the website…")
    r = research_agent.research_company(url)
    if not r.get("company_id"): return None, "That doesn't look like a website address."
    cid = r["company_id"]
    note("Scoring against the ideal-customer rubric…")
    qa.qualify_company(cid)
    note("Finding the right person…")
    found = contact_agent.find_contacts(cid, demo_mode=True)
    best = found.get("best")
    ct = best["contact_id"] if best else (db.list_where("contacts", company_id=cid) or [{}])[0].get("contact_id")
    if not ct:     # rejected or unreadable companies have no contact search: use a clearly labelled placeholder
        ct = db.insert("contacts", company_id=cid, name="[SIMULATED] Demo Contact", designation="Head of Security (simulated)",
                       email=mailbox.RECIPIENT, role_rank=1, is_simulated=1)
    note("Writing the email…")
    try: outreach_agent.generate_email(cid, ct)
    except outreach_agent.RuleViolation as ex: return None, str(ex)
    return cid, None


def render():
    st.title("Sprinto Growth Agent")
    st.markdown(f"**1** Shortlist → **2** You approve the email → **3** The agent answers replies on its own.  All email goes to `{mailbox.RECIPIENT}`.")
    if not mailbox.configured(): st.error("Gmail is not connected yet: nothing can be sent. Set GMAIL_ADDRESS and GMAIL_APP_PASSWORD.")
    short = db.query("select * from companies where qualification_status in ('ICP FIT','REVIEW REQUIRED') and qualification_score >= ? "
                     "and company_id in (select company_id from emails) order by qualification_score desc", (qa.REVIEW_AT,))
    out_dis = db.query("select name, qualification_reason from companies where qualification_status='NOT A FIT' limit 3")
    with st.form("add", clear_on_submit=True):
        url = st.text_input("Try any company: paste its website", placeholder="https://company.com")
        if st.form_submit_button("Research and draft") and url.strip():
            with st.status("Working…") as box:
                cid_new, err = add_company(url.strip(), note=st.write)
                box.update(label=err or "Done", state="error" if err else "complete")
            if cid_new: st.session_state["demo_next"] = cid_new; st.rerun()
    others = db.query("select * from companies where company_id in (select company_id from emails) order by company_id desc")
    if not others: st.info("No drafts yet. Paste a website above."); return
    st.subheader(f"Shortlist: {len(short)} companies")
    cols = st.columns(len(short))
    for col, co in zip(cols, short):
        with col.container(border=True):
            st.markdown(f"**{co['name']}**\n\n### {co['qualification_score']:.0f}<small>/100</small>", unsafe_allow_html=True)
            st.caption(("✅ Fit" if co["qualification_status"] == "ICP FIT" else "🟡 Fit, needs human review") + " · " + co["website"].split("//")[1])
    if out_dis: st.caption("Rejected by the agent: " + " · ".join(f"**{r['name']}** ({r['qualification_reason'].split('Short-circuit disqualifier: ')[-1].split('.')[0][:60]})" for r in out_dis))

    ids = [c["company_id"] for c in short] + [c["company_id"] for c in others if c["company_id"] not in {x["company_id"] for x in short}]
    names = {c["company_id"]: c["name"] for c in others}
    if "demo_next" in st.session_state: st.session_state["demo_cid"] = st.session_state.pop("demo_next")
    if st.session_state.get("demo_cid") not in ids: st.session_state["demo_cid"] = ids[0]
    cid = st.radio("Company", ids, format_func=names.get, horizontal=True, key="demo_cid")
    co = db.get("companies", cid)
    if co["qualification_status"] == "NOT A FIT":
        st.warning(f"The agent does NOT recommend this company. {co['qualification_reason']} The draft is here for your review only.")
    elif co["research_status"] == "FAILED":
        st.warning("The website could not be read, so the draft is generic. Check it before sending.")
    with st.expander("Why this company (evidence with sources)"):
        for d in _points(co): st.markdown(f"**+{d['points']}** {d['dimension'].replace('_', ' ')}: {d['evidence'][:160]}  [source]({d['source_url']})" if d["source_url"] else f"**+{d['points']}** {d['dimension'].replace('_', ' ')}")
    em = db.list_where("emails", company_id=cid, order_by="email_id desc")[0]
    ct = db.get("contacts", em["contact_id"])
    st.subheader("Draft email")
    st.markdown(f"**To:** `{mailbox.RECIPIENT}`")
    st.caption(f"Written for {ct['name']}, {ct['designation']}{' (SIMULATED contact)' if ct['is_simulated'] else ''}")
    subj = st.text_input("Subject", em["subject"], key=f"ds{cid}")
    body = st.text_area("Body", em["body"], height=230, key=f"db{cid}")
    sent = em["sent_status"] != "NOT_SENT"
    if st.button("✔ Sent" if sent else "Approve & send", type="primary", disabled=sent or not mailbox.configured(), key=f"go{cid}"):
        try:
            if (subj, body) != (em["subject"], em["body"]): outreach_agent.save_email_edit(em["email_id"], subj, body)
            ok, msg = mailbox.send_outreach(em["email_id"])
            st.session_state["flash"] = msg; st.rerun()
        except outreach_agent.RuleViolation as ex: st.error(str(ex))

    st.subheader("Conversation")
    st.caption("Reply to the email and the agent answers within about 15 seconds. Or play the prospect here:")
    a, b, c = st.columns(3)
    say = None
    if a.button("“Interested, let's talk”", key=f"q1{cid}"): say = "Sounds interesting. Can we set up a call?"
    if b.button("“What does Sprinto do?”", key=f"q2{cid}"): say = "Can you send more information about what Sprinto does?"
    if c.button("“Not interested”", key=f"q3{cid}"): say = "Not interested, thanks."
    with st.form(f"rf{cid}", clear_on_submit=True):
        typed = st.text_input("Or type the prospect's reply", placeholder="Let's do Monday 4 January 2027 at 11:00 IST")
        if st.form_submit_button("Send as prospect") and typed.strip(): say = typed
    if say:
        with st.spinner("Agent is replying…"): mailbox.handle_reply(cid, say)
        st.rerun()
    _thread(cid)
