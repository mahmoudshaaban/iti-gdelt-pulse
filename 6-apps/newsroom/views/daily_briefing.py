"""Daily briefing: a supervisor agent splits the job into questions and delegates each one to the analyst."""
from __future__ import annotations

import streamlit as st

import filters
import ui
from pulse.apps import local
from pulse.core.config import FOCUS_REGION, SANDBOX

st.title("Daily briefing")
ui.lesson("Multi-agent", "The briefing supervisor cannot query data itself. It delegates each question to the analyst "
          "(a sub-agent that sees only that question), then writes the briefing into sandbox/ (a WRITE tool: local, reversible).")

f = filters.current()
live = bool(st.session_state.get("live", False))
focus = ", ".join(f.regions) if f.regions else "the world"
default_task = f"Write today's briefing on {focus}" + (", with Egypt first." if f.regions == (FOCUS_REGION,) else ".")
task = st.text_area("Task for the supervisor", default_task, height=80, key="brief_task",
                    help="Follows the Scope filter in the sidebar. Edit it to change the briefing.")

if st.button("Write the briefing", type="primary"):
    with st.spinner("Delegating questions to the analyst..."):
        try:
            st.session_state["brief"] = local.ask("briefing", task, live)
        except Exception as err:  # noqa: BLE001 - show it, do not crash the page
            st.error(f"The briefing agent could not run: {err}")

trace = st.session_state.get("brief")
if trace:
    with st.container(border=True):
        ui.show_trace(trace)
    delegated = [s for s in trace.steps if s.get("kind") == "tool" and "analyst" in str(s.get("name", ""))]
    if delegated:
        st.caption(f"The supervisor delegated {len(delegated)} question(s) to the analyst.")

files = sorted(SANDBOX.glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True) if SANDBOX.exists() else []
if files:
    with st.expander(f"Briefings written to sandbox/ ({len(files)})"):
        chosen = st.selectbox("File", files, format_func=lambda p: p.name, key="brief_file")
        st.markdown(chosen.read_text(encoding="utf-8"))
