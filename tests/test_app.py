"""UI tests for the News Hub (6-apps/newsroom). Offline: the scripted planner plays the model, no API calls.

    cd iti-gdelt-pulse && .venv/bin/python -m pytest tests/test_app.py -q

Streamlit's AppTest runs the app in-process, like a headless browser: set a widget, run, read what is on screen.
"""
from __future__ import annotations

import sys
from pathlib import Path

import duckdb
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))                 # so `import pulse` works without a conftest

from streamlit.testing.v1 import AppTest  # noqa: E402

from pulse.apps import local  # noqa: E402
from pulse.core.config import WAREHOUSE  # noqa: E402
from pulse.ops import chaos  # noqa: E402
from pulse.pipelines import build as pipeline  # noqa: E402

APP = str(ROOT / "6-apps" / "newsroom" / "app.py")
PAGES = ["domain_explorer", "events_radar", "ask_analyst", "daily_briefing", "data_trust", "chaos_ops", "learn",
         "academy_start", "academy_foundations", "academy_ontology", "academy_contracts", "academy_agents",
         "academy_specs", "academy_quiz"]


@pytest.fixture(scope="module", autouse=True)
def warehouse() -> None:
    local.ensure_warehouse()


@pytest.fixture(autouse=True)
def laptop_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every test runs the laptop version unless it says otherwise (see test_public_demo_mode)."""
    monkeypatch.delenv("PULSE_PUBLIC_DEMO", raising=False)
    sys.modules.pop("ui", None)                       # ui.py reads the variable on import: import it fresh


def start() -> AppTest:
    at = AppTest.from_file(APP, default_timeout=120).run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def metric(at: AppTest, label: str) -> int:
    return int(next(m.value for m in at.metric if m.label == label).replace(",", ""))


def button(at: AppTest, label: str):  # type: ignore[no-untyped-def]
    return next(b for b in at.button if b.label == label)


def test_app_loads_with_live_mode_off() -> None:
    at = start()
    assert at.title[0].value == "News Hub"
    assert at.toggle(key="live").value is False          # never call the paid API by default
    assert metric(at, "Articles") > 0


@pytest.mark.parametrize("page", PAGES)
def test_every_page_renders(page: str) -> None:
    at = start()
    at.switch_page(f"views/{page}.py").run()
    assert not at.exception, [e.value for e in at.exception]


def test_scope_and_domain_filters() -> None:
    at = start()
    focus = metric(at, "Articles")
    at.radio(key="f_scope").set_value("world").run()
    world = metric(at, "Articles")
    assert world > focus                                 # the world has more news than one region
    at.multiselect(key="f_domains").set_value(["Technology"]).run()
    assert not at.exception
    assert 0 < metric(at, "Articles") < world
    button(at, "Reset filters").click().run()
    assert metric(at, "Articles") == focus


def test_keyword_search_uses_parameters() -> None:
    at = start()
    at.radio(key="f_scope").set_value("world").run()
    at.text_input(key="f_keyword").set_value("china").run()
    assert 0 < metric(at, "Articles") < 8000
    at.text_input(key="f_keyword").set_value("x'); DROP TABLE gold.fct_articles; --").run()   # just text, finds nothing
    assert not at.exception
    assert any("No articles match" in i.value for i in at.info)


def test_chart_click_sets_filters() -> None:
    # A click on a chart leaves a "pending filter" note and reruns; the sidebar applies it before drawing widgets.
    at = start()
    at.session_state["_pending"] = {"f_scope": "world", "f_domains": ["Health"]}
    at.run()
    assert not at.exception
    assert at.multiselect(key="f_domains").value == ["Health"]
    assert at.radio(key="f_scope").value == "world"


def test_academy_step_selector_and_next() -> None:
    """The journey selector shows the chosen step; Next moves on. Excerpts are read live from the repo files."""
    at = start()
    at.switch_page("views/academy_start.py").run()
    at.session_state["academy_step"] = "5. Silver"
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert any("ROW_NUMBER()" in c.value for c in at.code)          # the live excerpt from 20_silver.sql
    button(at, "Next").click().run()
    assert at.session_state["academy_step"] == "6. Gold"
    assert any("gold.fct_events_daily" in c.value for c in at.code)


def test_academy_quiz_gives_feedback() -> None:
    at = start()
    at.switch_page("views/academy_quiz.py").run()
    first = at.radio(key="quiz_Data engineering foundations_1")
    first.set_value(first.options[0]).run()                         # a wrong answer
    assert any(e.value.startswith("Not quite.") for e in at.error)
    first.set_value(first.options[1]).run()                         # the right one (answer: 1 in academy_content.yaml)
    assert any(s.value.startswith("Correct.") for s in at.success)


def test_academy_sql_guard_playground() -> None:
    at = start()
    at.switch_page("views/academy_agents.py").run()
    example = at.selectbox(key="acad_guard_example")
    drop = next(o for o in example.options if o.startswith("guard-drop"))
    example.set_value(drop).run()
    assert not at.exception, [e.value for e in at.exception]
    assert any(e.value.startswith("Refused:") for e in at.error)    # the real guard_sql refused DROP TABLE


def dq_failing() -> int:
    con = duckdb.connect(str(WAREHOUSE), read_only=True)
    try:
        return con.execute("SELECT COUNT(*) FROM meta.dq_results WHERE NOT passed").fetchone()[0]  # type: ignore[index]
    finally:
        con.close()


def test_chaos_ops_approve_flow() -> None:
    try:
        at = start()
        at.switch_page("views/chaos_ops.py").run()
        at.selectbox(key="chaos_fault").set_value("corrupt_zip").run()
        button(at, "Inject fault + rebuild").click().run()
        assert dq_failing() > 0                          # the contract caught the broken file

        button(at, "Run pipeline-ops agent").click().run()
        approve = [b for b in at.button if b.label == "Approve"]
        assert approve, "the agent should park its EXTERNAL re-load and wait for a human"
        approve[0].click().run()
        assert not at.exception, [e.value for e in at.exception]
        assert dq_failing() == 0                         # approved re-load restored every check
    finally:
        chaos.clear()
        pipeline.build()


def test_public_demo_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    """The shared link: no live Claude toggle, and visitors cannot break the shared data."""
    monkeypatch.setenv("PULSE_PUBLIC_DEMO", "1")
    sys.modules.pop("ui", None)
    at = start()
    assert not [t for t in at.toggle if t.key == "live"]          # the paid mode is not even offered
    at.switch_page("views/chaos_ops.py").run()
    assert not at.exception, [e.value for e in at.exception]
    assert button(at, "Inject fault + rebuild").disabled
    assert button(at, "Clear all faults").disabled
