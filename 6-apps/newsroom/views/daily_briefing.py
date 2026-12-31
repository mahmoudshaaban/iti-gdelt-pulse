"""Daily briefing: a supervisor agent splits the job into questions and delegates each one to the analyst.

Lesson for students (multi-agent): the supervisor cannot query data itself. It asks the analyst one self-contained
question at a time (the analyst is a sub-agent that sees only that question), then saves the briefing as a markdown
file in sandbox/. Saving is a WRITE tool: local and reversible, so it runs without asking. No tool is EXTERNAL.
"""
from __future__ import annotations

import streamlit as st

import filters
import queries
import ui
from i18n import lang, t
from pulse.apps import local
from pulse.core.config import FOCUS_REGION, SANDBOX

# The supervisor's tools and their risk level, copied from src/pulse/agents/team.py (briefing_tools).
TOOLS = [("get_data_window", "READ"), ("ask_analyst", "READ"), ("save_briefing", "WRITE")]


def tool_badges(tools: list[tuple[str, str]]) -> str:
    """One Markdown line: each tool name with a coloured risk badge (green READ, orange WRITE, red EXTERNAL)."""
    return " ".join(f"`{name}` :{ui.RISK_COLORS.get(risk, 'gray')}-badge[{risk}]" for name, risk in tools)


def at_a_glance(live: bool) -> None:
    """Three short answers a first-time visitor needs: what the agents do, what they may touch, what it costs."""
    what, tools, cost = st.columns(3, border=True)
    what.markdown(f"**{t('daily_briefing.glance.what_title')}**  \n{t('daily_briefing.glance.what')}")
    tools.markdown(f"**{t('daily_briefing.glance.tools_title')}**  \n{tool_badges(TOOLS)}")
    tools.caption(t("daily_briefing.glance.tools_note"))
    cost.markdown(f"**{t('daily_briefing.glance.cost_title')}**  \n"
                  + (t("daily_briefing.glance.cost_live") if live else t("daily_briefing.glance.cost_offline")))
    cost.caption(t("daily_briefing.glance.approval"))


# ----------------------------------------------------------------------------- page header
st.title(t("daily_briefing.title"))
ui.lesson(t("daily_briefing.lesson_tag"), t("daily_briefing.lesson"))

f = filters.current()
live = bool(st.session_state.get("live", False))      # the "Use Claude (live)" toggle in the sidebar
at_a_glance(live)
if lang() != "en":                                     # the scripted planner reads and writes English
    st.caption(t("daily_briefing.english_note"))

# ----------------------------------------------------------------------------- the task
# The task stays in ENGLISH in every language: it is sent to the agent as it is, and the offline scripted planner
# finds the region and the domain by their English names (src/pulse/agents/planner.py).
focus = ", ".join(f.regions) if f.regions else "the world"
default_task = f"Write today's briefing on {focus}" + (", with Egypt first." if f.regions == (FOCUS_REGION,) else ".")
task = st.text_area(t("daily_briefing.task_label"), default_task, height=80, key="brief_task",
                    help=t("daily_briefing.task_help"))

if st.button(t("daily_briefing.run"), type="primary"):
    with st.spinner(t("daily_briefing.running")):
        try:
            st.session_state["brief"] = local.ask("briefing", task, live, edition=queries.edition().name)
        except Exception as err:  # noqa: BLE001 - show it, do not crash the page
            st.error(t("daily_briefing.error", err=err))

# ----------------------------------------------------------------------------- the result
trace = st.session_state.get("brief")
if trace:
    with st.container(border=True):
        ui.show_trace(trace)
    # Count the delegations: tool steps whose name mentions the analyst (the ask_analyst tool).
    delegated = [s for s in trace.steps if s.get("kind") == "tool" and "analyst" in str(s.get("name", ""))]
    if delegated:
        st.caption(t("daily_briefing.delegated", n=len(delegated)))

# Briefings saved by the WRITE tool, newest first. They are ordinary markdown files: open, edit or delete them.
files = sorted(SANDBOX.glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True) if SANDBOX.exists() else []
if files:
    with st.expander(t("daily_briefing.files", n=len(files))):
        chosen = st.selectbox(t("daily_briefing.file"), files, format_func=lambda p: p.name, key="brief_file")
        with ui.ltr_box():                             # briefings are written in English: left to right
            st.markdown(chosen.read_text(encoding="utf-8"))
