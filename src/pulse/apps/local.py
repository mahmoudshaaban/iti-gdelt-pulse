"""Wire the agents to the local DuckDB demo. Used by run.py (terminal), app.py (Streamlit UI) and the evals."""
from __future__ import annotations

import contextlib
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pulse.agents.harness import LLM, Trace, run_agent
from pulse.agents.planner import ScriptedLLM
from pulse.agents.team import AGENTS, Context
from pulse.core import editions
from pulse.core.config import FAULTS_DIR, ONLINE_DIR, SANDBOX, WAREHOUSE
from pulse.core.warehouse import DuckDBWarehouse
from pulse.pipelines import build as pipeline


def make_llm_factory(live: bool) -> Callable[[str], LLM]:
    """Offline: the scripted planner. Live: Claude for every agent (sub-agents included)."""
    if live:
        from pulse.agents.llm import ClaudeLLM

        return lambda agent_name: ClaudeLLM()
    return lambda agent_name: ScriptedLLM(agent_name)


_READY: set[Path] = set()                              # warehouses already brought up to date by this process
_BUILD_LOCK = threading.Lock()


def ensure_warehouse(db_path: Path | None = None) -> None:
    """Bring the warehouse up to date once per process (the first page view), then do nothing.

    Not only "build if missing": after a `git pull` (or a redeploy) the old warehouse file is still there, but the
    sample, the SQL or the contracts may have changed. build() is idempotent, so running it once is cheap (about a
    second when nothing changed) and safe: new files are loaded, a replaced sample starts from scratch, new tables
    are created and every check runs again.
    """
    db = db_path or WAREHOUSE
    if db in _READY:
        return
    with _BUILD_LOCK:                                  # two first visitors at once: one builds, the other waits
        if db not in _READY:
            pipeline.build(db)
            _READY.add(db)


_REFRESH_LOCK = threading.Lock()
REFRESH_EVERY_S = 10 * 60                              # GDELT publishes every 15 minutes: no point asking more often


def refresh_latest(slots: int = 4, db_path: Path | None = None) -> dict[str, Any]:
    """'Get latest news': download the newest GDELT slots (both feeds, whole world) into data/online/ and rebuild.

    Free and safe to press often: at most one refresh every 10 minutes, one at a time (DuckDB has one writer).
    """
    from pulse.core.gdelt import recent_timestamps
    from pulse.pipelines.fetch import download_slot

    marker = ONLINE_DIR / ".last_refresh"
    if marker.exists() and time.time() - marker.stat().st_mtime < REFRESH_EVERY_S:
        return {"ok": False, "reason": "refreshed less than 10 minutes ago; GDELT publishes every 15 minutes"}
    if not _REFRESH_LOCK.acquire(blocking=False):
        return {"ok": False, "reason": "another refresh is running"}
    try:
        got = [p.name for ts in recent_timestamps(slots) for p in download_slot(ts, ONLINE_DIR)]
        ONLINE_DIR.mkdir(parents=True, exist_ok=True)
        marker.touch()
        result = pipeline.build(db_path or WAREHOUSE)
        return {"ok": True, "files": got, "rows": result["rows"]}
    except OSError as err:                              # no internet, GDELT down: the committed data stays usable
        return {"ok": False, "reason": f"could not reach GDELT ({err.__class__.__name__})"}
    finally:
        _REFRESH_LOCK.release()


def ask(agent_name: str, task: str, live: bool = False,
        approve: Callable[[str, dict[str, Any]], bool | None] = lambda tool, args: False,
        db_path: Path | None = None, sandbox: Path | None = None, edition: str = "world") -> Trace:
    """Run one agent once and return its Trace (answer, steps, sql, citations, sources, pending).

    approve(tool, args) answers EXTERNAL tool calls: True = run, False = refuse (the default), None = park
    it in trace.pending so a UI can show an Approve button. db_path and sandbox are for tests and evals.
    edition keeps search_news and the briefing's data window on that edition's articles (3-semantics/editions.yaml).
    The app passes its own; the terminal and the evals use "world", the sample their cases were written for.
    The connection agents get is READ-ONLY; only an approved reingest opens a writer.
    """
    db = db_path or WAREHOUSE
    ensure_warehouse(db)
    wh = DuckDBWarehouse(db, read_only=True)
    make_llm = make_llm_factory(live)

    def reingest(file_name: str) -> dict[str, Any]:
        wh.con.close()                                   # DuckDB allows one writer: close our reader first
        return pipeline.reingest(file_name, db_path=db)

    ctx = Context(wh=wh, sandbox=sandbox or SANDBOX, file_dirs=[FAULTS_DIR, *reversed(pipeline.clean_dirs())],
                  reingest=reingest, make_llm=make_llm, approve=approve,
                  articles_where=editions.get(edition).article_sql("a"))
    try:
        return run_agent(AGENTS[agent_name](ctx), task, make_llm(agent_name), approve)
    finally:
        with contextlib.suppress(Exception):             # already closed by reingest
            wh.con.close()
