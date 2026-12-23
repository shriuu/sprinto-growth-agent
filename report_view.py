"""The weekly report: headline numbers and charts first, the rows behind them folded away."""
import altair as alt
import pandas as pd
import streamlit as st
from database import db
from services import history, outreach_report as R
import pipeline_view

TEAL, ORANGE, GREEN, RED, GREY = "#0f766e", "#c2410c", "#15803d", "#b91c1c", "#64748b"
pct = lambda part, whole: f"{part / whole:.0%}" if whole else "–"


def bars(df, label, order, color=TEAL, scale=None, height=260):
    """Horizontal bars with the number written at the end of each."""
    base = alt.Chart(df).encode(y=alt.Y(f"{label}:N", sort=order, title=None, axis=alt.Axis(labelLimit=200, labelFontSize=13)),
                                x=alt.X("Count:Q", title=None, axis=None, scale=alt.Scale(domain=[0, max(1, df["Count"].max()) * 1.3])),
                                tooltip=[label, "Count", "Share"])
    fill = alt.Color(f"{label}:N", scale=scale, legend=None) if scale else alt.value(color)
    text = base.mark_text(align="left", dx=6, fontSize=13, fontWeight="bold", color="#10302b").encode(text="Text:N")
    return (base.mark_bar(cornerRadiusEnd=4, height=22).encode(color=fill) + text).properties(height=height).configure_view(strokeWidth=0)


def funnel_chart():
    counts = pipeline_view.funnel_counts()
    total = counts[0][1]
    df = pd.DataFrame([{"Stage": s, "Count": n, "Share": f"{pct(n, total)} of found", "Text": f"{n}  ·  {pct(n, total)}"} for s, n in counts])
    return bars(df, "Stage", [s for s, _ in counts])


def outcome_chart(rows):
    """Where each contacted company stands now, one bar per outcome."""
    groups = R.lists(rows)
    names = {"Meeting booked": GREEN, "Pending reply": ORANGE, "Do not contact": RED}
    total = sum(len(v) for v in groups.values())
    df = pd.DataFrame([{"Outcome": k, "Count": len(groups[k]), "Share": pct(len(groups[k]), total), "Text": f"{len(groups[k])}  ·  {pct(len(groups[k]), total)}"} for k in names])
    return bars(df, "Outcome", list(names), scale=alt.Scale(domain=list(names), range=list(names.values())), height=150)


def score_chart():
    bands = ["0–19", "20–39", "40–59", "60–79", "80–100"]
    scores = [c["qualification_score"] or 0 for c in db.list_where("companies")]
    n = [sum(lo <= s < lo + 20 or (lo == 80 and s == 100) for s in scores) for lo in (0, 20, 40, 60, 80)]
    df = pd.DataFrame([{"Score": b, "Count": c, "Share": pct(c, len(scores)), "Group": "Score 40 or more" if i >= 2 else "Below 40"} for i, (b, c) in enumerate(zip(bands, n))])
    base = alt.Chart(df).encode(x=alt.X("Score:N", sort=bands, title=None, axis=alt.Axis(labelAngle=0)), y=alt.Y("Count:Q", title=None, axis=None),
                                tooltip=["Score", "Count", "Share"])
    bar = base.mark_bar(cornerRadiusEnd=4).encode(color=alt.Color("Group:N", scale=alt.Scale(domain=["Score 40 or more", "Below 40"], range=[TEAL, "#b6c2d1"]), legend=alt.Legend(orient="top", title=None)))
    return (bar + base.mark_text(dy=-8, fontSize=13, fontWeight="bold", color="#10302b").encode(text="Count:Q")).properties(height=240).configure_view(strokeWidth=0)


def trend_chart(summary, by):
    kinds = {"Companies contacted": TEAL, "Replied": ORANGE, "Meetings booked": GREEN, "Churned": RED}
    df = pd.DataFrame([{by: row[by], "Measure": k, "Count": row[k]} for row in summary for k in kinds])
    order = [row[by] for row in summary][::-1]
    base = alt.Chart(df).encode(x=alt.X(f"{by}:N", sort=order, title=None, axis=alt.Axis(labelAngle=0)), xOffset=alt.XOffset("Measure:N", sort=list(kinds)),
                                y=alt.Y("Count:Q", title=None, axis=None), tooltip=[by, "Measure", "Count"])
    bar = base.mark_bar(cornerRadiusEnd=4).encode(color=alt.Color("Measure:N", scale=alt.Scale(domain=list(kinds), range=list(kinds.values())), legend=alt.Legend(orient="top", title=None)))
    return (bar + base.mark_text(dy=-8, fontSize=12, color="#10302b").encode(text="Count:Q")).properties(height=260).configure_view(strokeWidth=0)


def box(column, key, title, height=370):
    c = column.container(border=True, key=key, height=height)
    c.markdown(f"<div class='h'>{title}</div>", unsafe_allow_html=True)
    return c


@st.fragment(run_every=30)
def render():
    threads, loading = history.threads_so_far()
    rows = [] if loading else R.rows(threads, history.known_names(), current={m["msg_id"] for m in db.list_where("mail_log") if m["msg_id"]})
    stages = dict(pipeline_view.funnel_counts())
    groups = R.lists(rows)
    # Gmail is read every ten minutes, so this run's own records are counted alongside it
    names = {c["company_id"]: c["name"].lower() for c in db.list_where("companies")}
    ours = lambda found: {names[m["company_id"]] for m in found if m["company_id"] in names}
    sent = {r["Company"].lower() for r in rows} | ours(db.list_where("mail_log", direction="OUT", status="SENT"))
    answered = {r["Company"].lower() for r in rows if r["Replies"]} | ours(db.list_where("mail_log", direction="IN"))
    booked = {r["Company"].lower() for r in groups["Meeting booked"]} | ours(db.list_where("meetings", meeting_status="CONFIRMED"))
    contacted, replied = len(sent), len(answered)
    tiles = [("Companies found", stages["Discovered"]), ("ICP fit", stages["Shortlisted"]), ("Fit rate", pct(stages["Shortlisted"], stages["Discovered"])),
             ("Contacted", contacted), ("Reply rate", pct(replied, contacted)),
             ("Meeting rate", pct(len(booked), contacted)), ("Churn", pct(len(groups["Do not contact"]), contacted))]
    for col, (label, value) in zip(st.columns(4) + st.columns(4), tiles): col.metric(label, value, border=True)

    left, right = st.columns(2)
    with box(left, "card_funnel", "Funnel · current list"): st.altair_chart(funnel_chart(), width="stretch")
    with box(right, "card_scores", "Fit scores"): st.altair_chart(score_chart(), width="stretch")
    if loading: st.caption("Loading…"); return
    if not rows: st.markdown("<p class='muted'>No emails sent yet.</p>", unsafe_allow_html=True); return

    left, right = st.columns(2)
    with box(left, "card_outcomes", "Outcomes · all runs", 450): st.altair_chart(outcome_chart(rows), width="stretch")
    with box(right, "card_trend", "Trend · all runs", 450):
        by = st.radio("Period", ["Week", "Month", "Quarter"], horizontal=True, key="report_by", label_visibility="collapsed")
        st.altair_chart(trend_chart(R.summary(rows, by), by), width="stretch")

    listed = {c["name"].lower() for c in db.list_where("companies")}
    for r in rows: r["On Live page"] = "Yes" if r["Company"].lower() in listed else "No, earlier run"
    detail = pd.DataFrame([{"Company": r["Company"], "On Live page": r["On Live page"], "Contacted (IST)": r["when"].strftime("%d %b %Y, %H:%M"),
                            **{k: r[k] for k in ("Status", "Next action", "Run", "Emails", "Replies", "Disagreement")}} for r in rows])
    with st.expander("Companies by status"):
        for tab, (name, members) in zip(st.tabs([f"{k} ({len(v)})" for k, v in groups.items()]), groups.items()):
            with tab:
                if not members: st.markdown("<p class='muted'>No company here.</p>", unsafe_allow_html=True); continue
                st.dataframe(pd.DataFrame([{"Company": r["Company"], "Last contacted (IST)": r["when"].strftime("%d %b, %H:%M"), "Next action": r["Next action"]} for r in members]),
                             hide_index=True, width="stretch")
    with st.expander("Every outreach"):
        st.dataframe(detail, hide_index=True, width="stretch", height=300)
        st.download_button("Download CSV", detail.to_csv(index=False), "outreach_report.csv", "text/csv")
