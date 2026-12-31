"""Ask the analyst: chat with a read-only agent. Every answer shows the tools it called, the SQL and the sources.

Lesson for students: an agent is a model in a loop with tools. This agent may only READ (look up the ontology,
list tables, run a guarded SELECT, search headlines). With no WRITE or EXTERNAL tool there is nothing for a human
to approve: the worst it can do is answer badly, and the trace under each answer lets you check every step.
"""
from __future__ import annotations

import html
import json
from typing import Any

import streamlit as st

import charts
import queries
import ui
from i18n import lang, t
from pulse.agents import evals, team
from pulse.apps import local
from pulse.core.config import WAREHOUSE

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


# ----------------------------------------------------------------------------- context inspector
# Context engineering: what the model READS on every turn, layer by layer. The layers are rebuilt from what the harness
# already has: the briefing (5-agents/prompts/analyst.md), the tool list (team.analyst_tools) and the trace of the run.
# "Stable" layers are the same for every question, so the API can cache them; "dynamic" layers change every run.
# Order = the order Claude reads a request in: tools, then the system prompt, then the conversation.
POLICY_HEADING = "## When data is missing"       # the briefing from here on is policy (what to refuse, how to stay safe)
LAYER_COLORS = {"tools": charts.PALETTE[1], "identity": charts.PALETTE[5], "policy": charts.PALETTE[2],
                "task": charts.PALETTE[3], "ontology": charts.PALETTE[4], "calls": charts.PALETTE[7],
                "results": charts.PALETTE[0]}


def tokens(text: str) -> int:
    """Estimated tokens: about 4 characters per token in English text (the same estimate as the cost card)."""
    return max(1, len(text) // 4)


def context_layers(question: str, trace: Any) -> list[dict[str, Any]]:
    """The context of one analyst run as layers: key, text, stable or not. In the order the model reads them."""
    briefing = team.load_prompt("analyst")
    identity, _, policy = briefing.partition(POLICY_HEADING)
    # The tool schemas need no warehouse: the functions are not called here, only described.
    schemas = json.dumps([tool.schema() for tool in team.analyst_tools(None)], indent=1)  # type: ignore[arg-type]
    tool_steps = [s for s in trace.steps if s.get("kind") == "tool"]
    ontology = "\n".join(s.get("output", "") for s in tool_steps if s.get("name") == "lookup_ontology")
    results = "\n".join(s.get("output", "") for s in tool_steps if s.get("name") != "lookup_ontology")
    calls = "\n".join(f"{s.get('name')}({json.dumps(s.get('input', {}), ensure_ascii=False)})" for s in tool_steps)
    layers = [("tools", schemas, True), ("identity", identity, True), ("policy", POLICY_HEADING + policy, True),
              ("task", question, False), ("ontology", ontology, False), ("calls", calls, False),
              ("results", results, False)]
    return [{"key": key, "text": text, "stable": stable, "tokens": tokens(text)} for key, text, stable in layers if text]


def layer_tooltip(layer: dict[str, Any]) -> str:
    """Hover text: layer name, tokens, stable or dynamic, and the first lines of the text (escaped, read left to right)."""
    preview = html.escape(" ".join(layer["text"].split())[:300]).replace("{", "&#123;").replace("}", "&#125;")
    name = t(f"ask_analyst.context.layers.{layer['key']}")
    kind = t("ask_analyst.context.stable" if layer["stable"] else "ask_analyst.context.dynamic")
    count = t("ask_analyst.context.tokens", n=f"{layer['tokens']:,}")
    return (f"<b>{html.escape(name)}</b><br/>{html.escape(count)} · {html.escape(kind)}"
            f"<br/><span dir='ltr' style='opacity:.8;font-size:12px'>{preview}…</span>")


def context_chart(layers: list[dict[str, Any]]) -> dict[str, Any]:
    """One horizontal bar stacked from left to right in reading order, with a line where the cacheable prefix ends."""
    stable_total = sum(x["tokens"] for x in layers if x["stable"])
    series = []
    for layer in layers:
        series.append({
            "type": "bar", "stack": "context", "name": t(f"ask_analyst.context.layers.{layer['key']}"),
            "barWidth": 46, "itemStyle": {"color": LAYER_COLORS[layer["key"]],
                                          "opacity": 1 if layer["stable"] else 0.85,
                                          "borderColor": "transparent" if layer["stable"] else "#ffffff",
                                          "borderType": "dashed", "borderWidth": 0 if layer["stable"] else 1},
            "data": [{"value": layer["tokens"], "tooltip": {"formatter": layer_tooltip(layer)}}],
        })
    series[0]["markLine"] = {"symbol": "none", "silent": True, "lineStyle": {"type": "dashed", "width": 2},
                             "label": {"formatter": t("ask_analyst.context.cache_line"), "position": "end"},
                             "data": [{"xAxis": stable_total}]}
    return charts.base(
        tooltip={**charts.base()["tooltip"], "trigger": "item"},
        legend={"bottom": 0, "type": "scroll"},
        grid={"left": 10, "right": 30, "top": 34, "bottom": 40, "containLabel": True},
        xAxis={"type": "value", "name": t("ask_analyst.context.axis"), "nameLocation": "middle", "nameGap": 24},
        yAxis={"type": "category", "data": [""], "axisTick": {"show": False}},
        series=series)


def context_inspector(question: str, trace: Any) -> None:
    """The expander under the conversation: the last run's context as layers, and why their order matters."""
    with st.expander(t("ask_analyst.context.title"), icon=":material/stacks:"):
        st.caption(t("ask_analyst.context.lead"))
        layers = context_layers(question, trace)
        stable = sum(x["tokens"] for x in layers if x["stable"])
        dynamic = sum(x["tokens"] for x in layers if not x["stable"])
        a, b, c = st.columns(3)
        a.metric(t("ask_analyst.context.stable_total"), f"{stable:,}")
        b.metric(t("ask_analyst.context.dynamic_total"), f"{dynamic:,}")
        # On a cache hit the stable prefix costs about 10% of the normal input price: what one turn would save.
        saving = round(100 * 0.9 * stable / max(stable + dynamic, 1))
        c.metric(t("ask_analyst.context.saving"), f"{saving}%")
        charts.show(context_chart(layers), key="context-inspector", height=190, clickable=False)
        st.markdown(t("ask_analyst.context.why_order"))
        st.caption(t("ask_analyst.context.note"))


# ----------------------------------------------------------------------------- execution accuracy (mini BIRD)
def accuracy_panel(live: bool) -> None:
    """Run the verified queries (5-agents/evals/verified_queries.yaml) against the analyst and show the score."""
    with st.expander(t("ask_analyst.accuracy.title"), icon=":material/fact_check:"):
        st.markdown(t("ask_analyst.accuracy.lead"))
        if live:                                  # the eval asks ten questions: never spend money without being asked
            st.info(t("ask_analyst.accuracy.offline_only"))
            return
        if st.button(t("ask_analyst.accuracy.run"), icon=":material/play_arrow:"):
            rows = []
            with st.spinner(t("ask_analyst.thinking")):
                local.ensure_warehouse()
                for case in evals.load_verified():
                    trace = local.ask("analyst", case["task"])             # offline planner, read-only warehouse
                    fails = evals.grade_execution(case, trace, WAREHOUSE)
                    rows.append({"id": case["id"], "question": case["question"], "domain": case["domain"],
                                 "ok": not fails, "detail": "; ".join(fails)})
            st.session_state["exec_accuracy"] = rows
        rows = st.session_state.get("exec_accuracy")
        if rows:
            passed = sum(r["ok"] for r in rows)
            st.metric(t("ask_analyst.accuracy.score"), f"{passed}/{len(rows)} = {100 * passed // len(rows)}%")
            st.dataframe(rows, hide_index=True, width="stretch", column_config={
                "id": None,
                "question": st.column_config.TextColumn(t("ask_analyst.accuracy.col_question")),
                "domain": st.column_config.TextColumn(t("ask_analyst.accuracy.col_domain")),
                "ok": st.column_config.CheckboxColumn(t("ask_analyst.accuracy.col_ok")),
                "detail": st.column_config.TextColumn(t("ask_analyst.accuracy.col_detail"))})
        st.caption(t("ask_analyst.accuracy.note"))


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
                trace = local.ask("analyst", question, live, edition=queries.edition().name)
            except Exception as err:  # noqa: BLE001 - show the problem instead of a stack trace in class
                st.error(t("ask_analyst.error", err=err))
                st.stop()
        ui.show_trace(trace)
    history.append({"q": question, "shown": shown, "trace": trace})

if history:                                            # what the model read in the last run
    context_inspector(history[-1]["q"], history[-1]["trace"])
accuracy_panel(live)

if history and st.button(t("ask_analyst.clear")):
    history.clear()
    st.rerun()
st.caption(t("ask_analyst.no_memory"))
