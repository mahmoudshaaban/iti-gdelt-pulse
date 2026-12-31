"""The DuckDB pipeline, end to end:

    3-semantics/*.yaml ──► ref.*        reference data (countries, domains, CAMEO codes)
    data/**/*.zip      ──► bronze.*     raw copy + ledger              (src/pulse/pipelines/ingest.py)
    bronze             ──► silver.*     typed, de-duplicated           (4-pipelines/duckdb/20_silver.sql)
    silver + ref       ──► gold.*       star schema                    (4-pipelines/duckdb/30_gold.sql)
    every table        ──► meta.dq_results   data contracts            (2-contracts/*.yaml, src/pulse/contracts/quality.py)

Deterministic code only: no model call ever moves or changes data (constitution rule 1).
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import duckdb

from pulse.contracts.quality import run_checks, summary
from pulse.core.config import FAULTS_DIR, ONLINE_DIR, SAMPLE_DIR, SQL_DIR, WAREHOUSE
from pulse.core.gdelt import FEEDS, feed_of
from pulse.core.warehouse import DuckDBWarehouse
from pulse.pipelines import ingest
from pulse.semantics import ontology as semantics


def input_files() -> list[Path]:
    """All files to load: the committed sample plus anything fetched online, for both feeds.

    Chaos lab: if data/faults/<feed>/ holds a file with the same name, that broken copy is used instead.
    """
    files: dict[str, Path] = {}
    for folder in (SAMPLE_DIR, ONLINE_DIR, FAULTS_DIR):          # later folders override earlier ones
        for feed in FEEDS:
            files.update({p.name: p for p in sorted((folder / feed).glob("*.zip"))})
    return list(files.values())


def load_reference(con: duckdb.DuckDBPyConnection) -> None:
    """ref.* tables come from the semantic layer (3-semantics/*.yaml), not from GDELT."""
    tables: dict[str, tuple[str, list[tuple[Any, ...]]]] = {     # table -> (columns, rows)
        "countries": ("country_fips VARCHAR, country_name VARCHAR, region VARCHAR", semantics.country_rows()),
        "domains": ("domain VARCHAR, description VARCHAR, sort_order INTEGER, min_hits INTEGER", semantics.domain_rows()),
        "domain_rules": ("domain VARCHAR, theme_pattern VARCHAR", semantics.domain_rule_rows()),
        "cameo_root": ("event_root_code VARCHAR, event_root_name VARCHAR, quad_class INTEGER, quad_class_name VARCHAR",
                       semantics.cameo_rows()),
    }
    for name, (columns, rows) in tables.items():
        con.execute(f"CREATE OR REPLACE TABLE ref.{name} ({columns})")
        con.executemany(f"INSERT INTO ref.{name} VALUES ({', '.join('?' for _ in rows[0])})", rows)


def transform(con: duckdb.DuckDBPyConnection) -> None:
    """Run the SQL files in name order: 20_silver.sql, then 30_gold.sql."""
    for sql_file in sorted(SQL_DIR.glob("*.sql")):
        con.execute(sql_file.read_text(encoding="utf-8"))


def save_results(con: duckdb.DuckDBPyConnection, results: list[Any]) -> None:
    """Keep the latest check results in meta.dq_results so agents and the app can read them."""
    con.execute("""CREATE OR REPLACE TABLE meta.dq_results (id VARCHAR, contract VARCHAR, layer VARCHAR, severity VARCHAR,
                   passed BOOLEAN, bad INTEGER, description VARCHAR, remedy VARCHAR)""")
    con.executemany("INSERT INTO meta.dq_results VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    [(r.id, r.contract, r.layer, r.severity, r.passed, r.bad, r.description, r.remedy) for r in results])


def row_counts(con: duckdb.DuckDBPyConnection) -> dict[str, int]:
    """Rows per main table, for the CLI and the app."""
    tables = ["bronze.events", "bronze.gkg", "silver.events", "silver.articles", "gold.fct_articles", "gold.fct_event_sources"]
    return {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables}  # type: ignore[index]


def build(db_path: Path = WAREHOUSE, files: list[Path] | None = None) -> dict[str, Any]:
    """Build or refresh the warehouse. Safe to run again and again (idempotent)."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(db_path))                      # the pipeline is the only writer
    try:
        ingest.setup(con)
        load_reference(con)
        loaded = ingest.ingest_folder(con, files if files is not None else input_files())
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
    clean = next((d / feed / file_name for d in (ONLINE_DIR, SAMPLE_DIR) if (d / feed / file_name).exists()), None)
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
