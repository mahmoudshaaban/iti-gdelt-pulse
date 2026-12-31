"""Chaos lab + Ops: break a file on purpose, watch a contract catch it, let an agent propose the fix, approve it.

Lesson for students (human in the loop): the pipeline-ops agent collects evidence with READ tools, writes a fix
proposal with a WRITE tool (a local file) and must ASK before it re-loads data, because reingest_file is EXTERNAL.
The page parks that request and shows Approve / Decline: nothing external happens until a person decides.
"""
from __future__ import annotations

import streamlit as st

import i18n
import queries
import ui
from i18n import lang, t
from pulse.apps import local
from pulse.ops import chaos
from pulse.pipelines import build as pipeline

# The agent's tools and their risk level, copied from src/pulse/agents/team.py (ops_tools).
TOOLS = [("get_quality_results", "READ"), ("get_ingest_log", "READ"), ("profile_files", "READ"), ("inspect_file", "READ"),
         ("read_runbook", "READ"), ("write_fix_proposal", "WRITE"), ("reingest_file", "EXTERNAL")]

# The task sent to the agent. English on purpose: the offline scripted planner reads English.
TASK = "Data quality checks are failing. Diagnose and fix."


def tool_badges(tools: list[tuple[str, str]]) -> str:
    """One Markdown line: each tool name with a coloured risk badge (green READ, orange WRITE, red EXTERNAL)."""
    return " ".join(f"`{name}` :{ui.RISK_COLORS.get(risk, 'gray')}-badge[{risk}]" for name, risk in tools)


def at_a_glance(live: bool) -> None:
    """Three short answers a first-time visitor needs: what the agent does, what it may touch, where you decide."""
    what, tools, decide = st.columns(3, border=True)
    what.markdown(f"**{t('chaos_ops.glance.what_title')}**  \n{t('chaos_ops.glance.what')}")
    tools.markdown(f"**{t('chaos_ops.glance.tools_title')}**  \n{tool_badges(TOOLS)}")
    decide.markdown(f"**{t('chaos_ops.glance.decide_title')}**  \n{t('chaos_ops.glance.decide')}")
    decide.caption(t("chaos_ops.glance.cost_live") if live else t("chaos_ops.glance.cost_offline"))


def status_line() -> None:
    """Plain-language state of the warehouse: all checks pass, or which ones fail."""
    dq = queries.run("SELECT id, severity, passed FROM meta.dq_results")
    bad = dq[~dq.passed]
    if bad.empty:
        st.success(t("chaos_ops.status.all_pass", n=len(dq)), icon=":material/verified:")
    else:
        ids = ", ".join(f"`{i}`" for i in bad.id)      # check ids are code: shown as they are
        st.error(t("chaos_ops.status.failing", bad=len(bad), total=len(dq), ids=ids), icon=":material/error:")


def fault_label(key: str) -> str:
    """'corrupt_zip: Cut the zip file in half...' in the reader's language (chaos.FAULTS keeps the English text)."""
    return i18n.bidi(f"{key}: {t(f'chaos_ops.faults.{key}')}")


# ----------------------------------------------------------------------------- page header
st.title(t("chaos_ops.title"))
ui.lesson(t("chaos_ops.lesson_tag"), t("chaos_ops.lesson"))

live = bool(st.session_state.get("live", False))      # the "Use Claude (live)" toggle in the sidebar
at_a_glance(live)
if lang() != "en":                                     # the scripted planner writes its answers in English
    st.caption(t("chaos_ops.english_note"))

# ----------------------------------------------------------------------------- step 1: break something
st.subheader(t("chaos_ops.step1"))
st.caption(t("chaos_ops.step1_note"))
status_line()
a, b = st.columns([3, 1])
fault = a.selectbox(t("chaos_ops.fault"), list(chaos.FAULTS), key="chaos_fault", format_func=fault_label)
a.caption(t("chaos_ops.caught_by", check=chaos.FAULTS[fault].split("->")[-1].strip()))   # the check id after '->'
if ui.PUBLIC_DEMO:                                     # shared link: one visitor must not break the data for all
    st.info(t("common.sidebar.public_note"), icon=":material/lock:")
if b.button(t("chaos_ops.inject"), type="primary", width="stretch", disabled=ui.PUBLIC_DEMO):
    with st.spinner(t("chaos_ops.injecting")):
        broken = chaos.inject(fault)
        result = pipeline.build()
    st.session_state.pop("ops", None)                  # an old agent run is about the old state
    failing = ", ".join(e["id"] for e in result["quality"]["errors"] + result["quality"]["warnings"])
    # Keep the message as (key, values) and translate it when drawing, so a language switch also changes it.
    st.session_state["chaos_note"] = ("chaos_ops.msg.broke", {"file": broken, "fault": fault, "failing": failing})
    st.rerun()
if b.button(t("chaos_ops.clear"), width="stretch", disabled=ui.PUBLIC_DEMO):
    with st.spinner(t("chaos_ops.clearing")):
        removed = chaos.clear()
        result = pipeline.build()
    st.session_state.pop("ops", None)
    q = result["quality"]
    st.session_state["chaos_note"] = ("chaos_ops.msg.cleared",
                                      {"removed": removed or t("common.words.none"), "passed": q["passed"], "total": q["total"]})
    st.rerun()
if "chaos_note" in st.session_state:
    key, values = st.session_state["chaos_note"]
    st.info(t(key, **values))

# ----------------------------------------------------------------------------- step 2: the agent diagnoses
st.subheader(t("chaos_ops.step2"))
st.caption(t("chaos_ops.step2_note"))
if st.button(t("chaos_ops.run"), type="primary"):
    with st.spinner(t("chaos_ops.running")):
        # approve returns None = "no answer yet": the harness parks any EXTERNAL request in trace.pending.
        st.session_state["ops"] = local.ask("pipeline-ops", TASK, live, approve=lambda tool, args: None)

trace = st.session_state.get("ops")
if trace:
    with st.container(border=True):
        ui.show_trace(trace)

    # ------------------------------------------------------------------------- step 3: a human decides
    if trace.pending:
        st.subheader(t("chaos_ops.step3"))
        st.caption(t("chaos_ops.step3_note"))
    for req in trace.pending:
        st.warning(t("chaos_ops.approval_needed", tool=req["tool"], input=req["input"]), icon=":material/front_hand:")
        yes, no = st.columns(2)
        if yes.button(t("chaos_ops.approve"), key=f"ok-{req['id']}", type="primary", width="stretch", disabled=ui.PUBLIC_DEMO):
            # Run again, saying yes to exactly THIS request (same tool, same arguments) and no to anything else.
            with st.spinner(t("chaos_ops.approving")):
                st.session_state["ops"] = local.ask("pipeline-ops", TASK, live,
                                                    approve=lambda tool, args, r=req: tool == r["tool"] and args == r["input"])
            st.rerun()
        if no.button(t("chaos_ops.decline"), key=f"no-{req['id']}", width="stretch"):
            st.session_state["ops"] = local.ask("pipeline-ops", TASK, live, approve=lambda tool, args: False)
            st.rerun()
