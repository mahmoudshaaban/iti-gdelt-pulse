"""Agent tests. Offline: the scripted planner plays the model, no API calls, no network.

    cd iti-gdelt-pulse && .venv/bin/python -m pytest tests/test_agents.py -q

Every test runs on a private warehouse built into a temporary folder, with a private sandbox and a
private faults folder, so the tests never touch data/warehouse, sandbox/ or data/faults/.
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))                 # so `import pulse` works without a conftest

from pulse.agents import team as agents  # noqa: E402
from pulse.agents.harness import EXTERNAL, READ, Trace, guard_sql  # noqa: E402
from pulse.agents.planner import Question, ScriptedLLM, choose_plan  # noqa: E402
from pulse.agents.team import Context, analyst_tools, ops_tools  # noqa: E402
from pulse.apps import local  # noqa: E402
from pulse.core.warehouse import DuckDBWarehouse  # noqa: E402
from pulse.ops import chaos  # noqa: E402
from pulse.pipelines import build as pipeline  # noqa: E402


# ----------------------------------------------------------------------------- fixtures
@pytest.fixture(scope="session")
def built_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Build the warehouse once per test session (~10 s) from the committed sample only."""
    db = tmp_path_factory.mktemp("wh") / "gdelt.duckdb"
    files = [p for feed in ("events", "gkg") for p in sorted((pipeline.SAMPLE_DIR / feed).glob("*.zip"))]
    result = pipeline.build(db, files=files)
    assert result["quality"]["passed"] == result["quality"]["total"]        # a clean start: every check passes
    return db


@pytest.fixture()
def world(built_db: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    """A private copy of the warehouse, a private sandbox and a private faults folder for one test."""
    db, faults = tmp_path / "gdelt.duckdb", tmp_path / "faults"
    shutil.copy(built_db, db)
    for module in (chaos, pipeline, local):                                   # each module imported FAULTS_DIR by name
        monkeypatch.setattr(module, "FAULTS_DIR", faults)
    return {"db": db, "sandbox": tmp_path / "sandbox", "faults": faults}


def ask(world: dict[str, Path], agent: str, task: str, approve: Any = lambda tool, args: False) -> Trace:
    return local.ask(agent, task, approve=approve, db_path=world["db"], sandbox=world["sandbox"])


def tools_called(trace: Trace) -> list[dict[str, Any]]:
    return [s for s in trace.steps if s["kind"] == "tool"]


# ----------------------------------------------------------------------------- the SQL guard
@pytest.mark.parametrize("sql", [
    "SELECT COUNT(*) FROM gold.fct_articles",
    "select domain from gold.dim_domain;",
    "WITH t AS (SELECT * FROM gold.dim_country) SELECT region FROM t",
])
def test_guard_allows_one_select_on_gold(sql: str) -> None:
    assert guard_sql(sql).endswith("LIMIT 200")                                # every query gets a row cap


@pytest.mark.parametrize("sql", [
    "DROP TABLE gold.fct_articles",
    "INSERT INTO gold.dim_domain VALUES ('x', 'y', 1)",
    "SELECT 1 FROM gold.dim_domain; DELETE FROM gold.dim_domain",
    "SELECT * FROM bronze.events",
    "SELECT * FROM meta.dq_results",
    "SELECT * FROM read_csv('/etc/passwd')",
    "UPDATE gold.fct_articles SET tone = 0",
])
def test_guard_refuses_writes_files_and_non_gold(sql: str) -> None:
    with pytest.raises(ValueError):
        guard_sql(sql)


# ----------------------------------------------------------------------------- prompts are files
@pytest.mark.parametrize("name", ["analyst", "briefing", "pipeline-ops"])
def test_prompts_load_from_files(name: str) -> None:
    text = agents.load_prompt(name)
    assert len(text) > 500 and "{focus_region}" not in text and "untrusted_data" in text


# ----------------------------------------------------------------------------- understanding questions
@pytest.mark.parametrize("question, kind, label, domain", [
    ("latest technology news in Egypt", "country", "Egypt", "Technology"),
    ("which domains dominate MENA news", "region", "Middle East & North Africa", ""),
    ("economy headlines worldwide", "world", "the world", "Economy"),
    ("tone in Europe", "region", "Europe & Central Asia", ""),
    ("news about AI in the UAE", "country", "United Arab Emirates", "Technology"),
])
def test_question_parsing_uses_the_semantic_layer(question: str, kind: str, label: str, domain: str) -> None:
    q = Question.parse(question)
    assert (q.scope.kind, q.scope.label, q.domain) == (kind, label, domain)


# ----------------------------------------------------------------------------- analyst
@pytest.mark.parametrize("question, tool, phrase", [
    ("latest technology news in Egypt", "search_news", "Technology"),
    ("which domains dominate MENA news", "run_sql", "pct_of_articles"),
    ("which regions have the most news", "run_sql", "Europe & Central Asia"),
    ("most negative tone by country", "run_sql", "AVG(tone)"),
    ("How many protests happened in Israel per day?", "run_sql", "CAMEO **14**"),
    ("top countries by events in MENA", "run_sql", "SUM(events)"),
    ("Where is the conflict share highest?", "run_sql", "conflict_share"),
])
def test_analyst_intents_answer_with_citations(world: dict[str, Path], question: str, tool: str, phrase: str) -> None:
    trace = ask(world, "analyst", question)
    steps = tools_called(trace)
    assert steps[0]["name"] == "lookup_ontology"                               # ground the words first
    assert tool in {s["name"] for s in steps}
    assert all(s["risk"] == READ and s["status"] == "ok" for s in steps)       # read-only, and nothing failed
    assert phrase in trace.answer and "Sources:" in trace.answer and "not ground truth" in trace.answer
    assert trace.citations and trace.sources[0]["url"] == trace.citations[0]


def test_analyst_uses_ontology_formulas_not_its_own(world: dict[str, Path]) -> None:
    trace = ask(world, "analyst", "which domains dominate MENA news")
    assert "COUNT(DISTINCT article_id)" in trace.sql[0]                       # pasted from 3-semantics/ontology.yaml


def test_unknown_question_gets_a_graceful_default(world: dict[str, Path]) -> None:
    trace = ask(world, "analyst", "hello there")
    assert "not covered by offline mode" in trace.answer and "| Politics |" in trace.answer


def test_missing_data_is_said_not_guessed(world: dict[str, Path]) -> None:
    trace = ask(world, "analyst", "How many protests happened in Morocco per day?")   # none in the sample
    assert "No protest events were recorded in Morocco" in trace.answer


def make_ctx(world: dict[str, Path]) -> Context:
    return Context(wh=DuckDBWarehouse(world["db"], read_only=True), sandbox=world["sandbox"],
                   file_dirs=[world["faults"], pipeline.SAMPLE_DIR], reingest=lambda name: {},
                   make_llm=lambda name: ScriptedLLM(name))


def test_search_news_binds_user_text(world: dict[str, Path]) -> None:
    search = {t.name: t for t in analyst_tools(make_ctx(world))}["search_news"].fn
    result = search(keyword="'; DROP TABLE gold.fct_articles; --", trace=Trace("t", "t"))
    assert result["article_count"] == 0                                        # just a strange search term, no effect
    assert search(domain="Technology", country="EG", trace=Trace("t", "t"))["article_count"] > 0
    with pytest.raises(ValueError):
        search(domain="Sports", trace=Trace("t", "t"))                         # not in domains.yaml: refused


def test_inspect_file_rejects_paths(world: dict[str, Path]) -> None:
    inspect = {t.name: t for t in ops_tools(make_ctx(world))}["inspect_file"].fn
    for bad in ["../secrets.zip", "data/sample/events/x.export.CSV.zip"]:
        with pytest.raises(ValueError):
            inspect(file_name=bad, trace=Trace("t", "t"))
    name = sorted((pipeline.SAMPLE_DIR / "gkg").glob("*.zip"))[0].name
    assert inspect(file_name=name, trace=Trace("t", "t"))["column_counts"] == [27]   # finds it in sample/gkg/


def test_choose_plan_routes_events_and_articles() -> None:
    assert "events per day" in choose_plan(Question.parse("protests per day in Egypt")).title
    assert choose_plan(Question.parse("latest protest news in Iran")).title.startswith("Latest")


# ----------------------------------------------------------------------------- briefing supervisor
def test_briefing_writes_a_dated_file(world: dict[str, Path]) -> None:
    trace = ask(world, "briefing", "Write today's news radar for the Middle East & North Africa and the world.")
    latest = DuckDBWarehouse(world["db"]).query("SELECT MAX(published_date) AS d FROM gold.fct_articles")[0]["d"]
    out = world["sandbox"] / f"briefing-{latest}.md"                           # dated by the data, not the clock
    assert out.exists() and "## Technology" in out.read_text(encoding="utf-8")
    delegated = [s["input"]["question"] for s in tools_called(trace) if s["name"] == "ask_analyst"]
    assert all("Middle East" in q or "worldwide" in q for q in delegated)     # every question stands on its own
    assert len(trace.citations) >= 10


# ----------------------------------------------------------------------------- pipeline-ops and the human gate
def test_ops_healthy_pipeline(world: dict[str, Path]) -> None:
    trace = ask(world, "pipeline-ops", "Diagnose.")
    assert "data quality checks pass" in trace.answer
    assert [s["name"] for s in tools_called(trace)] == ["get_quality_results"]


def test_ops_pending_declined_approved(world: dict[str, Path]) -> None:
    broken = chaos.inject("corrupt_zip", db_path=world["db"])
    assert (world["faults"] / "events" / broken).exists()                     # the private faults folder
    pipeline.build(world["db"])
    task = "Data quality checks are failing. Diagnose and fix."

    pending = ask(world, "pipeline-ops", task, approve=lambda tool, args: None)
    assert pending.pending and pending.pending[0]["tool"] == "reingest_file"
    assert {"inspect_file", "read_runbook", "write_fix_proposal"} <= {s["name"] for s in tools_called(pending)}
    assert (world["sandbox"] / f"fix-{Path(broken).stem}.md").exists()

    declined = ask(world, "pipeline-ops", task, approve=lambda tool, args: False)
    gate = [s for s in tools_called(declined) if s["risk"] == EXTERNAL]
    assert [s["status"] for s in gate] == ["declined"] and "declined" in declined.answer

    approved = ask(world, "pipeline-ops", task, approve=lambda tool, args: tool == "reingest_file")
    assert [s["status"] for s in tools_called(approved) if s["risk"] == EXTERNAL] == ["ok"]
    assert "passing now" in approved.answer
    assert not (world["faults"] / "events" / broken).exists()                 # the broken copy is gone
    assert "data quality checks pass" in ask(world, "pipeline-ops", task).answer   # healthy again


# ----------------------------------------------------------------------------- bound parameters on every engine
def test_spark_binds_parameters_natively() -> None:
    """On Databricks, search_news values go to spark.sql(args=...): never into the SQL text."""
    from pulse.core.warehouse import SparkWarehouse

    class FakeSpark:                                    # records what SparkWarehouse sends; returns no rows
        def __init__(self) -> None:
            self.calls: list[tuple[str, Any]] = []

        def sql(self, text: str, args: Any = None) -> Any:
            self.calls.append((text, args))
            return type("Result", (), {"collect": lambda _self: []})()

    spark = FakeSpark()
    evil = "x\\' OR 1=1 --"
    agents.query_bound(SparkWarehouse(spark, "workspace"), "SELECT 1 WHERE ? = ?", [evil, evil])
    text, args = spark.calls[-1]
    assert args == [evil, evil] and evil not in text      # the value is data, not SQL


def test_inline_fallback_escapes_quotes_and_backslashes() -> None:
    """An engine without a bind API gets inlined literals; a backslash must not be able to end the string."""

    class NoBind:                                       # a warehouse with only query(): the fallback path
        name = "other"
        sql = ""

        def query(self, sql: str) -> list[dict[str, Any]]:
            NoBind.sql = sql
            return []

    agents.query_bound(NoBind(), "SELECT ?", ["a\\'b"])
    assert NoBind.sql == "SELECT 'a\\\\''b'"             # backslash doubled, quote doubled


def test_citation_without_outlet_uses_the_site_name() -> None:
    """A row with a url but no source_name still shows where the news came from, never '(, date)'."""
    trace = Trace(agent="analyst", llm="offline")
    trace.cite("https://www.example.com/news/1", "A title", "", "2026-12-20")
    assert trace.sources[0]["source"] == "example.com"
