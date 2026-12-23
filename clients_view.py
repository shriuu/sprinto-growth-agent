"""The Clients page: prospects who showed interest, and what is happening with each of them now."""
from datetime import datetime
from html import escape as E
import pandas as pd
import streamlit as st
import live_page
from database import db
from services import history, outreach_report as R
from services.nextstep import next_step

KEEN = ("Interested", "Needs more info")


def current():
    """This run's clients, latest news first: they asked for something or have a call, and have not said no."""
    out = []
    for c in db.list_where("companies"):
        cid = c["company_id"]
        mail = db.list_where("mail_log", company_id=cid, order_by="mail_id")
        theirs = [m for m in mail if m["direction"] == "IN"]
        calls = db.list_where("meetings", company_id=cid, meeting_status="CONFIRMED", order_by="start_time")
        said_no = theirs and theirs[-1]["label"] == "Not interested"
        if said_no or not (calls or any(m["label"] in KEEN for m in theirs)): continue
        status = "Call booked" if calls else "Asking questions" if theirs[-1]["label"] == "Needs more info" else "Interested"
        out.append({"id": cid, "Company": c["name"], "Status": status, "words": theirs[-1]["quote"] if theirs else "", "at": mail[-1]["created_at"] if mail else "",
                    "call": f"{datetime.fromisoformat(calls[0]['start_time']):%a %d %b, %H:%M} IST" if calls else "Not booked yet",
                    "next": next_step(cid)})
    return sorted(out, key=lambda r: r["at"], reverse=True)


@st.fragment(run_every=3)
def now():
    rows = current()
    a, b, c = st.columns(3)
    a.metric("Clients", len(rows), border=True)
    b.metric("Calls booked", sum(r["Status"] == "Call booked" for r in rows), border=True)
    c.metric("Still to book", sum(r["Status"] != "Call booked" for r in rows), border=True)
    if not rows: st.markdown("<p class='muted'>No one has shown interest in this run yet. They appear here as soon as they reply.</p>", unsafe_allow_html=True); return
    body = "".join(f"<tr><td><span class='co'>{E(r['Company'])}</span></td><td><span class='chip {'g' if r['Status'] == 'Call booked' else 'b'}'>{r['Status']}</span></td>"
                   f"<td><i>{E(r['words'] or '')}</i></td><td>{live_page.clock(r['at']) if r['at'] else ''}</td><td>{r['call']}</td><td>{E(r['next'])}</td></tr>" for r in rows)
    st.markdown(f"<table class='t'><tr><th>Company</th><th>Status</th><th>Their last words</th><th>Last update</th><th>Call</th><th>Next step</th></tr>{body}</table>", unsafe_allow_html=True)


@st.fragment(run_every=30)
def earlier():
    """Read from Gmail, so a restart does not lose them."""
    threads, loading = history.threads_so_far()
    if loading: st.caption("Reading earlier emails from Gmail. This can take a minute."); return
    here = {r["Company"] for r in current()}
    ids = {m["msg_id"] for m in db.list_where("mail_log") if m["msg_id"]}
    rows = [r for name, group in R.lists(R.rows(threads, history.known_names(), current=ids)).items() if name != "Do not contact"
            for r in group if r["Status"] in ("Meeting booked", "In conversation") and r["Company"] not in here]
    if not rows: return
    st.subheader("From earlier runs")
    st.dataframe(pd.DataFrame([{"Company": r["Company"], "Status": r["Status"], "Last contacted (IST)": r["when"].strftime("%d %b, %H:%M"), "Next action": r["Next action"]} for r in rows]),
                 hide_index=True, width="stretch")


def render():
    st.markdown(live_page.CSS, unsafe_allow_html=True)
    st.title("Clients")
    st.caption("Prospects who showed interest. The full emails are on the Live page.")
    now()
    earlier()
