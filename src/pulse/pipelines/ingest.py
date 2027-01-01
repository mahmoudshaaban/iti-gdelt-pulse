"""Ingest: raw GDELT zip files -> bronze tables, with a ledger in meta.ingest_log.

Two GDELT feeds, one rule book (and, at the end of this file, the domain sources: blogs, HN, arXiv, HF, GDELT DOC):
  events file  (61 columns) -> bronze.events
  gkg file     (27 columns) -> bronze.gkg

Principles shown here:
  - Bronze is an exact raw copy: every column as text, nothing cleaned, plus the file it came from (lineage).
  - A bad file becomes a ROW in the ledger (status + reason), never a crash.
  - Idempotent: a file already loaded with status 'loaded' is skipped, so re-running is always safe.
"""
from __future__ import annotations

import json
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


# ----------------------------------------------------------------------------- domain sources (3-semantics/sources.yaml)
# One JSON file per feed or query, written by `python run.py sources` (src/pulse/pipelines/sources.py), already reduced
# to the fields we may store. Small, so bronze.source_items and its ledger meta.source_log are rebuilt on every build
# (a full reload is the simplest idempotent choice). A separate ledger keeps meta.ingest_log about GDELT files only.
SOURCE_COLUMNS = ("source", "feed", "feed_name", "url", "title", "published", "outlet", "author", "tags", "summary",
                  "score", "comments", "discussion_url", "language")


def read_source_file(path: Path) -> tuple[str, list[list[str | None]], str, str]:
    """Open one source file and return (status, rows, reason, fetched_at). Never raises for bad data.

    status: loaded | empty | error (the fetch failed, see reason) | corrupt (not JSON) | schema_drift (missing fields)
    """
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as err:
        return "corrupt", [], f"cannot read JSON: {err}", ""
    if not isinstance(doc, dict) or not isinstance(doc.get("items"), list):
        return "schema_drift", [], "no 'items' list", ""
    fetched = str(doc.get("fetched_at", ""))
    if doc.get("status") == "error":
        return "error", [], str(doc.get("error", ""))[:300], fetched
    source, feed, name = str(doc.get("kind") or path.parent.name), str(doc.get("feed") or path.stem), str(doc.get("name", ""))
    rows: list[list[str | None]] = []
    for item in doc["items"]:
        if not isinstance(item, dict) or not all(item.get(k) for k in ("url", "title", "published")):
            return "schema_drift", [], "an item has no url, title or published time", fetched
        values: list[str | None] = [source, feed, name]
        for col in SOURCE_COLUMNS[3:]:
            value = item.get(col)
            if col == "tags":
                values.append(";".join(str(t) for t in value or []) or None)
            else:
                values.append(None if value is None or value == "" else str(value))
        rows.append(values)
    return ("loaded" if rows else "empty"), rows, "" if rows else "no items in the window", fetched


def ingest_sources(con: duckdb.DuckDBPyConnection, folder: Path) -> dict[str, int]:
    """(Re)load every data/sample_sources/<kind>/<feed>.json into bronze.source_items; one ledger row per file."""
    cols = ", ".join(f"{c} VARCHAR" for c in SOURCE_COLUMNS)
    con.execute(f"CREATE OR REPLACE TABLE bronze.source_items ({cols}, _source_file VARCHAR)")
    con.execute("""CREATE OR REPLACE TABLE meta.source_log (
                       file VARCHAR,          -- <kind>/<feed>.json, e.g. rss/databricks.json
                       source VARCHAR,        -- rss | hn | arxiv | hf_papers | gdelt_doc
                       status VARCHAR,        -- loaded | empty | error | corrupt | schema_drift
                       rows_loaded INTEGER,
                       fetched_at VARCHAR,
                       reason VARCHAR)""")
    summary: dict[str, int] = {}
    marks = ", ".join("?" for _ in range(len(SOURCE_COLUMNS) + 1))
    for path in sorted(folder.glob("*/*.json")) if folder.exists() else []:
        name = f"{path.parent.name}/{path.name}"
        status, rows, reason, fetched = read_source_file(path)
        if rows:
            con.executemany(f"INSERT INTO bronze.source_items VALUES ({marks})", [[*r, name] for r in rows])
        con.execute("INSERT INTO meta.source_log VALUES (?, ?, ?, ?, ?, ?)",
                    [name, path.parent.name, status, len(rows), fetched, reason])
        summary[status] = summary.get(status, 0) + 1
    return summary
