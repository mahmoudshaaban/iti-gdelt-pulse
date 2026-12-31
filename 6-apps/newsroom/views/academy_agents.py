"""Academy 5, agentic data engineering: the agent loop, risk-labelled tools, the SQL guard, approvals, traces and evals.

The tool catalogue is read from the real agents (pulse.agents.team.AGENTS), the eval counts from 5-agents/evals/cases.yaml,
and the SQL guard playground calls the real harness.guard_sql. Nothing here calls a model, so it is free and offline.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, cast

import altair as alt
import pandas as pd
import streamlit as st

import academy
import ui
from pulse.agents import evals
from pulse.agents.harness import guard_sql
from pulse.agents.team import AGENTS, Context

academy.header("Agentic data engineering", "Agentic AI",
               "An agent is a model + a briefing + tools, in a loop. The harness around it decides what is allowed.")

# ----------------------------------------------------------------------------- the loop
st.subheader("The agent loop")
left, right = st.columns([3, 2], gap="large")
with left:
    ui.mermaid("""sequenceDiagram
  autonumber
  actor U as User
  participant H as Harness (run_agent)
  participant M as Model (Claude or offline planner)
  participant T as Tools
  participant P as Human approver
  U->>H: question
  loop until final answer or turn budget
    H->>M: briefing + history + tool list
    M-->>H: tool calls (or final text)
    alt READ or WRITE tool
      H->>T: run (SQL guard, sandbox only)
      T-->>H: result, fenced as untrusted data
    else EXTERNAL tool
      H->>P: approve?
      P-->>H: yes / no / later
    end
  end
  H-->>U: answer + SQL + sources + trace""", height=560)
with right:
    st.markdown("1. The harness sends the conversation and the tool list to the model.\n"
                "2. The model answers with text (done) or asks for tool calls.\n"
                "3. The harness checks each call (risk, SQL guard, approval), runs it, appends the result.\n"
                "4. Repeat until a final answer or the **turn budget** ends the run.")
    academy.why("The model never touches the database. It can only ask; deterministic code decides.")
    academy.show_excerpt("src/pulse/agents/harness.py", "for _turn in range(agent.max_turns):", "return trace", 8)

# ----------------------------------------------------------------------------- tools and risk
st.subheader("Tools declare their risk")
# Build each agent with a dummy context just to read its tool list: no tool is called, nothing is opened.
dummy = Context(wh=cast(Any, None), sandbox=Path("sandbox"), file_dirs=[], reingest=lambda name: {},
                make_llm=cast(Any, None))
agents = {name: make(dummy) for name, make in AGENTS.items()}
tools = pd.DataFrame([{"agent": name, "tool": t.name, "risk": t.risk, "description": t.description,
                       "arguments": ", ".join(t.params) or "(none)", "max turns": a.max_turns}
                      for name, a in agents.items() for t in a.tools])
c1, c2, c3 = st.columns(3, border=True)
for col, risk, meaning in [(c1, "READ", "no side effects, runs automatically"),
                           (c2, "WRITE", "only inside sandbox/, reversible"),
                           (c3, "EXTERNAL", "changes the real system, waits for a human")]:
    col.metric(f"{risk} tools", int((tools.risk == risk).sum()), help=meaning)
    col.caption(f":{ui.RISK_COLORS[risk]}-badge[{risk}] {meaning}")
risks = st.pills("Show risk levels", ["READ", "WRITE", "EXTERNAL"], selection_mode="multi",
                 default=["READ", "WRITE", "EXTERNAL"], key="acad_risks")
st.dataframe(tools[tools.risk.isin(risks or [])], hide_index=True, width="stretch",
             column_config={"description": st.column_config.TextColumn(width="large")})
st.caption("Read from pulse.agents.team.AGENTS. Tool descriptions are prompts: they say what a tool does AND when to use it.")
academy.mistake("Giving every agent every tool. The analyst has no WRITE or EXTERNAL tool at all, so a prompt "
                "injection inside a news headline cannot make it change anything (least privilege).")

# ----------------------------------------------------------------------------- SQL guard playground
st.subheader("Try the SQL guard")
st.markdown("`run_sql` accepts **one** read-only `SELECT` on `gold.*` and caps the rows. Pick an example from the "
            "eval cases or write your own query. This calls the real `harness.guard_sql`; no database is touched.")
cases = evals.load_cases()
guard_cases = [c for c in cases if c.get("kind") == "sql_guard"]
examples = {f"{c['id']} (expect {c['expect']})": c["sql"] for c in guard_cases}
choice = st.selectbox("Example", list(examples), key="acad_guard_example")
sql = st.text_area("SQL", examples[choice] if choice else "", key=f"acad_guard_sql_{choice}", height=80)
try:
    wrapped = guard_sql(sql)
    st.success("Allowed. The harness runs this instead (row cap added):", icon=":material/check_circle:")
    st.code(wrapped, language="sql")
except ValueError as err:
    st.error(f"Refused: {err}. The model gets this as an error result and can fix its query.", icon=":material/block:")
academy.note("Defence in depth: even if the guard missed a case, the DuckDB connection agents get is read-only.")

# ----------------------------------------------------------------------------- approval gate
st.subheader("The human approval gate")
left, right = st.columns([2, 3], gap="large")
with left:
    ui.mermaid("""flowchart TB
  C[tool call] --> R{risk?}
  R -->|READ / WRITE| RUN[run it]
  R -->|EXTERNAL| A{"approve(tool, args)"}
  A -->|True| RUN
  A -->|False, the default| NO[declined: explain instead]
  A -->|None| PEND[pending: UI shows Approve]""", height=380, source=False)
with right:
    academy.show_excerpt("src/pulse/agents/harness.py", "if tool.risk == EXTERNAL:",
                         "return \"Not executed: a human declined", 10)
    st.page_link("views/chaos_ops.py", label="See it live: Chaos lab + Ops (Approve / Decline)", icon=":material/gavel:")

# ----------------------------------------------------------------------------- multi-agent
st.subheader("Multi-agent: a supervisor and a worker")
left, right = st.columns([3, 2], gap="large")
with left:
    ui.mermaid("""flowchart LR
  B[briefing supervisor] -->|get_data_window| W[(gold: data window)]
  B -->|ask_analyst: one self-contained question| A1[analyst run 1]
  B -->|ask_analyst| A2[analyst run 2]
  B -->|ask_analyst| A3[analyst run ...]
  A1 & A2 & A3 -->|answer + sources| B
  B -->|save_briefing, WRITE| S[sandbox/briefing-date.md]""", height=300, source=False)
with right:
    st.markdown("The briefing agent **cannot query**: it delegates. Each analyst run is fresh and sees only its "
                "question, so every question must stand alone (name the region and the domain).")
    st.page_link("views/daily_briefing.py", label="Run the Daily briefing (offline, free)", icon=":material/article:")

# ----------------------------------------------------------------------------- evals, traces, offline vs live
st.subheader("Evals: test behaviour like code")
ev = pd.DataFrame([{"id": c["id"], "kind": c.get("kind", "agent"), "agent": c.get("agent", "(guard)")} for c in cases])
left, right = st.columns([2, 3], gap="large")
with left:
    st.metric("Eval cases in 5-agents/evals/cases.yaml", len(ev))
    st.altair_chart(alt.Chart(ev.groupby("agent").size().reset_index(name="cases")).mark_bar(color="#C3272E", cornerRadiusEnd=4)
                    .encode(x=alt.X("cases:Q", title="Cases"), y=alt.Y("agent:N", title=None, sort="-x"),
                            tooltip=["agent", "cases"]).properties(height=alt.Step(34)))
with right:
    st.markdown("Unit tests check functions; **evals check behaviour**: did the agent call the right tools, avoid "
                "forbidden ones, cite sources, wait for approval? Offline the scripted planner plays the model, so "
                "they run free in CI (`python run.py evals`).")
    academy.show_excerpt("5-agents/evals/cases.yaml", "- id: analyst-latest-tech-egypt", None, 5)

st.subheader("Traces, offline and live")
st.dataframe(pd.DataFrame([
    ("Who plans", "a scripted planner (src/pulse/agents/planner.py), not AI", "Claude chooses the tools"),
    ("Cost", "free", "paid per question"),
    ("Repeatable", "the same every time: good for class and CI", "can differ between runs"),
    ("Safety", "same harness, guard and approvals", "same harness, guard and approvals"),
], columns=["", "Offline (default)", "Live (--live, laptop only)"]), hide_index=True, width="stretch")
st.markdown("Every run returns a **trace**: each model decision, each tool call with its risk and status, the SQL and "
            "the sources. The app shows it under every answer, so nothing is hidden.")
st.page_link("views/ask_analyst.py", label="Ask the analyst and open its trace", icon=":material/forum:")
prompt = st.selectbox("Prompts are files: read an agent's briefing", list(AGENTS), key="acad_prompt")
with st.expander(f"5-agents/prompts/{prompt}.md"):
    st.markdown(academy.read(f"5-agents/prompts/{prompt}.md"))
