"""The outreach report on the Dashboard."""
import pandas as pd
import streamlit as st
from database import db
from services import history, outreach_report as R


@st.fragment(run_every=30)
def render():
    st.subheader("Outreach by week, month and quarter")
    threads, loading = history.threads_so_far()
    if loading: st.caption("Reading your sent emails from Gmail. This can take a minute; it appears by itself."); return
    rows = R.rows(threads, history.known_names(), current={m["msg_id"] for m in db.list_where("mail_log") if m["msg_id"]})
    if not rows: st.markdown("<p class='muted'>No emails sent yet.</p>", unsafe_allow_html=True); return
    listed = {c["name"].lower() for c in db.list_where("companies")}
    for r in rows: r["On Live page"] = "Yes" if r["Company"].lower() in listed else "No, earlier run"
    st.info(f"This report covers every run: every email ever sent from the agent's Gmail. The Live page shows only the current list of {len(listed)} companies. "
            "The last column says which is which.")
    by = st.radio("Period", ["Week", "Month", "Quarter"], horizontal=True, key="report_by", label_visibility="collapsed")
    st.dataframe(pd.DataFrame(R.summary(rows, by)), hide_index=True, width="stretch")
    detail = pd.DataFrame([{"Company": r["Company"], "On Live page": r["On Live page"], "Contacted (IST)": r["when"].strftime("%d %b %Y, %H:%M"), **{k: r[k] for k in ("Status", "Next action", "Run", "Emails", "Replies", "Disagreement")}} for r in rows])
    st.markdown("**Every outreach**")
    st.dataframe(detail, hide_index=True, width="stretch", height=300)
    st.download_button("Download CSV", detail.to_csv(index=False), "outreach_report.csv", "text/csv")
    st.markdown("**Where each company stands now**")
    groups = R.lists(rows)
    for tab, (name, members) in zip(st.tabs([f"{k} ({len(v)})" for k, v in groups.items()]), groups.items()):
        with tab:
            if not members: st.markdown("<p class='muted'>No company here.</p>", unsafe_allow_html=True); continue
            st.dataframe(pd.DataFrame([{"Company": r["Company"], "Last contacted (IST)": r["when"].strftime("%d %b, %H:%M"), "Next action": r["Next action"]} for r in members]),
                         hide_index=True, width="stretch")
    st.caption(f"Churned: they said no or asked to be removed. No response: nothing back after {R.QUIET_AFTER} days. Quarters are calendar quarters.")
