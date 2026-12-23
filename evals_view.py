"""The Evals page: every test case, what went in, what was expected, what happened. Read from eval/results.json,
which only the test runs write."""
import json
from html import escape as E
from pathlib import Path
import streamlit as st
import live_page

RESULTS = Path(__file__).resolve().parent / "eval" / "results.json"
ABOUT = {"Single replies and failures": "Shortlisting, drafting, each kind of reply, booking, broken tools and prompt-injection attempts.",
         "Whole conversations": "Several turns in a row, from first reply to booking, moving or cancelling, plus follow-ups when nobody answers.",
         "Mixed scenarios": "Different situations mixed inside one conversation.",
         "Code tests": "Checks on the code itself, one line per check."}


def table(cases):
    cols = [("Result", lambda c: f"<span class='chip {'g' if c['ok'] else 'r'}'>{'Pass' if c['ok'] else 'Fail'}</span>"),
            ("Scenario", lambda c: f"<span class='muted'>{E(c['area'])}" + (f" · {E(c['severity'])}" if c.get("severity") else "") + f"</span><br>{E(c['case'])}")]
    for key, head in (("sent", "What the prospect wrote"), ("expected", "Expected"), ("actual", "What happened")):
        if any(c.get(key) for c in cases): cols.append((head, lambda c, key=key: E(c.get(key) or "")))
    heads = "".join(f"<th>{h}</th>" for h, _ in cols)
    body = "".join("<tr>" + "".join(f"<td>{f(c)}</td>" for _, f in cols) + "</tr>" for c in cases)
    return f"<table class='t'><tr>{heads}</tr>{body}</table>"


def render():
    st.markdown(live_page.CSS, unsafe_allow_html=True)
    st.title("Evals")
    if not RESULTS.exists(): st.info("No test run has been recorded yet."); return
    data = json.loads(RESULTS.read_text())
    suites = [s for s in ABOUT if s in data]
    every = [c for s in suites for c in data[s]["cases"]]
    st.caption("Recorded from the last test run, not run live on this page. No email is sent and no calendar is touched: both are faked. "
               "The language model is real except in the code tests.")
    for col, s in zip(st.columns(len(suites)), suites):
        cases = data[s]["cases"]
        col.metric(s, f"{sum(c['ok'] for c in cases)} / {len(cases)}", border=True)
    failed = [c for c in every if not c["ok"]]
    st.markdown(f"**{len(every) - len(failed)} of {len(every)} checks passed.**" + (f" {len(failed)} failed." if failed else ""))
    only = st.toggle("Show only failures", key="eval_failures")
    for tab, s in zip(st.tabs(suites), suites):
        with tab:
            run = data[s]
            st.markdown(f"{ABOUT[s]}  \n<span class='muted'>Run {E(run['run'])} · {E(run['model'])}</span>", unsafe_allow_html=True)
            cases = [c for c in run["cases"] if not (only and c["ok"])]
            if not cases: st.markdown("<p class='muted'>No failures here.</p>", unsafe_allow_html=True); continue
            st.markdown(table(sorted(cases, key=lambda c: c["ok"])) if only else table(cases), unsafe_allow_html=True)
