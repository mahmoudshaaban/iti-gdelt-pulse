"""Ask the analyst: a chat with a read-only agent. Every answer shows the tools it called, the SQL and the sources."""
from __future__ import annotations

import streamlit as st

import ui
from pulse.apps import local

st.title("Ask the analyst")
ui.lesson("Agentic AI", "An agent is a model in a loop with tools. The analyst may only READ: look up the ontology, list "
          "tables, run a guarded SELECT on gold. Open the trace under each answer to see every step.")

live = bool(st.session_state.get("live", False))
st.caption("Mode: **live, Claude** (costs money per question)" if live else "Mode: **offline, scripted planner** (free)")

EXAMPLES = [
    "Which MENA countries had the most events?",
    "What are the top technology stories this week?",
    "How many protests happened in Israel per day?",
    "Which countries have the most negative news tone?",
]
history: list[dict] = st.session_state.setdefault("chat", [])

cols = st.columns(len(EXAMPLES))
clicked = next((q for col, q in zip(cols, EXAMPLES, strict=True) if col.button(q, key=f"ex-{q}", width="stretch")), None)
typed = st.chat_input("Ask about the news data, e.g. 'economy news in Saudi Arabia'")
question = typed or clicked

for turn in history:                                     # the conversation so far
    with st.chat_message("user"):
        st.markdown(ui.md_escape(turn["q"]))
    with st.chat_message("assistant"):
        ui.show_trace(turn["trace"])

if question:
    with st.chat_message("user"):
        st.markdown(ui.md_escape(question))
    with st.chat_message("assistant"):
        with st.spinner("Thinking with tools..."):
            try:
                trace = local.ask("analyst", question, live)
            except Exception as err:  # noqa: BLE001 - show the problem instead of a stack trace in class
                st.error(f"The analyst could not run: {err}")
                st.stop()
        ui.show_trace(trace)
    history.append({"q": question, "trace": trace})

if history and st.button("Clear conversation"):
    history.clear()
    st.rerun()
st.caption("Each question runs on its own: the analyst does not remember earlier turns (a deliberate, simple design).")
