"""Wire the agents to the local DuckDB demo. Used by run.py (terminal), app.py (Streamlit UI) and the evals."""
from __future__ import annotations

import contextlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pulse.agents.harness import LLM, Trace, run_agent
from pulse.agents.planner import ScriptedLLM
from pulse.agents.team import AGENTS, Context
from pulse.core.config import FAULTS_DIR, ONLINE_DIR, SAMPLE_DIR, SANDBOX, WAREHOUSE
from pulse.core.warehouse import DuckDBWarehouse
from pulse.pipelines import build as pipeline


def make_llm_factory(live: bool) -> Callable[[str], LLM]:
    """Offline: the scripted planner. Live: Claude for every agent (sub-agents included)."""
    if live:
        from pulse.agents.llm import ClaudeLLM

        return lambda agent_name: ClaudeLLM()
    return lambda agent_name: ScriptedLLM(agent_name)


def ensure_warehouse(db_path: Path | None = None) -> None:
    """First run: build the warehouse from the committed sample (a few seconds)."""
    db = db_path or WAREHOUSE
    if not db.exists():
        pipeline.build(db)


def ask(agent_name: str, task: str, live: bool = False,
        approve: Callable[[str, dict[str, Any]], bool | None] = lambda tool, args: False,
        db_path: Path | None = None, sandbox: Path | None = None) -> Trace:
    """Run one agent once and return its Trace (answer, steps, sql, citations, sources, pending).

    approve(tool, args) answers EXTERNAL tool calls: True = run, False = refuse (the default), None = park
    it in trace.pending so a UI can show an Approve button. db_path and sandbox are for tests and evals.
    The connection agents get is READ-ONLY; only an approved reingest opens a writer.
    """
    db = db_path or WAREHOUSE
    ensure_warehouse(db)
    wh = DuckDBWarehouse(db, read_only=True)
    make_llm = make_llm_factory(live)

    def reingest(file_name: str) -> dict[str, Any]:
        wh.con.close()                                   # DuckDB allows one writer: close our reader first
        return pipeline.reingest(file_name, db_path=db)

    ctx = Context(wh=wh, sandbox=sandbox or SANDBOX, file_dirs=[FAULTS_DIR, ONLINE_DIR, SAMPLE_DIR],
                  reingest=reingest, make_llm=make_llm, approve=approve)
    try:
        return run_agent(AGENTS[agent_name](ctx), task, make_llm(agent_name), approve)
    finally:
        with contextlib.suppress(Exception):             # already closed by reingest
            wh.con.close()
