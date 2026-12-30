"""GDELT Pulse News Hub: one place to follow world news, and a tour of an agentic data product.

    python iti-gdelt-pulse/run.py          (builds the warehouse if needed, then opens this app)

How this app is organised (read in this order):
    app.py        this file: page setup, the global sidebar, the page list (st.navigation)
    filters.py    the sidebar filters -> a Filters object every page reads
    queries.py    every SQL query: read-only connections, bound parameters, metric formulas from the ontology
    ui.py         colours per domain, lesson line, headline cards, agent traces (defined once)
    views/*.py    one file per page

Pages, grouped the way the lecture runs:
    News         News Hub · Domain explorer · Events radar        (data engineering + semantic layer)
    Agents       Ask the analyst · Daily briefing · Chaos lab + Ops  (agentic AI, human in the loop)
    Trust        Data trust · Learn                                 (data contracts, requirements)
"""
from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

HERE = Path(__file__).resolve().parent                  # 6-apps/newsroom/
ROOT = HERE.parents[1]                                  # iti-gdelt-pulse/
for path in (HERE, ROOT / "src"):                       # so `import queries` and `import pulse` work from anywhere
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import filters  # noqa: E402
import ui  # noqa: E402
from pulse import local  # noqa: E402

# Branding: the session is run at ITI (Information Technology Institute), so its logo is on every page.
ASSETS = HERE / "assets"
ITI_ICON = str(ASSETS / "iti-logo.png")                 # the ITI mark: browser tab, sidebar top, brand bar on every page

st.set_page_config(page_title="GDELT Pulse News Hub · ITI", page_icon=ITI_ICON,
                   layout="wide", initial_sidebar_state="expanded")
st.logo(ITI_ICON, size="large")                          # top of the sidebar; st.logo is max 32 px high, so the mark only

local.ensure_warehouse()                                # first start: build the warehouse from the sample (a few seconds)

pages = {
    "News": [
        st.Page("views/news_hub.py", title="News Hub", default=True),
        st.Page("views/domain_explorer.py", title="Domain explorer"),
        st.Page("views/events_radar.py", title="Events radar"),
    ],
    "Agents": [
        st.Page("views/ask_analyst.py", title="Ask the analyst"),
        st.Page("views/daily_briefing.py", title="Daily briefing"),
        st.Page("views/chaos_ops.py", title="Chaos lab + Ops"),
    ],
    "Trust and learning": [
        st.Page("views/data_trust.py", title="Data trust"),
        st.Page("views/learn.py", title="Learn: project map"),
    ],
}
page = st.navigation(pages)

with st.sidebar:
    st.markdown("### GDELT Pulse News Hub")
    st.caption("World news from GDELT, cleaned, checked and explained. DuckDB on your laptop.")
    st.session_state["_filters"] = filters.sidebar()     # pages read it with filters.current()

    st.divider()
    st.subheader("Agent mode")
    if ui.PUBLIC_DEMO:                                   # shared link: never spend money on visitors' questions
        st.session_state["live"] = False
        st.caption("Offline: scripted planner, free and repeatable. " + ui.PUBLIC_NOTE)
    else:
        st.toggle("Use Claude (live)", key="live", value=False,
                  help="Off (default): a scripted planner plays the model. Free, offline and the same every time. "
                       "On: Claude chooses the tools. Every question costs money and needs `ant auth login` "
                       "or ANTHROPIC_API_KEY.")
        st.caption("Live: Claude decides, paid per question." if st.session_state["live"]
                   else "Offline: scripted planner, free and repeatable.")

# A slim brand bar above every page: ITI mark + session name. Drawn here once, so no page has to repeat it.
mark, title = st.columns([1, 12], vertical_alignment="center")
mark.image(ITI_ICON, width=72)
title.markdown("**ITI · Information Technology Institute**  \n"
               ":gray[Agentic Data Engineering session · GDELT Pulse, a tutorial data product]")
st.divider()

page.run()
