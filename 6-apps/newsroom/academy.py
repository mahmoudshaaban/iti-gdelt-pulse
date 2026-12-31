"""Shared helpers for the Academy pages (views/academy_*.py): live excerpts, GitHub links, callouts, tables from markdown.

The Academy explains HOW this demo was built. Its golden rule: never copy code or numbers into the page by hand.
Excerpts are read from the repository files on disk, numbers come from the warehouse or the YAML files, so the
Academy can never drift away from the code it describes. If a marker is not found (someone changed the file),
the page says so instead of crashing.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st
import yaml

import ui
from pulse.core.config import ROOT

GITHUB = "https://github.com/mahmoudshaaban/iti-gdelt-pulse/blob/main/"   # the public copy of this folder
CONTENT_FILE = Path(__file__).resolve().parent / "academy_content.yaml"   # quizzes, glossary, exercises, reading
LANG = {".py": "python", ".sql": "sql", ".yaml": "yaml", ".yml": "yaml", ".md": "markdown", ".ttl": "turtle",
        ".json": "json"}


# ----------------------------------------------------------------------------- files and links
def gh(path: str) -> str:
    """GitHub URL of a repository path, e.g. gh('src/pulse/pipelines/ingest.py')."""
    return GITHUB + path.strip("/")


def file_link(path: str) -> str:
    """Markdown link `path` -> GitHub, used in lists of 'files involved'."""
    return f"[`{path}`]({gh(path)})"


def read(path: str) -> str:
    """Text of a repository file, '' when it does not exist (a missing file must not break a lesson)."""
    p = ROOT / path
    return p.read_text(encoding="utf-8") if p.is_file() else ""


def excerpt(path: str, start: str, end: str | None = None, max_lines: int = 30) -> str:
    """Lines of a file from the first line containing `start` to the first later line containing `end`.

    Without `end`, stop after `max_lines`. Markers are plain text (not line numbers), so the excerpt follows the
    code when lines are added above it.
    """
    lines = read(path).splitlines()
    first = next((i for i, line in enumerate(lines) if start in line), None)
    if first is None:
        return f"# (marker {start!r} not found in {path}: the file changed, open it on GitHub)"
    last = first + max_lines
    if end is not None:
        last = next((i + 1 for i in range(first + 1, len(lines)) if end in lines[i]), last)
    return "\n".join(lines[first:min(last, first + max_lines)])


def show_excerpt(path: str, start: str, end: str | None = None, max_lines: int = 30, note: str = "") -> None:
    """A live excerpt in a code box, with a caption that links the full file on GitHub."""
    language = LANG.get(Path(path).suffix, "text")
    st.code(excerpt(path, start, end, max_lines), language=language, wrap_lines=language == "markdown")  # md rows are long
    st.caption(f"Read live from {file_link(path)}" + (f". {note}" if note else ""))


# ----------------------------------------------------------------------------- comments for students
def note(text: str) -> None:
    st.info(f"**Instructor note.** {text}", icon=":material/school:")


def why(text: str) -> None:
    st.success(f"**Why it matters.** {text}", icon=":material/lightbulb:")


def mistake(text: str) -> None:
    st.warning(f"**Common mistake.** {text}", icon=":material/warning:")


def header(title: str, concept: str, text: str) -> None:
    """Page title + the lesson line used on every page of the app."""
    st.title(title)
    ui.lesson(concept, text)


# ----------------------------------------------------------------------------- markdown tables
def md_tables(path: str) -> dict[str, pd.DataFrame]:
    """Every markdown table in a file, keyed by the heading above it ('' for tables before any heading).

    Good enough for the tables in 1-specs/ and the READMEs: rows start and end with '|', the second row is ---.
    """
    tables: dict[str, pd.DataFrame] = {}
    heading, block = "", []

    def flush() -> None:
        if len(block) >= 2:
            rows = [[cell.strip() for cell in line.strip().strip("|").split("|")] for line in block]
            head, body = rows[0], [r for r in rows[2:] if len(r) == len(rows[0])]
            name = heading if heading not in tables else f"{heading} ({len(tables)})"
            tables[name] = pd.DataFrame(body, columns=head)
        block.clear()

    for line in read(path).splitlines():
        if line.strip().startswith("|"):
            block.append(line)
            continue
        flush()
        if line.startswith("#"):
            heading = line.lstrip("#").strip()
    flush()
    return tables


def plain(text: str) -> str:
    """Remove markdown emphasis and links from a table cell, for compact display."""
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    return text.replace("**", "")


def paths_in(text: str) -> list[str]:
    """Backticked repository paths in a text that really exist on disk, e.g. `src/pulse/pipelines/ingest.py`."""
    found = []
    for token in re.findall(r"`([^`]+)`", text):
        path = token.split(" ")[0].split("(")[0].rstrip(",")
        if "/" in path and (ROOT / path).exists() and path not in found:
            found.append(path)
    return found


# ----------------------------------------------------------------------------- content and quizzes
@st.cache_data(show_spinner=False)
def content() -> dict[str, Any]:
    """Quizzes, glossary, discussion questions, exercises and reading list (academy_content.yaml)."""
    with open(CONTENT_FILE, encoding="utf-8") as f:
        return dict(yaml.safe_load(f))


def quiz(topic: str, questions: list[dict[str, Any]]) -> int:
    """Self-check questions: pick an answer and get feedback at once. Returns how many are answered correctly.

    Nothing is stored or sent anywhere: the answers live in this browser session only.
    """
    score = 0
    for i, q in enumerate(questions, 1):
        with st.container(border=True):
            pick = st.radio(f"**Q{i}.** {q['question']}", q["options"], index=None, key=f"quiz_{topic}_{i}")
            if pick is None:
                continue
            if pick == q["options"][q["answer"]]:
                score += 1
                st.success(f"Correct. {q['explain']}", icon=":material/check_circle:")
            else:
                st.error(f"Not quite. {q['explain']}", icon=":material/cancel:")
    return score
