"""Shared helpers for the Academy pages (views/academy_*.py): live excerpts, GitHub links, callouts, tables from markdown.

The Academy explains HOW this demo was built. Its golden rule: never copy code or numbers into the page by hand.
Excerpts are read from the repository files on disk, numbers come from the warehouse or the YAML files, so the
Academy can never drift away from the code it describes. If a marker is not found (someone changed the file),
the page says so instead of crashing.

Every label these helpers draw ("Instructor note", "Correct", "Q1"...) comes from locales/<lang>/academy.yaml,
so a page that calls academy.note(t("...")) is fully translated: the page translates its text, the helper its label.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

import ui
from i18n import lang, t
from pulse.core.config import ROOT

GITHUB = "https://github.com/mahmoudshaaban/iti-gdelt-pulse/blob/main/"   # the public copy of this folder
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
        return "# " + t("academy.marker_missing", marker=start, path=path)   # a comment, so the code box still reads well
    last = first + max_lines
    if end is not None:
        last = next((i + 1 for i in range(first + 1, len(lines)) if end in lines[i]), last)
    return "\n".join(lines[first:min(last, first + max_lines)])


def show_excerpt(path: str, start: str, end: str | None = None, max_lines: int = 30, note: str = "") -> None:
    """A live excerpt in a code box, with a caption that links the full file on GitHub."""
    language = LANG.get(Path(path).suffix, "text")
    st.code(excerpt(path, start, end, max_lines), language=language, wrap_lines=language == "markdown")  # md rows are long
    st.caption(t("academy.read_live", link=file_link(path)) + (f". {note}" if note else ""))


# ----------------------------------------------------------------------------- comments for students
# The page passes text that is already translated; the helper adds the translated label in bold.
def note(text: str) -> None:
    """A tip for the person teaching (or self-studying) this page."""
    st.info(f"**{t('academy.labels.note')}** {text}", icon=":material/school:")


def why(text: str) -> None:
    """The reason behind a design choice: the part students should remember."""
    st.success(f"**{t('academy.labels.why')}** {text}", icon=":material/lightbulb:")


def mistake(text: str) -> None:
    """A trap that real teams fall into, so students recognise it."""
    st.warning(f"**{t('academy.labels.mistake')}** {text}", icon=":material/warning:")


def objectives(items: list[str]) -> None:
    """'In this lesson you will learn' box at the top of a lesson: tells the reader what to look for."""
    with st.container(border=True):
        st.markdown(f":material/target: **{t('academy.labels.objectives')}**")
        st.markdown("\n".join(f"- {item}" for item in items))


def takeaways(items: list[str]) -> None:
    """'Key takeaways' box at the end of a lesson: the few sentences to remember."""
    with st.container(border=True):
        st.markdown(f":material/flag: **{t('academy.labels.takeaways')}**")
        st.markdown("\n".join(f"- {item}" for item in items))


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


# ----------------------------------------------------------------------------- quizzes
# Quiz questions live in each page's locale file (locales/<lang>/<page>.yaml, key `quiz`); the glossary, discussion
# questions, exercises and reading list in locales/<lang>/academy_quiz.yaml. All three languages, same structure.
def quiz(topic: str, questions: list[dict[str, Any]]) -> int:
    """Self-check questions: pick an answer and get feedback at once. Returns how many are answered correctly.

    `questions` is a list of dicts with keys question, options (list), answer (index into options) and explain,
    usually read with i18n.tl("<namespace>.quiz") so they arrive in the reader's language.
    `topic` should be a stable id (not a translated title): it is part of each widget key.
    Nothing is stored or sent anywhere: the answers live in this browser session only.
    """
    score = 0
    for i, q in enumerate(questions, 1):
        options = list(q["options"])
        with st.container(border=True):
            # The language is part of the key: switching language draws fresh radios with the new option texts,
            # instead of a stale selection that no longer matches any option.
            pick = st.radio(f"**{t('academy.labels.question', n=i)}** {q['question']}", options, index=None,
                            key=f"quiz_{topic}_{lang()}_{i}")
            if pick is None:
                continue
            # Compare by position, not by text: two languages may share an option text such as "SQL".
            if options.index(pick) == q["answer"]:
                score += 1
                st.success(f"{t('academy.labels.correct')} {q['explain']}", icon=":material/check_circle:")
            else:
                st.error(f"{t('academy.labels.not_quite')} {q['explain']}", icon=":material/cancel:")
    return score
