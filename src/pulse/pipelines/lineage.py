"""Table-level lineage, read from the pipeline's own SQL: which tables each table is built from.

    4-pipelines/duckdb/*.sql ──► parse_sql() ──► {target: Step(sources, file)} ──► graph() ──► nodes + edges

Why parse the SQL instead of drawing the diagram by hand? A hand-drawn diagram drifts the day someone edits a
query; a parsed one follows the code. Real tools (sqlglot, OpenLineage, Unity Catalog lineage) parse the full
SQL grammar. Here a few regular expressions are enough, because our SQL follows two simple house rules:

  1. every table is created with `CREATE OR REPLACE TABLE <schema>.<table> AS ...` (one statement per table);
  2. every real table is written with its schema (`silver.articles`), while CTE names (`typed`, `ranked`) are not.

So "the sources of a table" = every `FROM x.y` / `JOIN x.y` inside its CREATE statement. Steps written in Python
(ingest, reference data, history, forecast) do not appear in the SQL; they are declared in PYTHON_STEPS below.
"""
from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from pulse.core.config import SQL_DIR

# `-- comment` up to the end of the line. Removed first, so a table named in a comment is not taken as a source.
COMMENT = re.compile(r"--[^\n]*")
# `CREATE [OR REPLACE] TABLE gold.fct_articles` -> group 1 = "gold.fct_articles"
CREATE = re.compile(r"\bCREATE\s+(?:OR\s+REPLACE\s+)?TABLE\s+([a-z_]+\.[a-z_]+)", re.IGNORECASE)
# `FROM silver.articles` or `JOIN ref.domains` -> group 1 = the schema-qualified table name (CTEs have no schema)
SOURCE = re.compile(r"\b(?:FROM|JOIN)\s+([a-z_]+\.[a-z_]+)", re.IGNORECASE)
# Any `gold.<table>` written in code, used to find which app pages and agents read gold.
GOLD_REF = re.compile(r"\bgold\.([a-z_]+)")

# Steps that run in Python, not in the SQL files: target -> (sources, file that does the work).
# "file:" sources are not tables but files on disk (the leftmost column of the graph).
PYTHON_STEPS: dict[str, tuple[tuple[str, ...], str]] = {
    "bronze.events": (("file:GDELT events (*.export.CSV.zip)",), "src/pulse/pipelines/ingest.py"),
    "bronze.gkg": (("file:GDELT GKG (*.gkg.csv.zip)",), "src/pulse/pipelines/ingest.py"),
    "bronze.source_items": (("file:domain sources (data/sample_sources/*/*.json)",), "src/pulse/pipelines/ingest.py"),
    "ref.sources": (("file:3-semantics/sources.yaml",), "src/pulse/pipelines/build.py"),
    "ref.source_subtopics": (("file:3-semantics/sources.yaml",), "src/pulse/pipelines/build.py"),
    "ref.countries": (("file:3-semantics/regions.yaml",), "src/pulse/pipelines/build.py"),
    "ref.domains": (("file:3-semantics/domains.yaml",), "src/pulse/pipelines/build.py"),
    "ref.domain_rules": (("file:3-semantics/domains.yaml",), "src/pulse/pipelines/build.py"),
    "ref.subtopic_rules": (("file:3-semantics/domains.yaml",), "src/pulse/pipelines/build.py"),
    "ref.cameo_root": (("file:3-semantics/ontology.yaml",), "src/pulse/pipelines/build.py"),
    "silver.topic_daily_history": (("file:data/history/*.csv",), "src/pulse/pipelines/build.py"),
    "silver.country_daily_history": (("file:data/history/*.csv",), "src/pulse/pipelines/build.py"),
    "gold.fct_topic_forecast": (("gold.fct_topic_daily",), "src/pulse/pipelines/forecast.py"),
    "gold.topic_outlook": (("gold.fct_topic_daily",), "src/pulse/pipelines/forecast.py"),
}


@dataclass
class Step:
    """How one table is made: the tables (or files) it reads and the file that holds the code."""
    target: str
    sources: list[str] = field(default_factory=list)
    file: str = ""


def parse_sql(text: str, file: str = "") -> dict[str, Step]:
    """All CREATE ... TABLE statements in one SQL text -> {target: Step(sources, file)}.

    A statement runs from one CREATE to the next CREATE (or the end of the text). Sources are sorted and
    de-duplicated, and a table never counts as its own source.
    """
    text = COMMENT.sub("", text)
    creates = list(CREATE.finditer(text))
    steps: dict[str, Step] = {}
    for i, match in enumerate(creates):
        target = match.group(1).lower()
        end = creates[i + 1].start() if i + 1 < len(creates) else len(text)
        body = text[match.end():end]                                   # the statement after the table name
        sources = sorted({s.lower() for s in SOURCE.findall(body)} - {target})
        steps[target] = Step(target, sources, file)
    return steps


def statement(text: str, target: str) -> str:
    """The CREATE statement of one table, as written in the SQL file (with its comments), or '' if absent."""
    creates = list(CREATE.finditer(text))
    for i, match in enumerate(creates):
        if match.group(1).lower() == target:
            end = creates[i + 1].start() if i + 1 < len(creates) else len(text)
            lines = text[match.start():end].rstrip().splitlines()
            while lines and lines[-1].lstrip().startswith("--"):     # comments here introduce the NEXT table
                lines.pop()
            return "\n".join(lines).rstrip()
    return ""


def pipeline_steps(sql_dir: Path = SQL_DIR) -> dict[str, Step]:
    """Every step of the build: the SQL files (in run order) plus the Python steps declared above."""
    steps = {target: Step(target, list(sources), file) for target, (sources, file) in PYTHON_STEPS.items()}
    for path in sorted(sql_dir.glob("*.sql")):
        steps.update(parse_sql(path.read_text(encoding="utf-8"), f"4-pipelines/duckdb/{path.name}"))
    return steps


def gold_readers(files: Iterable[Path], known: set[str]) -> list[str]:
    """The gold tables one or more code files mention, e.g. ['gold.dim_country', 'gold.fct_articles'].

    `known` filters out words that only look like tables (`gold.sql` in a variable name).
    """
    found = {f"gold.{name}" for path in files for name in GOLD_REF.findall(path.read_text(encoding="utf-8"))}
    return sorted(found & known)


def upstream(steps: dict[str, Step], node: str) -> set[str]:
    """Every table and file `node` is built from, directly or through other tables (its ancestors)."""
    seen: set[str] = set()
    todo = list(steps[node].sources) if node in steps else []
    while todo:
        current = todo.pop()
        if current not in seen:
            seen.add(current)
            todo += steps[current].sources if current in steps else []
    return seen


def downstream(steps: dict[str, Step], node: str) -> set[str]:
    """Every table built from `node`, directly or indirectly (its descendants): what breaks if `node` breaks."""
    seen: set[str] = set()
    todo = [node]
    while todo:
        current = todo.pop()
        for step in steps.values():
            if current in step.sources and step.target not in seen:
                seen.add(step.target)
                todo.append(step.target)
    return seen


def depth(steps: dict[str, Step]) -> dict[str, int]:
    """Column of each node in a left-to-right drawing: files = 0, then 1 + the deepest source (longest path)."""
    memo: dict[str, int] = {}

    def visit(node: str) -> int:
        if node not in memo:
            memo[node] = 0                                             # guards against a cycle (there should be none)
            sources = steps[node].sources if node in steps else []
            memo[node] = 1 + max((visit(s) for s in sources), default=-1)
        return memo[node]

    for target in steps:
        visit(target)
    return memo
