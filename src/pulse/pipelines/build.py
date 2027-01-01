"""The DuckDB pipeline, end to end:

    3-semantics/*.yaml ──► ref.*        reference data (countries, domains, subtopics, CAMEO codes)
    data/history/*.csv ──► silver.*_history   six months of daily topic counts  (src/pulse/pipelines/history.py)
    data/**/*.zip      ──► bronze.*     raw copy + ledger              (src/pulse/pipelines/ingest.py)
    data/sample_sources ──► bronze.source_items  blogs, HN, arXiv, HF papers, GDELT DOC (ingest.ingest_sources)
    bronze             ──► silver.*     typed, de-duplicated           (4-pipelines/duckdb/20_silver.sql)
    silver + ref       ──► gold.*       star schema                    (4-pipelines/duckdb/30_gold.sql)
    gold + history     ──► gold.fct_topic_daily, trends + forecast       (40_trends.sql, src/pulse/pipelines/forecast.py)
    every table        ──► meta.dq_results   data contracts            (2-contracts/*.yaml, src/pulse/contracts/quality.py)

Deterministic code only: no model call ever moves or changes data (constitution rule 1).
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import duckdb

from pulse.contracts.quality import run_checks, summary
from pulse.core import editions
from pulse.core.config import FAULTS_DIR, ONLINE_DIR, SAMPLE_DIR, SOURCES_DIR, SQL_DIR, WAREHOUSE
from pulse.core.gdelt import FEEDS, feed_of
from pulse.core.warehouse import DuckDBWarehouse
from pulse.pipelines import forecast, ingest
from pulse.pipelines import sources as domain_sources
from pulse.pipelines.history import COUNTRY_FILE, TOPIC_FILE
from pulse.semantics import ontology as semantics

HISTORY_TYPES = {
    "topic_daily_history": "{'day': 'DATE', 'domain': 'VARCHAR', 'subtopic': 'VARCHAR', 'articles': 'BIGINT'}",
    "country_daily_history": "{'day': 'DATE', 'country_fips': 'VARCHAR', 'domain': 'VARCHAR', 'articles': 'BIGINT'}",
}


def clean_dirs() -> list[Path]:
    """Folders with clean raw files, in load order: the world sample, each edition's own sample, online downloads."""
    return [SAMPLE_DIR, *editions.sample_dirs(), ONLINE_DIR]


def input_files() -> list[Path]:
    """All files to load: the committed samples (world, then each edition's own) plus anything fetched online.

    Chaos lab: if data/faults/<feed>/ holds a file with the same name, that broken copy is used instead.
    """
    files: dict[str, Path] = {}
    for folder in (*clean_dirs(), FAULTS_DIR):                    # later folders override earlier ones
        for feed in FEEDS:
            files.update({p.name: p for p in sorted((folder / feed).glob("*.zip"))})
    return list(files.values())


def load_reference(con: duckdb.DuckDBPyConnection) -> None:
    """ref.* tables come from the semantic layer (3-semantics/*.yaml), not from GDELT."""
    tables: dict[str, tuple[str, list[tuple[Any, ...]]]] = {     # table -> (columns, rows)
        "countries": ("country_fips VARCHAR, country_name VARCHAR, region VARCHAR", semantics.country_rows()),
        "domains": ("domain VARCHAR, description VARCHAR, sort_order INTEGER, min_hits INTEGER", semantics.domain_rows()),
        "domain_rules": ("domain VARCHAR, theme_pattern VARCHAR", semantics.domain_rule_rows()),
        "subtopic_rules": ("domain VARCHAR, subtopic VARCHAR, theme_pattern VARCHAR, sort_order INTEGER",
                           semantics.subtopic_rule_rows()),
        "focus_rules": ("kind VARCHAR, pattern VARCHAR",                   # editions.yaml: what in_focus means
                        [("keywords", editions.focus_pattern()), *(("theme", t) for t in editions.focus_themes())]),
        "sources": ("source VARCHAR, label VARCHAR, focus VARCHAR, priority INTEGER, domain VARCHAR, optional BOOLEAN",
                    domain_sources.kind_rows()),                           # sources.yaml: the kinds of domain source
        "source_subtopics": ("kind VARCHAR, subtopic VARCHAR, pattern VARCHAR", domain_sources.subtopic_rows()),
        "cameo_root": ("event_root_code VARCHAR, event_root_name VARCHAR, quad_class INTEGER, quad_class_name VARCHAR",
                       semantics.cameo_rows()),
    }
    for name, (columns, rows) in tables.items():
        con.execute(f"CREATE OR REPLACE TABLE ref.{name} ({columns})")
        con.executemany(f"INSERT INTO ref.{name} VALUES ({', '.join('?' for _ in rows[0])})", rows)


def load_history(con: duckdb.DuckDBPyConnection, enabled: bool = True) -> None:
    """silver.*_history: six months of daily counts made by `python run.py history` (data/history/*.csv).

    Empty tables when the files are missing or `enabled` is False (the history maker itself builds without them).
    """
    con.execute("CREATE OR REPLACE TABLE silver.topic_daily_history "
                "(day DATE, domain VARCHAR, subtopic VARCHAR, articles BIGINT)")
    con.execute("CREATE OR REPLACE TABLE silver.country_daily_history "
                "(day DATE, country_fips VARCHAR, domain VARCHAR, articles BIGINT)")
    if not enabled:
        return
    for table, path in (("topic_daily_history", TOPIC_FILE), ("country_daily_history", COUNTRY_FILE)):
        if path.exists():  # read_csv understands .gz; the path is ours, not user input
            con.execute(f"INSERT INTO silver.{table} SELECT * FROM read_csv('{path.as_posix()}', header = true, "
                        f"columns = {HISTORY_TYPES[table]})")


def transform(con: duckdb.DuckDBPyConnection) -> None:
    """Run the SQL files in name order (20_silver.sql, 30_gold.sql, 40_trends.sql), then the topic forecast."""
    for sql_file in sorted(SQL_DIR.glob("*.sql")):
        con.execute(sql_file.read_text(encoding="utf-8"))
    forecast.write(con)                                     # gold.fct_topic_forecast + gold.topic_outlook (Python)


def save_results(con: duckdb.DuckDBPyConnection, results: list[Any]) -> None:
    """Keep the latest check results in meta.dq_results so agents and the app can read them."""
    con.execute("""CREATE OR REPLACE TABLE meta.dq_results (id VARCHAR, contract VARCHAR, layer VARCHAR, severity VARCHAR,
                   passed BOOLEAN, bad INTEGER, description VARCHAR, remedy VARCHAR)""")
    con.executemany("INSERT INTO meta.dq_results VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    [(r.id, r.contract, r.layer, r.severity, r.passed, r.bad, r.description, r.remedy) for r in results])


def row_counts(con: duckdb.DuckDBPyConnection) -> dict[str, int]:
    """Rows per main table, for the CLI and the app."""
    tables = ["bronze.events", "bronze.gkg", "bronze.source_items",
              "silver.events", "silver.articles", "gold.fct_articles", "gold.fct_event_sources"]
    return {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables}  # type: ignore[index]


def reset_if_inputs_changed(con: duckdb.DuckDBPyConnection, files: list[Path]) -> bool:
    """Start from an empty warehouse when the ledger lists files that are no longer inputs.

    The ledger skips files already loaded (idempotent), but it never forgets one. When the committed sample is
    replaced (a new week), the old rows would stay in bronze and mix two samples. So: rebuild from scratch.
    """
    names = {p.name for p in files}
    try:
        old = {r[0] for r in con.execute("SELECT DISTINCT file FROM meta.ingest_log").fetchall()}
    except duckdb.CatalogException:
        return False                                        # a new warehouse: nothing to reset
    if old <= names:
        return False
    for schema in ("gold", "silver", "bronze", "meta"):
        con.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
    return True


def build(db_path: Path = WAREHOUSE, files: list[Path] | None = None, with_history: bool = True,
          sources_dir: Path | None = None) -> dict[str, Any]:
    """Build or refresh the warehouse. Safe to run again and again (idempotent).

    sources_dir: the domain sources' bronze files (default data/sample_sources/); a missing folder loads none.
    """
    sources_dir = SOURCES_DIR if sources_dir is None else sources_dir
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(db_path))                      # the pipeline is the only writer
    try:
        inputs = files if files is not None else input_files()
        reset_if_inputs_changed(con, inputs)
        ingest.setup(con)
        load_reference(con)
        load_history(con, with_history)
        loaded = ingest.ingest_folder(con, inputs)
        ingest.ingest_sources(con, sources_dir)
        transform(con)
        results = run_checks(DuckDBWarehouse(con=con))
        save_results(con, results)
        counts = row_counts(con)
    finally:
        con.close()
    return {"files": loaded, "rows": counts, "quality": summary(results)}


def reingest(file_name: str, db_path: Path = WAREHOUSE) -> dict[str, Any]:
    """Re-load ONE file from its clean source, then rebuild silver/gold and re-check.

    Called by the pipeline-ops agent's EXTERNAL tool, only after a human approves.
    """
    if "/" in file_name or ".." in file_name:
        return {"ok": False, "reason": "give a file name, not a path"}
    try:
        feed = feed_of(file_name).name
    except ValueError as err:
        return {"ok": False, "reason": str(err)}
    (FAULTS_DIR / feed / file_name).unlink(missing_ok=True)          # drop the broken copy
    clean = next((d / feed / file_name for d in reversed(clean_dirs()) if (d / feed / file_name).exists()), None)
    if clean is None:
        return {"ok": False, "reason": f"no clean copy of {file_name}"}
    con = duckdb.connect(str(db_path))
    try:
        status = ingest.ingest_file(con, clean, force=True)
        transform(con)
        results = run_checks(DuckDBWarehouse(con=con))
        save_results(con, results)
    finally:
        con.close()
    return {"ok": status == "loaded", "status": status, "quality": summary(results)}


if __name__ == "__main__":
    print(json.dumps(build(), indent=2, default=str))
