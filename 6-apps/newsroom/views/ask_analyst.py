"""Ask the analyst: chat with a read-only agent. Every answer shows the tools it called, the SQL and the sources.

Lesson for students: an agent is a model in a loop with tools. This agent may only READ (look up the ontology,
list tables, run a guarded SELECT, search headlines). With no WRITE or EXTERNAL tool there is nothing for a human
to approve: the worst it can do is answer badly, and the trace under each answer lets you check every step.
"""
from __future__ import annotations

import streamlit as st

import ui
from i18n import lang, t
from pulse.apps import local

# The analyst's tools and their risk level, copied from src/pulse/agents/team.py (analyst_tools).
# Written here so the page can explain the agent BEFORE it runs. Risk names stay in English: they are code.
TOOLS = [("lookup_ontology", "READ"), ("list_tables", "READ"), ("run_sql", "READ"), ("search_news", "READ")]

# Example questions. The button shows a translated label (ask_analyst.examples.<key>), but the agent always
# receives the ENGLISH question on the right: the offline scripted planner (src/pulse/agents/planner.py)
# finds countries, regions and domains by their English names, so a translated question would not be understood.
EXAMPLES = {
    "mena_events": "Which MENA countries had the most events?",
    "tech_week": "What are the top technology stories this week?",
    "israel_protests": "How many protests happened in Israel per day?",
    "negative_tone": "Which countries have the most negative news tone?",
}


def tool_badges(tools: list[tuple[str, str]]) -> str:
    """One Markdown line: each tool name with a coloured risk badge (green READ, orange WRITE, red EXTERNAL)."""
    return " ".join(f"`{name}` :{ui.RISK_COLORS.get(risk, 'gray')}-badge[{risk}]" for name, risk in tools)


def at_a_glance(live: bool) -> None:
    """Three short answers a first-time visitor needs: what the agent does, what it may touch, what it costs."""
    what, tools, cost = st.columns(3, border=True)
    what.markdown(f"**{t('ask_analyst.glance.what_title')}**  \n{t('ask_analyst.glance.what')}")
    tools.markdown(f"**{t('ask_analyst.glance.tools_title')}**  \n{tool_badges(TOOLS)}")
    tools.caption(t("ask_analyst.glance.tools_note"))
    cost.markdown(f"**{t('ask_analyst.glance.cost_title')}**  \n"
                  + (t("ask_analyst.glance.cost_live") if live else t("ask_analyst.glance.cost_offline")))
    cost.caption(t("ask_analyst.glance.approval"))


# ----------------------------------------------------------------------------- page header
st.title(t("ask_analyst.title"))
ui.lesson(t("ask_analyst.lesson_tag"), t("ask_analyst.lesson"))

live = bool(st.session_state.get("live", False))      # the "Use Claude (live)" toggle in the sidebar
at_a_glance(live)
if lang() != "en":                                     # the scripted planner writes its answers in English
    st.caption(t("ask_analyst.english_note"))

# ----------------------------------------------------------------------------- the question
history: list[dict] = st.session_state.setdefault("chat", [])

st.caption(t("ask_analyst.examples_title"))
cols = st.columns(len(EXAMPLES))
# Draw every button first (a list, not a generator: stopping at the first click would hide the buttons after it).
pressed = [col.button(t(f"ask_analyst.examples.{key}"), key=f"ex-{key}", width="stretch")
           for col, key in zip(cols, EXAMPLES, strict=True)]
clicked_key = next((key for key, was_pressed in zip(EXAMPLES, pressed, strict=True) if was_pressed), None)
typed = st.chat_input(t("ask_analyst.input"))

# What the agent receives (`question`) and what the chat bubble shows (`shown`): the same text when typed,
# the translated label and the English question when an example button was clicked.
if typed:
    question, shown = typed, typed
elif clicked_key:
    question, shown = EXAMPLES[clicked_key], t(f"ask_analyst.examples.{clicked_key}")
else:
    question, shown = "", ""


def user_bubble(shown_text: str, sent: str) -> None:
    """The user's turn. If the label differs from what was sent, say what the agent really received."""
    with st.chat_message("user"):
        st.markdown(ui.md_escape(shown_text))
        if shown_text != sent:
            st.caption(t("ask_analyst.sent_as", q=sent))


for turn in history:                                   # the conversation so far
    user_bubble(turn.get("shown", turn["q"]), turn["q"])
    with st.chat_message("assistant"):
        ui.show_trace(turn["trace"])

if question:
    user_bubble(shown, question)
    with st.chat_message("assistant"):
        with st.spinner(t("ask_analyst.thinking")):
            try:
                trace = local.ask("analyst", question, live)
            except Exception as err:  # noqa: BLE001 - show the problem instead of a stack trace in class
                st.error(t("ask_analyst.error", err=err))
                st.stop()
        ui.show_trace(trace)
    history.append({"q": question, "shown": shown, "trace": trace})

if history and st.button(t("ask_analyst.clear")):
    history.clear()
    st.rerun()
st.caption(t("ask_analyst.no_memory"))
