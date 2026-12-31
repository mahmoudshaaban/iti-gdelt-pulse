"""Editions: several versions of the News Hub on ONE warehouse, chosen by one setting (3-semantics/editions.yaml).

    ai_data   the default: only news about AI, data platforms, ontologies and related tech (column in_focus)
    world     the full world news version, hidden: open it with ?edition=world or PULSE_EDITION=world

Who uses what:
    focus_pattern(), focus_themes()   the build (ref.focus_rules -> gold.fct_articles.in_focus) and fetch.py
    matches()                         fetch.py: keep only on-topic rows when downloading the focus sample
    get(name)                         the app (queries.article_where, the menu, the language switcher) and the agents
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from pulse.core.config import EDITIONS_FILE, ROOT

ENV_VAR = "PULSE_EDITION"


@dataclass(frozen=True)
class Sample:
    """An edition's own extra download (fetch.build_focus_sample)."""

    folder: str                     # relative to iti-gdelt-pulse/, e.g. data/sample_focus
    step_minutes: int = 60          # one 15-minute slot every N minutes (only on-topic rows are kept)


@dataclass(frozen=True)
class Edition:
    name: str
    articles: str                   # SQL condition on gold.fct_articles with {a} for the alias
    trend_domain: str | None = None
    hide_pages: tuple[str, ...] = ()
    languages: tuple[str, ...] = ("en", "ar", "de")
    sample: Sample | None = field(default=None)

    def text_key(self, what: str) -> str:
        """Translation key of one of the edition's texts (title, tagline, feed_title) in locales/<lang>/common.yaml."""
        return f"common.edition.{self.name}.{what}"

    def article_sql(self, alias: str = "a") -> str:
        """The edition's article condition for a table alias, e.g. `a.in_focus`. Text from our own YAML, never user input."""
        return self.articles.format(a=alias)


@lru_cache(maxsize=1)
def load() -> dict[str, Any]:
    with EDITIONS_FILE.open(encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def names() -> list[str]:
    return list(load()["editions"])


def default_name() -> str:
    """PULSE_EDITION if it names an edition, else `default` in editions.yaml."""
    env = os.environ.get(ENV_VAR, "").strip()
    return env if env in load()["editions"] else str(load()["default"])


def get(name: str | None = None) -> Edition:
    """The edition called `name`; None or an unknown name = the default (PULSE_EDITION, then editions.yaml)."""
    key = name if name is not None and name in load()["editions"] else default_name()
    raw = load()["editions"][key]
    sample = Sample(**raw["sample"]) if raw.get("sample") else None
    return Edition(name=key, articles=raw["articles"],
                   trend_domain=raw.get("trend_domain"), hide_pages=tuple(raw.get("hide_pages") or ()),
                   languages=tuple(raw.get("languages") or ("en",)), sample=sample)


def sample_dir(edition: Edition) -> Path | None:
    """Absolute folder of an edition's own sample (None when it has none)."""
    return ROOT / edition.sample.folder if edition.sample else None


def sample_dirs() -> list[Path]:
    """Every edition's own sample folder, in editions.yaml order. The build loads them all (one warehouse)."""
    return [d for n in names() if (d := sample_dir(get(n))) is not None]


# ----------------------------------------------------------------------------- the focus rules
def focus_pattern() -> str:
    """All focus keywords as one regular expression (case-insensitive flag applied by the caller)."""
    return "|".join(f"(?:{k})" for k in load()["focus"]["keywords"])


def focus_themes() -> list[str]:
    """GKG theme LIKE patterns that put an article in focus by themselves."""
    return list(load()["focus"]["themes"])


@lru_cache(maxsize=1)
def _compiled() -> tuple[re.Pattern[str], re.Pattern[str]]:
    themes = "|".join(re.escape(t).replace("%", ".*") for t in focus_themes())
    # re.ASCII: \b means an ASCII word boundary, as in DuckDB's RE2, so download filter and build agree on every row
    return re.compile(focus_pattern(), re.IGNORECASE | re.ASCII), re.compile(f"^(?:{themes})$")


def matches(title: str = "", url: str = "", themes: str = "") -> bool:
    """True when an article is on topic: a focus keyword in its title or URL, or a focus theme.

    The same rule as gold.fct_articles.in_focus (30_gold.sql); `themes` is GDELT's ';'-separated V1Themes list.
    Organisations and persons are not used: GDELT extracts them from the whole page, so an AP news round-up or a
    stock report that names NVIDIA once would count as AI news (measured on the sample).
    """
    words, theme_re = _compiled()
    if words.search(f"{title or ''}\n{url or ''}"):
        return True
    return any(theme_re.match(t) for t in (themes or "").split(";") if t)
