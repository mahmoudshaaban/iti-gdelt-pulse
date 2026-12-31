"""Ingest: raw GDELT zip files -> bronze tables, with a ledger in meta.ingest_log.

Two feeds, one rule book:
  events file  (61 columns) -> bronze.events
  gkg file     (27 columns) -> bronze.gkg

Principles shown here:
  - Bronze is an exact raw copy: every column as text, nothing cleaned, plus the file it came from (lineage).
  - A bad file becomes a ROW in the ledger (status + reason), never a crash.
  - Idempotent: a file already loaded with status 'loaded' is skipped, so re-running is always safe.
"""
from __future__ import annotations

import zipfile
from pathlib import Path
from typing import TYPE_CHECKING

from pulse.core.gdelt import FEEDS, feed_of

if TYPE_CHECKING:                     # only for type hints: Databricks reuses read_rows() without DuckDB installed
    import duckdb


def setup(con: duckdb.DuckDBPyConnection) -> None:
    """Create the schemas, one raw table per feed, and the ledger, if they do not exist yet."""
    for schema in ("meta", "ref", "bronze", "silver", "gold"):
        con.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")
    for feed in FEEDS.values():
        cols = ", ".join(f'"{c}" VARCHAR' for c in feed.columns)          # every raw column as text
        con.execute(f"CREATE TABLE IF NOT EXISTS bronze.{feed.name} ({cols}, _source_file VARCHAR)")
    con.execute(
        """CREATE TABLE IF NOT EXISTS meta.ingest_log (
               file VARCHAR PRIMARY KEY,   -- file name, e.g. 20261214000000.gkg.csv.zip
               feed VARCHAR,               -- events | gkg
               status VARCHAR,             -- loaded | empty | corrupt | schema_drift
               rows_loaded INTEGER,
               reason VARCHAR,
               loaded_at TIMESTAMP DEFAULT current_timestamp)"""
    )


def read_rows(path: Path) -> tuple[str, list[list[str]], str]:
    """Open one zip and return (status, rows, reason). Never raises for bad data.

    GDELT files have no quoting: a row is one line, split on TAB. (A CSV parser would
    wrongly treat quotes inside article titles as special characters.)
    """
    expected = len(feed_of(path.name).columns)
    try:
        with zipfile.ZipFile(path) as zf:
            text = zf.read(zf.namelist()[0]).decode("utf-8", errors="replace")
    except (zipfile.BadZipFile, IndexError, OSError) as err:
        return "corrupt", [], f"cannot open zip: {err}"

    rows = [line.split("\t") for line in text.splitlines() if line.strip()]
    if not rows:
        return "empty", [], "file has no rows"

    widths = {len(r) for r in rows}
    if widths != {expected}:
        return "schema_drift", [], f"expected {expected} columns, found {sorted(widths)}"
    return "loaded", rows, ""


def ingest_file(con: duckdb.DuckDBPyConnection, path: Path, force: bool = False) -> str:
    """Load one file into its bronze table and record the result. Returns the status."""
    already = con.execute("SELECT status FROM meta.ingest_log WHERE file = ?", [path.name]).fetchone()
    if already and already[0] == "loaded" and not force:
        return "skipped"                                             # idempotency: never load twice

    feed = feed_of(path.name)
    status, rows, reason = read_rows(path)
    con.execute(f"DELETE FROM bronze.{feed.name} WHERE _source_file = ?", [path.name])   # replace, never append twice
    if rows:
        placeholders = ", ".join("?" for _ in range(len(feed.columns) + 1))
        con.executemany(f"INSERT INTO bronze.{feed.name} VALUES ({placeholders})", [r + [path.name] for r in rows])
    con.execute(
        "INSERT OR REPLACE INTO meta.ingest_log (file, feed, status, rows_loaded, reason) VALUES (?, ?, ?, ?, ?)",
        [path.name, feed.name, status, len(rows), reason],
    )
    return status


def ingest_folder(con: duckdb.DuckDBPyConnection, files: list[Path]) -> dict[str, int]:
    """Load every file; return a count per status (for the CLI summary)."""
    summary: dict[str, int] = {}
    for path in sorted(files):
        status = ingest_file(con, path)
        summary[status] = summary.get(status, 0) + 1
    return summary
