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

import re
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
    rtl = lang() in RTL and _lookup(lang(), key) is not None     # isolate only real Arabic texts, not English fallbacks
    if rtl:
        text = isolate_ltr(text)
        values = {k: f"{FSI}{v}{PDI}" for k, v in values.items()}  # a number or a name keeps its own direction
    try:
        return text.format(**values) if values else text
    except (KeyError, IndexError, ValueError):       # a translator dropped a placeholder: show the text as is
        return text


# ----------------------------------------------------------------------------- Arabic: right-to-left done right
# In a right-to-left sentence, an English word or a number with a sign ("+5%", "UTC 18:00", "GDELT Pulse") is
# reordered by the browser's bidi algorithm and the sentence reads wrong. The fix is the Unicode way: wrap each
# left-to-right run in an invisible "isolate", so it is laid out on its own, left to right, and sits correctly in
# the Arabic sentence. Done here, once, so no translator has to type invisible characters.
LRI, FSI, PDI = "\u2066", "\u2068", "\u2069"     # left-to-right isolate, first-strong isolate, pop isolate
# Parts that must stay byte-for-byte: ```fenced blocks```, `code`, link targets ](url), HTML tags, {placeholders},
# bare URLs, HTML entities
# (&#9650;) and runs that are already isolated (so bidi() on a text that contains a t() result changes nothing twice).
_PROTECTED = re.compile(r"```[\s\S]*?```|`[^`]*`|\]\([^)]*\)|<[^>]+>|\{[^{}]*\}|https?://[^\s)]+|&#?\w+;|[\u2066-\u2068][^\u2066-\u2069]*\u2069")
# A left-to-right run: Latin letters or digits, optionally signed or led by a trend arrow ("▲ 31%" stays one unit),
# with the punctuation that lives inside such runs.
_LTR_RUN = re.compile(r"(?:[▲▼] ?)?[+\-−]?[A-Za-z0-9](?:[A-Za-z0-9 .,:;/_\-+%#&'’]*[A-Za-z0-9%/])?")


def whole(text: Any) -> str:
    """For one short mixed title ("Fundamentals of Data Engineering (O'Reilly)"): on an Arabic page, isolate it as a
    single unit whose direction follows its first letter, so its words and brackets keep their order."""
    plain = str(text).translate({ord(c): None for c in (LRI, FSI, PDI)})
    return f"{FSI}{plain}{PDI}" if lang() in RTL else plain


def bidi(text: Any) -> str:
    """For texts a page puts together itself ("Energy ▲ 31%"): on an Arabic page, isolate the English / number runs.

    t(), tl() and tl_dict() already do this for texts from the locale files; data (headlines) needs dir="auto" instead.
    """
    return isolate_ltr(str(text)) if lang() in RTL else str(text)


# Fields that are machine values, not reading text: never touch them (Mermaid code, links, ids, levels).
_MACHINE_KEYS = {"code", "url", "page", "section", "kind", "level", "id", "anchor", "answer", "height"}


def _isolate_tree(node: Any, key: str | None = None) -> Any:
    """isolate_ltr() on every reading text in a list / dictionary from a locale file; machine fields unchanged."""
    if key in _MACHINE_KEYS:
        return node
    if isinstance(node, str):
        return isolate_ltr(node)
    if isinstance(node, list):
        return [_isolate_tree(item, key) for item in node]
    if isinstance(node, dict):
        return {k: _isolate_tree(v, k) for k, v in node.items()}
    return node


def isolate_ltr(text: str) -> str:
    """Wrap every English / number run of an Arabic text in a left-to-right isolate (code spans included)."""
    out, last = [], 0
    for match in _PROTECTED.finditer(text):
        out.append(_LTR_RUN.sub(lambda m: f"{LRI}{m.group(0)}{PDI}", text[last:match.start()]))
        piece = match.group(0)
        inline_code = piece.startswith("`") and not piece.startswith("```")      # a fenced block stays as it is
        out.append(f"{LRI}{piece}{PDI}" if inline_code else piece)               # code reads left to right too
        last = match.end()
    out.append(_LTR_RUN.sub(lambda m: f"{LRI}{m.group(0)}{PDI}", text[last:]))
    return "".join(out)


def tl(key: str) -> list[Any]:
    """A translated LIST (for example quiz options or bullet points), English as fallback."""
    items = _lookup(lang(), key)
    if isinstance(items, list):
        return _isolate_tree(items) if lang() in RTL else items
    items = _lookup(DEFAULT, key)
    return items if isinstance(items, list) else []


def tl_dict(key: str) -> dict[str, Any]:
    """A translated MAPPING (for example one Academy section with its three levels), English as fallback."""
    node = _lookup(lang(), key)
    if isinstance(node, dict):
        return _isolate_tree(node) if lang() in RTL else node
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
