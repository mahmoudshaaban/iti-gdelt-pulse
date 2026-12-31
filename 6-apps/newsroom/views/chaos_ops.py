"""Chaos lab + Ops: break a file on purpose, watch a contract catch it, let an agent propose the fix, approve it."""
from __future__ import annotations

import streamlit as st

import queries
import ui
from pulse.apps import local
from pulse.ops import chaos
from pulse.pipelines import build as pipeline

st.title("Chaos lab + Ops")
ui.lesson("Human in the loop", "The pipeline-ops agent collects evidence (READ), writes a fix proposal (WRITE) and asks "
          "before it re-loads data (EXTERNAL). Nothing external happens until a person presses Approve.")

live = bool(st.session_state.get("live", False))
TASK = "Data quality checks are failing. Diagnose and fix."


def status_line() -> None:
    dq = queries.run("SELECT id, severity, passed FROM meta.dq_results")
    bad = dq[~dq.passed]
    if bad.empty:
        st.success(f"All {len(dq)} contract checks pass.", icon=":material/verified:")
    else:
        st.error(f"{len(bad)} of {len(dq)} checks failing: " + ", ".join(f"`{i}`" for i in bad.id), icon=":material/error:")


# ----------------------------------------------------------------------------- step 1: break something
st.subheader("1. Break a file")
status_line()
a, b = st.columns([3, 1])
fault = a.selectbox("Fault to inject", list(chaos.FAULTS), key="chaos_fault",
                    format_func=lambda k: f"{k}: {chaos.FAULTS[k].split('->')[0].strip()}")
a.caption("Caught by: " + chaos.FAULTS[fault].split("->")[-1].strip())
if ui.PUBLIC_DEMO:                                       # shared link: one visitor must not break the data for all
    st.info(ui.PUBLIC_NOTE, icon=":material/lock:")
if b.button("Inject fault + rebuild", type="primary", width="stretch", disabled=ui.PUBLIC_DEMO):
    with st.spinner("Breaking a file, then rebuilding..."):
        broken = chaos.inject(fault)
        result = pipeline.build()
    st.session_state.pop("ops", None)                   # an old agent run is about the old state
    failing = [e["id"] for e in result["quality"]["errors"] + result["quality"]["warnings"]]
    st.session_state["chaos_msg"] = f"Broke `{broken}` with `{fault}`. The build did not crash; failing now: {failing}"
    st.rerun()
if b.button("Clear all faults", width="stretch", disabled=ui.PUBLIC_DEMO):
    with st.spinner("Removing broken copies, then rebuilding..."):
        removed = chaos.clear()
        result = pipeline.build()
    st.session_state.pop("ops", None)
    q = result["quality"]
    st.session_state["chaos_msg"] = f"Removed {removed or 'nothing'}; {q['passed']}/{q['total']} checks pass."
    st.rerun()
if "chaos_msg" in st.session_state:
    st.info(st.session_state["chaos_msg"])

# ----------------------------------------------------------------------------- step 2: the agent diagnoses
st.subheader("2. Let the pipeline-ops agent diagnose")
st.caption("approve=None means: if the agent asks for an EXTERNAL action, park the request and show it here.")
if st.button("Run pipeline-ops agent", type="primary"):
    with st.spinner("Collecting evidence..."):
        st.session_state["ops"] = local.ask("pipeline-ops", TASK, live, approve=lambda tool, args: None)

trace = st.session_state.get("ops")
if trace:
    with st.container(border=True):
        ui.show_trace(trace)

    # ------------------------------------------------------------------------- step 3: a human decides
    if trace.pending:
        st.subheader("3. Your decision")
    for req in trace.pending:
        st.warning(f"Approval needed: `{req['tool']}` with `{req['input']}`", icon=":material/front_hand:")
        yes, no = st.columns(2)
        if yes.button("Approve", key=f"ok-{req['id']}", type="primary", width="stretch", disabled=ui.PUBLIC_DEMO):
            # Run again, saying yes to exactly THIS request (same tool, same arguments) and no to anything else.
            with st.spinner("Re-loading the clean file and re-checking..."):
                st.session_state["ops"] = local.ask("pipeline-ops", TASK, live,
                                                    approve=lambda tool, args, r=req: tool == r["tool"] and args == r["input"])
            st.rerun()
        if no.button("Decline", key=f"no-{req['id']}", width="stretch"):
            st.session_state["ops"] = local.ask("pipeline-ops", TASK, live, approve=lambda tool, args: False)
            st.rerun()
