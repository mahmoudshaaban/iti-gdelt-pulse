"""Editions: one warehouse, two versions of the News Hub (3-semantics/editions.yaml). Offline, no API calls.

    cd iti-gdelt-pulse && .venv/bin/python -m pytest tests/test_editions.py -q

Covers: the config loads and PULSE_EDITION picks the edition; the focus rule on fixed titles (true and false positives);
the build marks in_focus and origin (a world copy wins over a focus copy); queries.article_where() adds the edition's
condition; the app in both editions (the Events radar hidden in ai_data, open with ?edition=world); the language switcher
shows English and Arabic while German still works by URL.
"""
from __future__ import annotations

import io
import shutil
import sys
import zipfile
from pathlib import Path

import duckdb
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "6-apps" / "newsroom"))

from streamlit.testing.v1 import AppTest  # noqa: E402

from pulse.apps import local  # noqa: E402
from pulse.core import editions  # noqa: E402
from pulse.core.config import SAMPLE_DIR  # noqa: E402
from pulse.core.gdelt import GKG_COLUMNS  # noqa: E402
from pulse.pipelines import build as pipeline  # noqa: E402
from pulse.pipelines import fetch, ingest  # noqa: E402

APP = str(ROOT / "6-apps" / "newsroom" / "app.py")


# ----------------------------------------------------------------------------- config
def test_editions_config_loads_with_a_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(editions.ENV_VAR, raising=False)
    assert set(editions.names()) >= {"ai_data", "world"}
    ai = editions.get()
    assert ai.name == "ai_data" and ai.article_sql("a") == "a.in_focus"
    assert "events_radar" in ai.hide_pages and ai.trend_domain == "Technology"
    assert ai.sample is not None and editions.sample_dir(ai) == ROOT / "data" / "sample_focus"
    world = editions.get("world")
    assert world.hide_pages == () and world.trend_domain is None and world.article_sql("f") == "f.origin = 'world'"
    assert editions.get("no-such-edition").name == "ai_data"            # unknown name: the default


def test_env_var_picks_the_edition(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(editions.ENV_VAR, "world")
    assert editions.get().name == "world"
    monkeypatch.setenv(editions.ENV_VAR, "typo")
    assert editions.get().name == "ai_data"                              # a wrong value never breaks the app


def test_german_is_hidden_from_the_default_edition_but_kept_in_world() -> None:
    assert editions.get("ai_data").languages == ("en", "ar")
    assert "de" in editions.get("world").languages


# ----------------------------------------------------------------------------- the focus rule
@pytest.mark.parametrize("title", [
    "New AI model beats benchmarks", "OpenAI releases a new reasoning model", "Nvidia shares rise on chip demand",
    "Anthropic's Claude gets a desktop app", "Google adds safeguards to Gemini AI models", "Databricks raises $10 billion",
    "Why every company needs a data platform", "Knowledge graphs and ontologies for enterprise search",
    "Agentic AI will reshape telecoms", "Ransomware attack hits hospital", "Kentucky bill on data center guardrails",
])
def test_focus_rule_true_positives(title: str) -> None:
    assert editions.matches(title, "https://example.com/news/1")


@pytest.mark.parametrize("title,url", [
    ("Claude Makelele named new coach", "https://example.com/sport/makelele"),          # Claude the first name
    ("Gemini horoscope for today", "https://example.com/horoscope/gemini"),            # the star sign
    ("Ai Weiwei opens a new exhibition", "https://example.com/arts/weiwei"),           # 'Ai' as a name (not upper-case AI)
    ("Incontro ai vertici del governo", "https://example.it/politica/incontro-ai-vertici"),   # Italian 'ai' = 'to the'
    ("Snowfall closes schools across the state", "https://example.com/weather/snow"),
    ("Data shows inflation cooled in December", "https://example.com/economy/inflation"),
])
def test_focus_rule_false_positives(title: str, url: str) -> None:
    assert not editions.matches(title, url)


def test_focus_rule_uses_themes_but_not_the_broad_ict_theme() -> None:
    assert editions.matches("Quarterly results", "https://example.com/x", "TECH_BIGDATA;ECON_STOCKMARKET")
    assert not editions.matches("Radio playlist", "https://example.com/x", "WB_133_INFORMATION_AND_COMMUNICATION_TECHNOLOGIES")


# ----------------------------------------------------------------------------- the build: in_focus and origin
def _gkg_row(record_id: str, url: str, title: str, when: str = "20261230000000") -> str:
    cols = [""] * len(GKG_COLUMNS)
    values = {"GKGRECORDID": record_id, "V21DATE": when, "V2SourceCollectionIdentifier": "1",
              "V2SourceCommonName": "example.com", "V2DocumentIdentifier": url, "V15Tone": "1.5",
              "V2ExtrasXML": f"<PAGE_TITLE>{title}</PAGE_TITLE>"}
    for name, value in values.items():
        cols[GKG_COLUMNS.index(name)] = value
    return "\t".join(cols)


def _write_zip(path: Path, rows: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(path.name.removesuffix(".zip"), "\n".join(rows) + "\n")
    path.write_bytes(buf.getvalue())


def test_build_marks_in_focus_and_origin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A focus-sample file adds on-topic rows with origin 'focus'; a URL also in the world sample stays 'world'."""
    slot = "20261230000000"
    sample = tmp_path / "sample"
    for feed, suffix in (("events", ".export.CSV.zip"), ("gkg", ".gkg.csv.zip")):
        (sample / feed).mkdir(parents=True)
        shutil.copy(SAMPLE_DIR / feed / f"{slot}{suffix}", sample / feed)
    _, rows, _ = ingest.read_rows(sample / "gkg" / f"{slot}.gkg.csv.zip")
    web = GKG_COLUMNS.index("V2SourceCollectionIdentifier")
    world_url = next(r[GKG_COLUMNS.index("V2DocumentIdentifier")] for r in rows if r[web] == "1")
    focus = tmp_path / "sample_focus"
    _write_zip(focus / "gkg" / f"{slot}.focus.gkg.csv.zip", [
        _gkg_row("F-1", "https://example.com/tech/new-ai-model", "New AI model released"),
        _gkg_row("F-2", world_url, "OpenAI copy of a world article"),          # same URL as a world row
    ])
    monkeypatch.setattr(pipeline, "SAMPLE_DIR", sample)
    monkeypatch.setattr(pipeline, "ONLINE_DIR", tmp_path / "online")
    monkeypatch.setattr(pipeline, "FAULTS_DIR", tmp_path / "faults")
    monkeypatch.setattr(pipeline.editions, "sample_dirs", lambda: [focus])
    db = tmp_path / "wh.duckdb"
    result = pipeline.build(db)
    q = result["quality"]
    assert [e["id"] for e in q["errors"] + q["warnings"]] == []             # the edition checks pass too
    con = duckdb.connect(str(db), read_only=True)
    row = con.execute("SELECT in_focus, origin FROM gold.fct_articles WHERE url = 'https://example.com/tech/new-ai-model'").fetchone()
    assert row == (True, "focus")
    assert con.execute("SELECT origin FROM gold.fct_articles WHERE url = ?", [world_url]).fetchone()[0] == "world"
    # the world edition's daily counts ignore the focus rows
    live = con.execute("SELECT articles FROM gold.fct_topic_daily WHERE day = '2026-12-30' AND domain = 'All'").fetchone()[0]
    world = con.execute("SELECT COUNT(*) FROM gold.fct_articles "
                        "WHERE origin = 'world' AND published_date = '2026-12-30'").fetchone()[0]
    assert live == world
    con.close()


def test_focus_line_keeps_only_on_topic_web_rows() -> None:
    assert fetch.focus_line(_gkg_row("1", "https://example.com/a", "Nvidia unveils new AI chips"))
    assert not fetch.focus_line(_gkg_row("2", "https://example.com/b", "Local team wins the cup"))
    assert not fetch.focus_line(_gkg_row("3", "https://example.com/c", "OpenAI news").replace("\t1\t", "\t2\t", 1))


# ----------------------------------------------------------------------------- queries.article_where
@pytest.fixture()
def queries_module(monkeypatch: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]
    import queries

    def pick(name: str) -> None:
        monkeypatch.setattr(queries, "edition", lambda: editions.get(name))
    return queries, pick


def test_article_where_adds_the_edition_clause(queries_module) -> None:  # type: ignore[no-untyped-def]
    queries, pick = queries_module
    pick("ai_data")
    where, params = queries.article_where(queries.Filters())
    assert where == "a.in_focus" and params == []
    pick("world")
    where, params = queries.article_where(queries.Filters(keyword="x"))
    assert where.startswith("a.origin = 'world' AND ") and params == ["x", "x", "x"]


# ----------------------------------------------------------------------------- the app in both editions
@pytest.fixture(scope="module")
def warehouse() -> None:
    local.ensure_warehouse()


def start(monkeypatch: pytest.MonkeyPatch, edition: str | None = None, url_edition: str | None = None,
          page: str | None = None, lang: str | None = None) -> AppTest:
    monkeypatch.delenv("PULSE_PUBLIC_DEMO", raising=False)
    if edition:
        monkeypatch.setenv(editions.ENV_VAR, edition)
    else:
        monkeypatch.delenv(editions.ENV_VAR, raising=False)
    at = AppTest.from_file(APP, default_timeout=120)
    if url_edition:
        at.query_params["edition"] = url_edition
    if lang:
        at.query_params["lang"] = lang
    at.run()
    if page:
        at.switch_page(f"views/{page}.py").run()
    assert not at.exception, [e.value for e in at.exception]
    return at


@pytest.mark.parametrize("page", ["feed", "explore", "trends", "outlook", "world_map", "knowledge_graph"])
@pytest.mark.parametrize("how", ["default", "env_world", "url_world"])
def test_main_pages_render_in_both_editions(warehouse, monkeypatch: pytest.MonkeyPatch, page: str, how: str) -> None:
    start(monkeypatch, edition="world" if how == "env_world" else None,
          url_edition="world" if how == "url_world" else None, page=None if page == "feed" else page)


def test_ai_data_edition_hides_the_events_radar_and_says_its_name(warehouse, monkeypatch: pytest.MonkeyPatch) -> None:
    at = start(monkeypatch)
    assert at.title[0].value == "Latest AI & data news"
    assert any("AI & data edition" in c.value for c in at.sidebar.caption)
    with pytest.raises(ValueError, match="Could not find a navigation page"):   # not in the menu
        at.switch_page("views/events_radar.py")


def test_world_edition_by_url_shows_the_events_radar_and_keeps_it(warehouse, monkeypatch: pytest.MonkeyPatch) -> None:
    at = start(monkeypatch, url_edition="world")
    assert at.title[0].value == "Latest world news"
    at.query_params.clear()                                                 # what Streamlit does on a page change
    at.switch_page("views/events_radar.py").run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.session_state["_edition"] == "world"
    assert at.query_params.get("edition") in ("world", ["world"])           # prefs.bar() wrote it back


def test_ai_data_feed_is_on_topic(warehouse, monkeypatch: pytest.MonkeyPatch) -> None:
    """Every story card of the AI & data feed matches the focus rule."""
    import queries

    monkeypatch.setattr(queries, "edition", lambda: editions.get("ai_data"))
    feed = queries.feed(queries.Filters(), 40)
    assert len(feed) > 0
    con = duckdb.connect(str(local.WAREHOUSE), read_only=True)
    ids = list(feed.article_id)
    off = con.execute(f"SELECT COUNT(*) FROM gold.fct_articles WHERE article_id IN ({', '.join('?' for _ in ids)}) "
                      "AND NOT in_focus", ids).fetchone()[0]
    con.close()
    assert off == 0


def test_language_switcher_shows_en_and_ar_but_german_works_by_url(warehouse, monkeypatch: pytest.MonkeyPatch) -> None:
    at = start(monkeypatch)
    assert list(at.segmented_control(key="_lang").options) == ["English", "العربية"]
    at = start(monkeypatch, lang="de")
    assert at.title[0].value == "Neueste Nachrichten zu KI & Daten"           # the page is German
    assert "Deutsch" in at.segmented_control(key="_lang").options            # shown while it is the language in use
    at = start(monkeypatch, url_edition="world")
    assert "Deutsch" in at.segmented_control(key="_lang").options            # the world edition lists all three
