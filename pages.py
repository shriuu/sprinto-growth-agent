"""The four focused tabs: who wants what, the call calendar, how much people change the drafts, and what it costs."""
import difflib, html, re
from datetime import datetime
import pandas as pd
import json
import streamlit as st
from services import calendar_service
from services import compose

import live_page as L
from agents import outreach_agent, reply_graph
from database import db
from services import mailbox, usage
from services.nextstep import next_step

E = lambda s: html.escape(str(s or ""))
INTENTS = ["Interested", "Needs more info", "Hesitant", "Not interested", "Out of office", "Blocked", "No reply yet", "Not emailed"]


def intent_rows():
    rows = []
    for c in db.list_where("companies", order_by="qualification_score desc"):
        mail = db.list_where("mail_log", company_id=c["company_id"], order_by="mail_id")
        last = next((m for m in reversed(mail) if m["direction"] == "IN"), None)
        intent = last["label"] if last else "No reply yet" if mail else "Not emailed"
        rows.append({"id": c["company_id"], "Company": c["name"], "Score": int(c["qualification_score"] or 0), "Intent": intent or "Hesitant",
                     "Their words": last["quote"] if last else "", "Next step": next_step(c["company_id"])})
    return rows


SIGNALS = (("enterprise_buyer_pressure", "Buyer pressure", 25), ("active_compliance_intent", "Compliance intent", 25), ("growth_momentum", "Growth", 15),
           ("certification_gap", "Certification gap", 15), ("security_sensitive_buyers", "Sensitive buyers", 10), ("cloud_native_stack", "Cloud stack", 10))


def scoring(ids):
    """Where each score comes from: the six signals, their points out of the maximum, and how sure the evidence is."""
    heads = "".join(f"<th>{label}<br>/{top}</th>" for _, label, top in SIGNALS)
    body = ""
    st.subheader("How each score is built")
    found = [c for c in db.list_where("companies", order_by="qualification_score desc") if c["company_id"] in ids]
    top_n = st.slider("Companies to show, best score first", 1, len(found), min(5, len(found)), key="score_rows") if len(found) > 1 else len(found)
    for c in found[:top_n]:
        points = {d["dimension"]: d["points"] for d in json.loads(c["qualification_detail"] or "{}").get("dimensions", [])}
        cells = "".join(f"<td>{points[k]:.0f}</td>" if points.get(k) is not None else "<td>–</td>" for k, _, _ in SIGNALS)
        body += (f"<tr><td><b>{E(c['name'])}</b></td>{cells}<td><b>{c['qualification_score'] or 0:.0f}</b></td>"
                 f"<td>{(c['qualification_confidence'] or 0):.0%}</td></tr>")
    st.markdown(f"<table class='t'><tr><th>Company</th>{heads}<th>Total<br>/100</th><th>Evidence<br>confidence</th></tr>{body}</table>", unsafe_allow_html=True)


@st.dialog("Draft a mail", width="large")
def compose_dialog(cid):
    """A mail to one company: draft it, edit it, send it."""
    st.markdown(f"**{E(db.get('companies', cid)['name'])}**")
    subject_key, body_key = f"mail_subject_{cid}", f"mail_body_{cid}"
    st.session_state.setdefault(subject_key, compose.subject_for(cid))
    st.session_state.setdefault(body_key, "")
    if st.button("Write draft", key="mail_write"):
        text = compose.draft(cid)
        if text: st.session_state[body_key] = text
        else: st.warning("No model available. Write it yourself below.")
    st.text_input("Subject", key=subject_key)
    st.text_area("Message", key=body_key, height=220)
    st.markdown(f"<span class='muted'>Goes to {E(mailbox.RECIPIENT)}</span>", unsafe_allow_html=True)
    if st.button("Send", type="primary", key="mail_send"):
        ok, msg = compose.send(cid, st.session_state[subject_key], st.session_state[body_key])
        (st.success if ok else st.error)(msg)


def intent():
    st.markdown(L.CSS, unsafe_allow_html=True)
    st.title("Replies")
    rows = intent_rows()
    fit = {c["company_id"] for c in L.fit_companies()}
    fits = [r["Score"] for r in rows if r["id"] in fit]
    a, b, c, d = st.columns(4)
    a.metric("Companies scored", len(rows), border=True)
    b.metric("Fit, writing to them", len(fits), border=True)
    c.metric("Dropped", len(rows) - len(fits), border=True)
    d.metric("Average fit score", f"{sum(fits) / len(fits):.0f}" if fits else "–", border=True)
    everything = st.toggle("Include companies not emailed yet")
    rows = [r for r in rows if everything or r["Intent"] != "Not emailed"]
    present = [i for i in INTENTS if any(r["Intent"] == i for r in rows)]
    pick = st.pills("Intent", ["All"] + present, default="All", format_func=lambda i: f"{i} ({len(rows) if i == 'All' else sum(r['Intent'] == i for r in rows)})", label_visibility="collapsed") or "All"
    shown = [r for r in rows if pick in ("All", r["Intent"])]
    if not shown: st.markdown("<p class='muted'>Nothing here yet.</p>", unsafe_allow_html=True); return
    widths = [1.5, 1.6, 0.6, 1.3, 2.1, 2.1]
    for col, title in zip(st.columns(widths), ["Company", "", "Score", "Intent", "Their words", "Next step"]):
        col.markdown(f"<span class='muted'><b>{title}</b></span>", unsafe_allow_html=True)
    for r in shown:
        with st.container(border=True):
            name, button, score, intent_, words, ahead = st.columns(widths, vertical_alignment="center")
            name.markdown(f"<b>{E(r['Company'])}</b>", unsafe_allow_html=True)
            if button.button("Draft", key=f"mail_{r['id']}", icon=":material/edit:", width="stretch"): compose_dialog(r["id"])
            score.markdown(f"{r['Score']}")
            intent_.markdown(f"<span class='chip {L.CHIP.get(r['Intent'], 'n')}'>{E(r['Intent'])}</span>", unsafe_allow_html=True)
            words.markdown(f"<i>{E(r['Their words'])}</i>", unsafe_allow_html=True)
            ahead.markdown(E(r["Next step"]), unsafe_allow_html=True)


def calendar():
    st.markdown(L.CSS, unsafe_allow_html=True)
    st.title("Calls")
    with st.container(border=True, key="card_calendar"): L.call_calendar()
    st.subheader("Booked calls")
    meets = db.list_where("meetings", meeting_status="CONFIRMED", order_by="start_time")
    if not meets: st.markdown("<p class='muted'>None booked yet.</p>", unsafe_allow_html=True)
    for m in meets:
        co = db.get("companies", m["company_id"])
        a, b, c = st.columns([4, 1, 1])
        a.markdown(f"**{E(co['name'])}** · {datetime.fromisoformat(m['start_time']):%A %d %B, %H:%M} IST")
        with a.popover("Details and join", icon=":material/info:"):
            st.text(L.call_about(m))
            meet, event = calendar_service.event_links(m)
            if meet: st.link_button("Join call", meet, type="primary", icon=":material/videocam:")
            if event: st.link_button("Open in Calendar", event)
        if b.button("New time", key=f"mv{m['meeting_id']}", width="stretch"): _change(co, m, move=True)
        if c.button("Cancel", key=f"cx{m['meeting_id']}", width="stretch"): _change(co, m, move=False)


def _change(co, meeting, move):
    """A person here cancels or moves a call; the prospect is told."""
    cid, when = co["company_id"], f"{datetime.fromisoformat(meeting['start_time']):%A %d %B, %H:%M} IST"
    reply_graph.cancel_meetings(cid)
    if move:
        slots, nice = reply_graph.offer_new_times(cid, meeting["contact_id"])
        body = f"I'm sorry, I need to move our call on {when}.\n\nWould one of these work instead?\n\n{nice}"
        _resume(cid, slots)
    else:
        body = f"I'm sorry, I need to cancel our call on {when}.\n\nReply whenever it suits you and we'll find a new time."
    first = db.query("select subject, msg_id from mail_log where company_id=? and direction='OUT' order by mail_id limit 1", (cid,))
    subject = mailbox.TAG_RX.sub("", first[0]["subject"]).strip() if first else "Our call"
    ok, msg = mailbox.send(cid, f"Re: {subject}", body, reply_to_id=first[0]["msg_id"] if first else None)
    st.session_state["flash"] = msg
    st.rerun()


def _resume(company_id, slots):
    """So that their 'the second one' is understood as a pick from these new times."""
    import json
    runs = db.list_where("agent_runs", company_id=company_id, order_by="run_id")
    state = json.loads(runs[-1]["state"]) if runs and runs[-1]["state"] else {"company_id": company_id, "contact_id": None}
    state.update(meeting_status="pending_confirmation", times_proposed=slots, reply_round=0, outbox=[], halted=None, guard=None)
    db.insert("agent_runs", company_id=company_id, state=json.dumps(state, default=str), trace="[]", outcome="WAITING: times proposed by a person")


def _diff(a, b):
    """Word by word, keeping the paragraphs of the email."""
    words = lambda t: re.findall(r"\n|[^\s]+", t or "")
    x, y, out = words(a), words(b), []
    show = lambda part: " ".join("<br>" if w == "\n" else E(w) for w in part)
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, x, y, autojunk=False).get_opcodes():
        if tag == "equal": out.append(show(x[i1:i2])); continue
        if i2 > i1: out.append(f"<del style='color:#8c231c'>{show(x[i1:i2])}</del>")
        if j2 > j1: out.append(f"<ins style='color:#1f5b25;text-decoration:none;background:#dcebd6'>{show(y[j1:j2])}</ins>")
    return " ".join(out)


def do_not_contact():
    st.subheader("Do not contact")
    with st.form("dnc", clear_on_submit=True, border=False):
        a, b = st.columns([4, 1])
        dom = a.text_input("Domain", placeholder="customer.com", label_visibility="collapsed")
        if b.form_submit_button("Add") and dom.strip(): outreach_agent.add_do_not_contact(dom.strip())
    blocked = db.list_where("do_not_contact")
    if blocked: st.dataframe(pd.DataFrame(blocked)[["domain", "reason"]], hide_index=True, width="stretch")


def disagreement():
    st.title("Disagreement")
    st.markdown("How much a person changed the agent's draft before sending. **0** = sent as written. **1** = rejected.")
    rows = db.list_where("corrections", order_by="correction_id desc")
    if not rows: st.info("No drafts reviewed yet."); do_not_contact(); return
    vals = [(r["disagreement"] or 0) / 100 for r in rows]
    a, b, c, d = st.columns(4)
    a.metric("Average", f"{sum(vals) / len(vals):.2f}", border=True)
    b.metric("Sent as written", sum(r["decision"] == "APPROVED_UNTOUCHED" for r in rows), border=True)
    c.metric("Edited", sum(r["decision"] == "EDITED" for r in rows), border=True)
    d.metric("Rejected", sum(r["decision"] == "REJECTED" for r in rows), border=True)
    edited, rejected = (sum(r["decision"] == k for r in rows) / len(rows) for k in ("EDITED", "REJECTED"))
    st.markdown(f"<p class='muted'>{edited:.0%} of {len(rows)} reviewed drafts were edited, {rejected:.0%} rejected.</p>", unsafe_allow_html=True)
    for r, v in zip(rows, vals):
        co = db.get("companies", r["company_id"])
        what = {"APPROVED_UNTOUCHED": "sent as written", "EDITED": "edited", "REJECTED": "rejected"}.get(r["decision"], r["decision"])
        with st.expander(f"{co['name'] if co else 'Company'} · {v:.2f} · {what}", expanded=r["decision"] == "EDITED"):
            if r["decision"] == "EDITED": st.markdown(_diff(r["generated_body"], r["final_body"]), unsafe_allow_html=True)
            else: st.markdown("<p class='muted'>Sent without changes.</p>", unsafe_allow_html=True)
    do_not_contact()


def cost():
    st.title("Cost")
    totals = usage.totals()
    with st.expander("Prices used (US dollars per million tokens; check them against the provider's page)"):
        prices = {}
        for model, (i, o) in usage.PRICES.items():
            a, b = st.columns(2)
            prices[model] = (a.number_input(f"{model} input", value=i, step=0.05, format="%.2f"), b.number_input(f"{model} output", value=o, step=0.05, format="%.2f"))
    rows, total = [], 0.0
    for t in totals:
        price = prices.get(t["model"])
        usd = (t["in_tokens"] * price[0] + t["out_tokens"] * price[1]) / 1e6 if price else 0.0
        total += usd
        note = "" if price else "free plan" if t["provider"] in ("Hunter", "Tavily", "Gemini") else "no price entered"
        rows.append({"Service": t["provider"], "Used for": t["model"], "Calls": t["calls"], "Tokens in": t["in_tokens"], "Tokens out": t["out_tokens"], "Cost (USD)": f"{usd:.4f}", "Note": note})
    companies = len(db.list_where("companies"))
    meetings = len(db.list_where("meetings", meeting_status="CONFIRMED"))
    a, b, c = st.columns(3)
    a.metric("Total", f"${total:.4f}", border=True)
    b.metric("Per company researched", f"${total / companies:.4f}" if companies else "–", border=True)
    c.metric("Per call booked", f"${total / meetings:.4f}" if meetings else "–", border=True)
    if rows: st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    else: st.markdown("<p class='muted'>Nothing used since the app last started.</p>", unsafe_allow_html=True)
