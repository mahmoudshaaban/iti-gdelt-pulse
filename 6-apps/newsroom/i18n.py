"""Translations for the News Hub: English, Arabic and German, switchable at any time.

How it works (one idea per line):
- every text a person reads on screen has a KEY, such as "feed.title"
- the first part of the key is a NAMESPACE = one YAML file per language: locales/<lang>/<namespace>.yaml
  ("feed.title" -> locales/en/feed.yaml, key `title`; nested keys use dots: "feed.cards.outlets")
- t("feed.title") returns the text in the chosen language; if a translation is missing it falls back to
  English, then to the key itself, so a missing string is visible but never crashes the page
- texts can have {placeholders}: t("feed.count", n="1,234")  ->  "1,234 stories"
- names that come from the semantic layer (domains, subtopics, regions, CAMEO event types, countries)
  are translated with name("domain", "Economy"), from locales/<lang>/semantics.yaml
- the language lives in the URL (?lang=ar), so a link keeps its language and a reload does not lose it

Why YAML files and not a library such as gettext? Students (and translators) can open the file, see the
English next to the key, and change a word without touching Python. Arabic is written right-to-left:
prefs.py flips the page direction when the language is Arabic.

Rules for writing page code:
- never put user-visible English in a page; add a key to locales/en/<namespace>.yaml and call t()
- keep keys short and grouped by page: feed.*, trends.*, outlook.*, academy_start.* ...
- data stays data: news headlines, outlet names, SQL and numbers are not translated
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import streamlit as st
import yaml

LOCALES = Path(__file__).resolve().parent / "locales"
LANGS: dict[str, str] = {"en": "English", "ar": "العربية", "de": "Deutsch"}   # code -> name shown in the picker
RTL = {"ar"}                                                                     # languages written right-to-left
DEFAULT = "en"


# ----------------------------------------------------------------------------- the chosen language
def lang() -> str:
    """The language of this page view: ?lang=xx in the URL, else the last choice in this session, else English.

    Why the session fallback? Streamlit clears the URL parameters when the reader moves to another page.
    prefs.bar() writes the language back into the URL on every run, so links and reloads keep it.
    """
    code = st.query_params.get("lang") or st.session_state.get("_lang") or DEFAULT
    return code if code in LANGS else DEFAULT


def set_lang(code: str) -> None:
    """Remember a new language in the URL (st.query_params survives reruns, page changes and reloads)."""
    if code in LANGS:
        st.query_params["lang"] = code


def is_rtl() -> bool:
    return lang() in RTL


# ----------------------------------------------------------------------------- loading the YAML files
def _namespace(code: str, namespace: str) -> dict[str, Any]:
    """One locale file. A missing file is an empty dictionary (English fallback).

    The file's modification time is part of the cache key, so an edited translation shows on the next rerun
    without restarting the app (handy while reviewing translations).
    """
    path = LOCALES / code / f"{namespace}.yaml"
    mtime = path.stat().st_mtime if path.exists() else 0.0
    return _read(path, mtime)


@lru_cache(maxsize=512)
def _read(path: Path, mtime: float) -> dict[str, Any]:
    """Parse one YAML file; cached per (path, modification time). mtime 0 = the file does not exist."""
    if not mtime:
        return {}
    with path.open(encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def _lookup(code: str, key: str) -> Any:
    """'feed.cards.outlets' -> locales/<code>/feed.yaml -> ['cards']['outlets'], or None if absent."""
    namespace, _, path = key.partition(".")
    node: Any = _namespace(code, namespace)
    for part in path.split(".") if path else []:
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


# ----------------------------------------------------------------------------- the two functions pages use
def t(key: str, **values: Any) -> str:
    """The text for `key` in the chosen language, with {placeholders} filled in.

    Falls back to English, then to the key itself (so a missing translation shows up during review).
    """
    text = _lookup(lang(), key)
    if not isinstance(text, str):
        text = _lookup(DEFAULT, key)
    if not isinstance(text, str):
        return key
    try:
        return text.format(**values) if values else text
    except (KeyError, IndexError, ValueError):       # a translator dropped a placeholder: show the text as is
        return text


def tl(key: str) -> list[Any]:
    """A translated LIST (for example quiz options or bullet points), English as fallback."""
    items = _lookup(lang(), key)
    if not isinstance(items, list):
        items = _lookup(DEFAULT, key)
    return items if isinstance(items, list) else []


def tl_dict(key: str) -> dict[str, Any]:
    """A translated MAPPING (for example one Academy section with its three levels), English as fallback."""
    node = _lookup(lang(), key)
    if not isinstance(node, dict):
        node = _lookup(DEFAULT, key)
    return node if isinstance(node, dict) else {}


def name(kind: str, value: str) -> str:
    """Translate a name from the semantic layer: name('domain', 'Economy') -> 'الاقتصاد' in Arabic.

    kind is one of: domain, subtopic, region, country, cameo, quad, trend. The value is always the ENGLISH NAME
    the warehouse stores (country_name, event_root_name, quad_class_name...), never a code: see semantics.yaml.
    Unknown names come back unchanged, so new YAML entries still show (in English) before they are translated.
    """
    text = _lookup(lang(), f"semantics.{kind}.{value}")
    return text if isinstance(text, str) else value


def date(ts: Any, style: str = "day") -> str:
    """A date in the reader's language. Month and weekday names come from common.yaml (calendar.*).

    style: "day"   -> 'Mon 28 Dec'            (feed cards, captions)
           "long"  -> 'Monday 28 December'    (day headings in the feed)
           "full"  -> '28 Dec 2026'           (periods, history ranges)
           "time"  -> 'Mon 28 Dec, 18:00'     (newest article)
    Python's own strftime would always give English names, whatever the reader chose.
    """
    import pandas as pd  # imported here: i18n stays light for modules that only need t()

    stamp = pd.Timestamp(ts)
    months, months_long = tl("common.calendar.months"), tl("common.calendar.months_long")
    days, days_long = tl("common.calendar.days"), tl("common.calendar.days_long")
    if len(months) != 12 or len(days) != 7 or len(months_long) != 12 or len(days_long) != 7:
        return f"{stamp:%a %d %b}"                   # a broken calendar list in a locale file: plain English
    parts = {"wd": days[stamp.weekday()], "wd_long": days_long[stamp.weekday()], "d": stamp.day,
             "mon": months[stamp.month - 1], "mon_long": months_long[stamp.month - 1], "y": stamp.year,
             "hm": f"{stamp:%H:%M}"}
    # Word order differs per language (German: "Montag, 28. Dezember"), so each locale has its own patterns.
    pattern = t(f"common.calendar.formats.{style}")
    if pattern.startswith("common."):                # no pattern for this style: the English 'day' order
        pattern = DATE_FORMATS.get(style, DATE_FORMATS["day"])
    try:
        return pattern.format(**parts)
    except (KeyError, IndexError, ValueError):
        return DATE_FORMATS["day"].format(**parts)


DATE_FORMATS = {"day": "{wd} {d} {mon}", "long": "{wd_long} {d} {mon_long}", "full": "{d} {mon} {y}",
                "time": "{wd} {d} {mon}, {hm}"}       # English defaults; locales override in common.calendar.formats
