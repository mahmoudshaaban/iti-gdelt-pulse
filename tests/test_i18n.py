"""Translation checks for the News Hub: English, Arabic and German must always be complete and consistent.

    cd iti-gdelt-pulse && .venv/bin/python -m pytest tests/test_i18n.py -q

What is checked, from fast to slow:
1. the locale files: every English namespace has an Arabic and a German twin with the same keys, the same list
   lengths and the same {placeholders}; quiz answers point at a real option; calendars have 12 months / 7 days
2. the Academy content: levelled sections, https links, cross-references to pages and sections that exist,
   Mermaid diagrams with the same node ids in every language
3. the helpers in i18n.py (fallbacks, names, dates), called outside a running page
4. the app itself (Streamlit AppTest): every page renders in en, ar and de with no unresolved key on screen,
   and the language / theme pickers write the URL

Why a test and not a review? A translator who renames one key or drops one {n} breaks a page silently (the app
falls back to English, or shows the raw text). The test names the file and the key, so the fix takes a minute.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
APP_DIR = ROOT / "6-apps" / "newsroom"
LOCALES = APP_DIR / "locales"
APP = str(APP_DIR / "app.py")
for path in (APP_DIR, ROOT / "src"):                   # so `import i18n` and `import pulse` work without a conftest
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from streamlit.testing.v1 import AppTest  # noqa: E402

import i18n  # noqa: E402

LANGS = ["en", "ar", "de"]
OTHERS = ["ar", "de"]
NAMESPACES = sorted(p.stem for p in (LOCALES / "en").glob("*.yaml"))
PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")          # {n}, {when}; not Mermaid's {Decision?}
UNRESOLVED = re.compile(r"^[a-z_]+(\.[a-z0-9_]+)+$")             # what t() returns for a missing key: "feed.cards.x"
LEVELS = ("beginner", "intermediate", "advanced")


def load(code: str, namespace: str) -> Any:
    with (LOCALES / code / f"{namespace}.yaml").open(encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def nav_pages() -> list[str]:
    """The page keys of app.py's menu (NEWS, AGENTS, TRUST, ACADEMY lists), read from the source, not imported."""
    source = (APP_DIR / "app.py").read_text(encoding="utf-8")
    return re.findall(r'\("([a-z_]+)", ":material/', source)


PAGES = nav_pages()


def walk(node: Any, path: str = "") -> list[tuple[str, Any]]:
    """Every (dotted path, value) in a YAML tree, lists included (path 'quiz.0.options.1')."""
    items = [(path, node)]
    if isinstance(node, dict):
        for key, value in node.items():
            items += walk(value, f"{path}.{key}" if path else str(key))
    elif isinstance(node, list):
        for i, value in enumerate(node):
            items += walk(value, f"{path}.{i}" if path else str(i))
    return items


def differences(en: Any, other: Any, path: str = "") -> list[str]:
    """Where `other` does not have the shape of `en`: missing/extra keys, list lengths, types, placeholders."""
    here = path or "<root>"
    if isinstance(en, dict):
        if not isinstance(other, dict):
            return [f"{here}: expected a mapping"]
        problems = [f"{here}.{k}: missing" for k in en if k not in other]
        problems += [f"{here}.{k}: not in English" for k in other if k not in en]
        for key in en:
            if key in other:
                problems += differences(en[key], other[key], f"{path}.{key}" if path else str(key))
        return problems
    if isinstance(en, list):
        if not isinstance(other, list):
            return [f"{here}: expected a list"]
        if len(en) != len(other):
            return [f"{here}: {len(other)} items, English has {len(en)}"]
        problems = []
        for i, (a, b) in enumerate(zip(en, other, strict=True)):
            problems += differences(a, b, f"{path}.{i}")
        return problems
    if isinstance(en, str):
        if not isinstance(other, str):
            return [f"{here}: expected text"]
        if path.endswith(".code") or path == "code":   # Mermaid source: checked by test_mermaid_same_node_ids
            return []
        if set(PLACEHOLDER.findall(en)) != set(PLACEHOLDER.findall(other)):
            return [f"{here}: placeholders {sorted(set(PLACEHOLDER.findall(other)))}, "
                    f"English has {sorted(set(PLACEHOLDER.findall(en)))}"]
        return []
    if type(en) is not type(other):                    # numbers (answer index, level) and booleans keep their type
        return [f"{here}: {type(other).__name__}, English has {type(en).__name__}"]
    return []


# ============================================================================ 1. locale files
@pytest.mark.parametrize("code", LANGS)
def test_every_locale_file_parses(code: str) -> None:
    for path in sorted((LOCALES / code).glob("*.yaml")):
        assert isinstance(yaml.safe_load(path.read_text(encoding="utf-8")), dict), f"{path} is not a mapping"


@pytest.mark.parametrize("code", OTHERS)
@pytest.mark.parametrize("namespace", NAMESPACES)
def test_translation_has_same_keys_lists_and_placeholders(namespace: str, code: str) -> None:
    path = LOCALES / code / f"{namespace}.yaml"
    assert path.exists(), f"missing translation file locales/{code}/{namespace}.yaml"
    problems = differences(load("en", namespace), load(code, namespace))
    assert not problems, f"locales/{code}/{namespace}.yaml:\n  " + "\n  ".join(problems[:40])


@pytest.mark.parametrize("code", LANGS)
def test_no_namespace_without_english(code: str) -> None:
    extra = sorted(p.stem for p in (LOCALES / code).glob("*.yaml") if p.stem not in NAMESPACES)
    assert not extra, f"locales/{code} has files with no English original (the fallback): {extra}"


@pytest.mark.parametrize("code", LANGS)
@pytest.mark.parametrize("namespace", NAMESPACES)
def test_quiz_answers_point_at_an_option(namespace: str, code: str) -> None:
    path = LOCALES / code / f"{namespace}.yaml"
    if not path.exists():
        pytest.skip("translation file missing (reported by the parity test)")
    for where, node in walk(load(code, namespace)):
        if isinstance(node, dict) and "answer" in node and "options" in node:
            answer, options = node["answer"], node["options"]
            assert isinstance(answer, int) and isinstance(options, list) and 0 <= answer < len(options), (
                f"locales/{code}/{namespace}.yaml {where}: answer {answer!r} for {len(options)} options")


@pytest.mark.parametrize("code", LANGS)
def test_calendar_lists(code: str) -> None:
    calendar = load(code, "common")["calendar"]
    assert len(calendar["months"]) == len(calendar["months_long"]) == 12
    assert len(calendar["days"]) == len(calendar["days_long"]) == 7


def test_semantics_cover_the_semantic_layer() -> None:
    """Every domain, subtopic, region and country of 3-semantics/ has a name (keys = the English values)."""
    sem = load("en", "semantics")
    domains = yaml.safe_load((ROOT / "3-semantics" / "domains.yaml").read_text(encoding="utf-8"))["domains"]
    regions = yaml.safe_load((ROOT / "3-semantics" / "regions.yaml").read_text(encoding="utf-8"))["regions"]
    assert set(domains) | {"Unclassified"} <= set(sem["domain"])
    assert {s for d in domains.values() for s in d.get("subtopics", {})} <= set(sem["subtopic"])
    assert set(regions) | {"Other"} <= set(sem["region"])
    assert {n for countries in regions.values() for n in countries.values()} <= set(sem["country"])
    assert {"rising", "steady", "cooling"} <= set(sem["trend"])
    assert len(sem["cameo"]) == 20
    for section, names in sem.items():                 # English repeats the key: the key IS the stored value
        assert all(key == value for key, value in names.items()), f"semantics.{section}: English value != key"


# ============================================================================ 2. Academy content
def sections_of(namespace: str) -> dict[str, Any]:
    """The `sections:` of a page namespace in English ({} if absent or unreadable: the parse test reports that)."""
    try:
        data = load("en", namespace) or {}
    except (OSError, yaml.YAMLError):
        return {}
    return data.get("sections") or {}


ACADEMY_NS = [ns for ns in NAMESPACES if sections_of(ns)]


@pytest.mark.parametrize("code", LANGS)
@pytest.mark.parametrize("namespace", ACADEMY_NS or ["<none>"])
def test_sections_have_three_levels(namespace: str, code: str) -> None:
    if namespace == "<none>":
        pytest.skip("no page has levelled sections yet")
    path = LOCALES / code / f"{namespace}.yaml"
    if not path.exists():
        pytest.skip("translation file missing (reported by the parity test)")
    sections = load(code, namespace).get("sections") or {}
    for sid, section in sections.items():
        assert isinstance(section, dict) and section.get("title"), f"{code}/{namespace} sections.{sid}: no title"
        for level in LEVELS:
            part = section.get(level)
            assert isinstance(part, dict) and str(part.get("body", "")).strip(), (
                f"{code}/{namespace} sections.{sid}.{level}: missing or without body")


@pytest.mark.parametrize("code", LANGS)
@pytest.mark.parametrize("namespace", NAMESPACES)
def test_links_are_https(namespace: str, code: str) -> None:
    path = LOCALES / code / f"{namespace}.yaml"
    if not path.exists():
        pytest.skip("translation file missing (reported by the parity test)")
    for where, node in walk(load(code, namespace)):
        if isinstance(node, dict) and "url" in node:          # "Learn more" links, reading lists ...
            assert str(node["url"]).startswith("https://"), f"{code}/{namespace} {where}: {node['url']!r}"


@pytest.mark.parametrize("namespace", NAMESPACES)
def test_cross_references_point_at_existing_pages_and_sections(namespace: str) -> None:
    """see_also, diagram links, glossary terms...: any {page: ..., section: ...} must lead somewhere real."""
    for where, node in walk(load("en", namespace)):
        if not (isinstance(node, dict) and "page" in node):
            continue
        page = str(node["page"])
        assert page in PAGES, f"en/{namespace} {where}: page {page!r} is not in app.py's menu"
        if node.get("section"):
            assert str(node["section"]) in sections_of(page), (
                f"en/{namespace} {where}: section {node['section']!r} not found in locales/en/{page}.yaml")


def mermaid_ids(code: str) -> list[str]:
    """The node ids of a Mermaid diagram, roughly: the token right before a shape bracket [ ( { .

    Labels are removed first (quoted text, then bracket contents, innermost first), so a word inside a label
    such as "Loop (run_agent)" is not mistaken for an id.
    """
    text = re.sub(r'"[^"]*"', "", code)                      # quoted labels: A["Bronze (raw)"]
    innermost = re.compile(r"\[[^\[\](){}]*\]|\([^\[\](){}]*\)|\{[^\[\](){}]*\}")   # a bracket with no bracket inside
    while innermost.search(text):
        text = innermost.sub("§", text)                       # A[GDELT (raw)] -> A[GDELT §] -> A§
    return sorted(set(re.findall(r"([A-Za-z_][A-Za-z0-9_]*)\s*§", text)))


@pytest.mark.parametrize("code", OTHERS)
@pytest.mark.parametrize("namespace", NAMESPACES)
def test_mermaid_same_node_ids(namespace: str, code: str) -> None:
    """Translators change only the labels: the node ids, the line count and the diagram type stay identical."""
    path = LOCALES / code / f"{namespace}.yaml"
    if not path.exists():
        pytest.skip("translation file missing (reported by the parity test)")
    other = dict(walk(load(code, namespace)))
    for where, node in walk(load("en", namespace)):
        if not (where.endswith(".code") and isinstance(node, str)) or not isinstance(other.get(where), str):
            continue
        en_lines, tr_lines = node.strip().splitlines(), other[where].strip().splitlines()
        assert en_lines[0].split()[0] == tr_lines[0].split()[0], f"{code}/{namespace} {where}: diagram type differs"
        assert len(en_lines) == len(tr_lines), f"{code}/{namespace} {where}: {len(tr_lines)} lines, English {len(en_lines)}"
        assert mermaid_ids(node) == mermaid_ids(other[where]), f"{code}/{namespace} {where}: node ids differ"


# ============================================================================ 3. i18n helpers (no page needed)
@pytest.fixture
def language(monkeypatch: pytest.MonkeyPatch):
    """Set the language the helpers see, without a running Streamlit page."""
    def use(code: str) -> None:
        monkeypatch.setattr(i18n, "lang", lambda: code)
    return use


def test_t_falls_back_to_english_then_to_the_key(language, monkeypatch: pytest.MonkeyPatch) -> None:
    language("de")
    assert i18n.t("common.nav.trends") == load("de", "common")["nav"]["trends"]
    real = i18n._lookup
    monkeypatch.setattr(i18n, "_lookup", lambda code, key: None if code == "de" else real(code, key))
    assert i18n.t("common.nav.feed") == "Latest news"                 # German missing -> English
    assert i18n.t("common.no_such.key") == "common.no_such.key"       # missing everywhere -> the key itself
    assert i18n.t("common.words.min_ago", n=5) == "5 min ago"
    assert i18n.t("common.words.min_ago", wrong=5) == "{n} min ago"   # a wrong placeholder never crashes


def test_name_translates_and_returns_unknown_values(language) -> None:
    language("ar")
    assert i18n.name("domain", "Economy") == "الاقتصاد"
    assert i18n.name("country", "Germany") == "ألمانيا"
    assert i18n.name("domain", "Not a domain") == "Not a domain"
    assert i18n.name("nokind", "Economy") == "Economy"
    language("de")
    assert i18n.name("trend", "rising") == "steigend"


@pytest.mark.parametrize(("code", "style", "expected"), [
    ("en", "day", "Mon 28 Dec"), ("en", "long", "Monday 28 December"), ("en", "full", "28 Dec 2026"),
    ("en", "time", "Mon 28 Dec, 18:00"), ("de", "long", "Montag, 28. Dezember"), ("de", "day", "Mo., 28. Dez."),
    ("ar", "full", "28 ديسمبر 2026"),
])
def test_date_styles(language, code: str, style: str, expected: str) -> None:
    language(code)
    assert i18n.date("2026-12-28 18:00", style) == expected


# ============================================================================ 4. the app (AppTest, slower)
TEXT_ELEMENTS = ("title", "header", "subheader", "markdown", "caption", "button", "info", "warning", "success", "error",
                 "metric", "expander", "tabs", "selectbox", "multiselect", "radio", "text_input", "toggle", "checkbox")


def keys_on_screen(at: AppTest) -> list[str]:
    """Texts that look like an untranslated key ('feed.cards.outlets') and start with a real namespace."""
    known = set(NAMESPACES) | set(PAGES) | {"common", "semantics", "learning"}
    found = []
    for kind in TEXT_ELEMENTS:
        for element in getattr(at, kind, []):
            text = str(getattr(element, "label", None) or getattr(element, "value", "") or "").strip()
            if UNRESOLVED.match(text) and text.split(".")[0] in known:
                found.append(f"{kind}: {text}")
    return found


@pytest.fixture(scope="module")
def warehouse() -> None:
    from pulse.apps import local
    local.ensure_warehouse()


@pytest.fixture
def laptop_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PULSE_PUBLIC_DEMO", raising=False)
    monkeypatch.delenv("PULSE_EDITION", raising=False)  # the default edition from 3-semantics/editions.yaml
    sys.modules.pop("ui", None)                        # ui.py reads the variable on import


@pytest.fixture
def widget_language(monkeypatch: pytest.MonkeyPatch):
    """Work around an AppTest limitation, for selectboxes whose format_func calls t().

    Before each run, AppTest re-formats the current value of every selectbox with its format_func to find the
    option, but it does so in the TEST thread, where st.query_params and st.session_state do not work. There
    i18n.lang() falls back to English, so "World" no longer matches the German option "Welt" and AppTest raises
    ValueError. Outside a script run we answer with the language under test; inside the app nothing changes.
    """
    from streamlit.runtime.scriptrunner import get_script_run_ctx

    real = i18n.lang

    def use(code: str) -> None:
        monkeypatch.setattr(i18n, "lang", lambda: real() if get_script_run_ctx() else code)
    return use


def start(code: str, widget_language=None, edition: str | None = None) -> AppTest:
    if widget_language:
        widget_language(code)
    at = AppTest.from_file(APP, default_timeout=120)
    at.query_params["lang"] = code                     # every language works by URL, also one the edition does not list
    if edition:
        at.query_params["edition"] = edition
    at.run()
    return at


@pytest.mark.parametrize("code", LANGS)
@pytest.mark.parametrize("page", PAGES)
def test_every_page_renders_translated(warehouse, laptop_mode, widget_language, page: str, code: str) -> None:
    from pulse.core import editions

    hidden = page in editions.get().hide_pages                # e.g. the Events radar: only in the world edition
    at = start(code, widget_language, edition="world" if hidden else None)
    at.switch_page(f"views/{page}.py").run()
    assert not at.exception, f"{page} [{code}]: {[e.value for e in at.exception]}"
    leftovers = keys_on_screen(at)
    assert not leftovers, f"{page} [{code}] shows untranslated keys: {leftovers[:15]}"


def test_language_survives_a_page_change(warehouse, laptop_mode, widget_language) -> None:
    at = start("de", widget_language)
    at.query_params.clear()                            # what Streamlit does in the browser on a page change
    at.switch_page("views/data_trust.py").run()
    assert not at.exception
    assert at.session_state["_lang"] == "de"
    assert at.query_params.get("lang") in ("de", ["de"])                    # prefs.bar() wrote it back
    assert load("de", "common")["sidebar"]["agent_mode"] in [s.value for s in at.sidebar.subheader]


def test_theme_control_writes_the_url(warehouse, laptop_mode) -> None:
    at = start("en")
    theme = next(w for w in at.get("button_group") if w.key == "_theme")
    theme.set_value("Dark").run()
    assert at.query_params.get("theme") in ("dark", ["dark"])


def test_language_control_writes_the_url(warehouse, laptop_mode) -> None:
    at = start("en")
    picker = next(w for w in at.get("button_group") if w.key == "_lang")
    picker.set_value("ar").run()                       # the default edition offers en and ar (de works by URL)
    assert at.query_params.get("lang") in ("ar", ["ar"])
    assert not at.exception


@pytest.mark.parametrize("code", LANGS)
def test_level_choice_opens_sections_and_survives_other_pages(warehouse, laptop_mode, widget_language, code: str) -> None:
    """Picking a level marks that tab in every section, and the choice outlives a visit to a page without the picker."""
    at = start(code, widget_language)
    at.switch_page("views/academy_foundations.py").run()
    picker = next(w for w in at.get("button_group") if w.key == "_level_top")
    picker.set_value("advanced").run()
    assert not at.exception
    assert at.session_state["level"] == "advanced" and at.query_params.get("level") in ("advanced", ["advanced"])
    side = next(w for w in at.sidebar.get("button_group") if w.key == "_level_side")
    assert side.value == "advanced"                    # the sidebar picker shows the same choice
    advanced = load(code, "learning")["levels"]["advanced"]
    marked = [tab.label for tab in at.tabs if tab.label.endswith("✓")]
    assert marked and all(advanced in label for label in marked)

    at.query_params.clear()                            # a page change in the browser empties the URL
    at.switch_page("views/feed.py").run()
    at.query_params.clear()
    at.switch_page("views/academy_ontology.py").run()
    assert not at.exception
    assert next(w for w in at.get("button_group") if w.key == "_level_top").value == "advanced"


# ============================================================================ 5. Learning progress (progress.py)
def test_progress_catalogue_is_stable_and_not_empty() -> None:
    """The catalogue has every kind of item, unique ids, the same order twice, and a bit order that only grows."""
    import progress

    first, second = progress.all_items(), progress.all_items()
    ids = [item.id for item in first]
    assert ids and ids == [item.id for item in second] and ids == sorted(ids)
    assert len(ids) == len(set(ids))
    assert set(progress.KINDS) <= {item.kind for item in first}
    pinned = progress.frozen_ids()
    assert pinned and progress.order()[:len(pinned)] == pinned       # new items only ever go at the end
    sample = set(ids[::7])
    assert progress.decode(progress.encode(sample)) == sample        # the ?p= parameter round-trips
    assert progress.decode("not base64 at all!") == set()            # a damaged link never breaks the page


def test_ticked_item_survives_a_page_change(warehouse, laptop_mode, widget_language) -> None:
    """Tick a section, change pages (the browser empties the URL), reload from the link: the tick is still there."""
    item, key = "s:academy_foundations.medallion", "_pg_sec_s:academy_foundations.medallion"
    at = start("en", widget_language)
    at.switch_page("views/academy_foundations.py").run()
    next(w for w in at.checkbox if w.key == key).check().run()
    assert not at.exception
    code = at.query_params.get("p")
    code = code[0] if isinstance(code, list) else code
    assert code and item in at.session_state["progress"]

    at.query_params.clear()                            # a page change in the browser empties the URL
    at.switch_page("views/feed.py").run()
    at.query_params.clear()
    at.switch_page("views/academy_roadmap.py").run()
    assert not at.exception
    assert item in at.session_state["progress"]
    assert at.query_params.get("p") in (code, [code])  # written back by the Academy page

    fresh = AppTest.from_file(APP, default_timeout=120)   # a reload or a shared link: a new session, only the URL
    fresh.query_params["lang"] = "en"
    fresh.query_params["p"] = code
    fresh.run()
    fresh.switch_page("views/academy_foundations.py").run()
    assert not fresh.exception
    assert next(w for w in fresh.checkbox if w.key == key).value
