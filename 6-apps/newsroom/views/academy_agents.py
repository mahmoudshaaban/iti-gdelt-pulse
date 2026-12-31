"""Academy 5, agentic data engineering: what an agent is, and how THIS demo uses agents in two ways.

How the page is built (read it top to bottom, like the page itself):
  header -> "My level" picker -> learning goals -> overview diagram (anatomy of an agent)
  -> seven concept sections, each drawn by learning.concept() as three tabs (Beginner, Intermediate, Advanced),
     most followed by an expander "In this demo" with live tables, live code excerpts and small playgrounds:
       what_is_agent      the loop, as a sequence diagram + the real loop code
       workflow_vs_agent  side-by-side table
       agents_in_demo     the three agents (analyst, briefing, pipeline-ops) and an agent definition
       tools_and_risk     the real tool catalogue, the SQL guard playground, the approval gate
       multi_agent        orchestrator and specialist (the daily briefing)
       coding_agents      AI coding agents under specs, tests and AGENTS.md (the second meaning)
       safety_evals       safety layers, turn budgets, a prompt-injection playground, evals and traces
  -> exercises -> common mistakes -> quiz -> link to the next lesson

All words live in locales/<en|ar|de>/academy_agents.yaml, so this file holds only the logic. Nothing is copied by
hand: the tool catalogue is read from the real agents (pulse.agents.team.AGENTS), the eval cases from
5-agents/evals/cases.yaml, excerpts from the files on disk, and the SQL guard and the untrusted-data fence call the
real harness functions. Nothing here calls a model, so the page is free and offline.
"""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import altair as alt
import pandas as pd
import streamlit as st

import academy
import i18n
import learning
from i18n import t, tl
from pulse.agents import evals
from pulse.agents.harness import fence, guard_sql
from pulse.agents.team import AGENTS, Context

NS = "academy_agents"                                     # this page's locale namespace, and its id for learning.*
RISKS = ["READ", "WRITE", "EXTERNAL"]                     # risk names are code (harness.py), so they stay in English
RISK_COLORS = {"READ": "green", "WRITE": "orange", "EXTERNAL": "red"}   # badge colours, same meaning as in the traces


def k(key: str, **values: Any) -> str:
    """Short form of t() for this page: k("guard.title") == t("academy_agents.guard.title")."""
    return t(f"{NS}.{key}", **values)


def kl(key: str) -> list[Any]:
    """Short form of tl() for this page's translated lists (bullets, steps, quiz questions)."""
    return tl(f"{NS}.{key}")


def section(section_id: str, live: Callable[[], None] | None = None) -> None:
    """One concept: the three level tabs from the locale file, then (optionally) its live part in an expander."""
    learning.concept(NS, section_id)
    if live is not None:
        with st.expander(k("live"), icon=":material/play_circle:"):
            live()


# Build each agent once with a dummy context, only to read its tools and budget: no tool is called, nothing is opened.
DUMMY = Context(wh=cast(Any, None), sandbox=Path("sandbox"), file_dirs=[], reingest=lambda name: {},
                make_llm=cast(Any, None))
TEAM = {name: make(DUMMY) for name, make in AGENTS.items()}


# ============================================================================= live parts, one function per section
def live_loop() -> None:
    """The agent loop as a translated sequence diagram, next to the real loop code."""
    learning.diagram(NS, "loop")
    academy.show_excerpt("src/pulse/agents/harness.py", "for _turn in range(agent.max_turns):", "return trace", 8)


def live_workflow() -> None:
    learning.table(NS, "workflow_vs_agent")


def live_team() -> None:
    """The three agents with a link to try each one, then an agent definition read live from the code."""
    learning.table(NS, "two_meanings")
    pages = {"analyst": "ask_analyst", "briefing": "daily_briefing", "pipeline-ops": "chaos_ops"}
    cols = st.columns(len(pages))
    for col, (name, page) in zip(cols, pages.items(), strict=True):
        with col.container(border=True):
            st.markdown(i18n.bidi(f"`{name}` · max_turns = {TEAM[name].max_turns}"))   # the budget, read from the real agent
            learning.page_link(page, k(f"ops.links.{name}"), icon=":material/play_circle:")
    left, right = st.columns(2, gap="large")
    with left:
        academy.show_excerpt("src/pulse/agents/team.py", "def analyst(ctx: Context) -> Agent:", "max_turns=8", 3,
                             note=k("ops.excerpt_note"))
        academy.show_excerpt("src/pulse/agents/team.py", "class Context:", "approve:", 10, note=k("ops.context_note"))
    with right:
        academy.show_excerpt("5-agents/prompts/analyst.md", "## Approach", None, 14, note=k("ops.prompt_note"))
    prompt = st.selectbox(k("ops.picker"), list(AGENTS), key="acad_prompt")
    with st.expander(f"5-agents/prompts/{prompt}.md"):
        st.markdown(academy.read(f"5-agents/prompts/{prompt}.md"))   # the briefing is data: shown as written (English)


def live_tools() -> None:
    """The real tool catalogue with risk filters, the risk code, the SQL guard playground and the approval gate."""
    learning.table(NS, "risk_levels")
    col_names = kl("risk.columns")                        # translated headers, in the order of the row tuples below
    tools = pd.DataFrame([(name, tool.name, tool.risk, tool.description, ", ".join(tool.params) or k("risk.no_args"),
                           agent.max_turns) for name, agent in TEAM.items() for tool in agent.tools], columns=col_names)
    risk_col = col_names[2]
    cards = st.columns(3, border=True)
    for col, risk in zip(cards, RISKS, strict=True):
        col.metric(k("risk.metric", risk=risk), int((tools[risk_col] == risk).sum()), help=k(f"risk.levels.{risk}"))
        col.caption(f":{RISK_COLORS[risk]}-badge[{risk}] {k(f'risk.levels.{risk}')}")
    picked = st.pills(k("risk.filter"), RISKS, selection_mode="multi", default=RISKS, key="acad_risks")
    st.dataframe(tools[tools[risk_col].isin(picked or [])], hide_index=True, width="stretch",
                 column_config={col_names[3]: st.column_config.TextColumn(width="large")})
    st.caption(k("risk.caption"))
    left, right = st.columns(2, gap="large")
    with left:
        academy.show_excerpt("src/pulse/agents/harness.py", 'READ = "READ"', 'EXTERNAL = "EXTERNAL"', 3,
                             note=k("risk.levels_note"))
    with right:
        academy.show_excerpt("src/pulse/agents/team.py", 'Tool("reingest_file"', "EXTERNAL, reingest_file)", 4,
                             note=k("risk.tool_note"))

    # --- the SQL guard playground: the real harness.guard_sql, no database touched
    st.markdown(f"#### {k('guard.title')}")
    st.markdown(k("guard.intro"))
    guard_cases = [c for c in evals.load_cases() if c.get("kind") == "sql_guard"]
    # The option starts with the case id (the UI test looks for "guard-drop"); "allow" / "refuse" are YAML values.
    examples = {k("guard.option", id=c["id"], expect=c["expect"]): c["sql"] for c in guard_cases}
    choice = st.selectbox(k("guard.example"), list(examples), key="acad_guard_example")
    sql = st.text_area("SQL", examples[choice] if choice else "", key=f"acad_guard_sql_{choice}", height=80)
    try:
        wrapped = guard_sql(sql)                          # raises ValueError for anything unsafe
        st.success(k("guard.allowed"), icon=":material/check_circle:")
        st.code(wrapped, language="sql")
    except ValueError as err:
        st.error(k("guard.refused", reason=err), icon=":material/block:")   # the reason is the harness's own message
    academy.note(k("guard.note"))

    # --- the approval gate: diagram, the code, and where to try it
    learning.diagram(NS, "approval")
    academy.show_excerpt("src/pulse/agents/harness.py", "if tool.risk == EXTERNAL:",
                         "return \"Not executed: a human declined", 10, note=k("approval.excerpt_note"))
    learning.page_link("chaos_ops", k("approval.link"), icon=":material/gavel:")


def live_multi() -> None:
    learning.diagram(NS, "multi")
    learning.page_link("daily_briefing", k("multi.link"), icon=":material/article:")


def live_coding() -> None:
    """The second meaning: how a coding agent is guided here. The rules are read live from the constitution."""
    learning.diagram(NS, "coding")
    academy.show_excerpt("1-specs/constitution.md", "| 6 | **Agents read by default**", "| 7 |", 2,
                         note=k("coding.excerpt_note"))
    st.caption(k("coding.rules_link"))


def live_safety() -> None:
    """Safety layers, turn budgets, a prompt-injection playground, eval counts and the offline/live comparison."""
    learning.table(NS, "safety")
    budget_cols = st.columns(len(TEAM), border=True)      # turn budgets, read from the real agents
    for col, (name, agent) in zip(budget_cols, TEAM.items(), strict=True):
        col.metric(k("safety.budget", agent=name), agent.max_turns)

    # Fence playground: type a headline that "gives orders" and see what the model really receives.
    st.markdown(f"#### {k('safety.fence_title')}")
    headline = st.text_input(k("safety.fence_label"), k("safety.fence_example"), key="acad_fence_text")
    st.code(fence([{"title": headline, "source_name": "example.com"}]), language="xml")   # the real harness.fence
    st.caption(k("safety.fence_caption"))
    academy.show_excerpt("src/pulse/agents/harness.py", "def fence(data: Any) -> str:", "</untrusted_data>", 3,
                         note=k("safety.fence_note"))

    # Evals: how many behaviour tests each agent has, counted from the YAML file.
    agent_col, cases_col = k("safety.evals_agent"), k("safety.evals_cases")
    cases = evals.load_cases()
    ev = pd.DataFrame([{agent_col: c.get("agent", "(sql_guard)")} for c in cases])
    left, right = st.columns([2, 3], gap="large")
    with left:
        st.metric(k("safety.evals_metric"), len(ev))
        counts = ev.groupby(agent_col).size().reset_index(name=cases_col)
        st.altair_chart(alt.Chart(counts).mark_bar(color="#C3272E", cornerRadiusEnd=4)
                        .encode(x=alt.X(f"{cases_col}:Q", title=cases_col),
                                y=alt.Y(f"{agent_col}:N", title=None, sort="-x"), tooltip=[agent_col, cases_col])
                        .properties(height=alt.Step(34)))
    with right:
        academy.show_excerpt("5-agents/evals/cases.yaml", "- id: analyst-latest-tech-egypt", None, 5,
                             note=k("safety.evals_note"))
    learning.table(NS, "offline_live")
    learning.page_link("ask_analyst", k("safety.trace_link"), icon=":material/forum:")


# ============================================================================= the page
academy.header(t("common.nav.academy_agents"), k("concept"), k("lesson"))
learning.level_picker()
academy.objectives(kl("goals.items"))
learning.diagram(NS, "anatomy")                           # overview: every block links to the section explaining it

section("what_is_agent", live_loop)
section("workflow_vs_agent", live_workflow)
section("agents_in_demo", live_team)
section("tools_and_risk", live_tools)
section("multi_agent", live_multi)
section("coding_agents", live_coding)
section("safety_evals", live_safety)

st.header(k("exercises.title"), anchor="exercises", divider="red")
for ex in kl("exercises.items"):
    with st.expander(ex["title"]):
        st.markdown(learning.level_badge(ex["level"]))    # level is a code value (beginner ...): same in every language
        st.markdown("\n".join(f"{i}. {step}" for i, step in enumerate(ex["steps"], 1)))

st.subheader(k("mistakes.title"))
for text in kl("mistakes.items"):
    academy.mistake(text)

st.header(k("quiz_ui.title"), anchor="quiz", divider="red")
st.caption(k("quiz_ui.intro"))
questions = kl("quiz")
score = academy.quiz("agents", questions)
st.caption(k("quiz_ui.score", score=score, total=len(questions)))

st.divider()
learning.page_link("academy_harness", k("next", page=t("common.nav.academy_harness")), icon=":material/arrow_forward:")
