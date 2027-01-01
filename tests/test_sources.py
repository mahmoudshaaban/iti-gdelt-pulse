"""Domain sources next to GDELT (3-semantics/sources.yaml, src/pulse/pipelines/sources.py). Offline, no network.

    cd iti-gdelt-pulse && .venv/bin/python -m pytest tests/test_sources.py -q

Covers: each parser on a small fixture (tests/fixtures/sources/), HTML stripping and the 300-character summary, URL
clean-up, the polite fetch loop (a failing source never stops the others, a throttle is retried, a failed fetch keeps
the previous file), the bronze ledger, the build (source column, de-duplication by URL across sources, in_focus per
kind, Technology subtopics), the world edition unchanged, and the Feed's source badge and pills in the ai_data edition.
"""
from __future__ import annotations

import datetime as dt
import json
import shutil
import sys
from pathlib import Path

import duckdb
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from streamlit.testing.v1 import AppTest  # noqa: E402

from pulse.apps import local  # noqa: E402
from pulse.core import editions  # noqa: E402
from pulse.core.config import SAMPLE_DIR  # noqa: E402
from pulse.core.gdelt import GKG_COLUMNS  # noqa: E402
from pulse.pipelines import build as pipeline  # noqa: E402
from pulse.pipelines import ingest  # noqa: E402
from pulse.pipelines import sources as src  # noqa: E402
from pulse.semantics import ontology  # noqa: E402

FIX = ROOT / "tests" / "fixtures" / "sources"
APP = str(ROOT / "6-apps" / "newsroom" / "app.py")
WORLD_ARTICLES = 10_019          # the original world sample: the world edition must keep exactly these articles


def fixture(name: str, **replace: str) -> bytes:
    text = (FIX / name).read_text(encoding="utf-8")
    for key, value in replace.items():
        text = text.replace(key, value)
    return text.encode("utf-8")


# ----------------------------------------------------------------------------- the config
def test_config_lists_every_kind_with_valid_subtopics() -> None:
    assert {r[0] for r in src.kind_rows()} == set(src.ALL_SOURCES)
    assert all(focus in ("always", "rule") for _, _, focus, _, _, _ in src.kind_rows())
    assert dict((r[0], r[2]) for r in src.kind_rows())["gdelt_doc"] == "rule"      # noisy keyword search: the rules decide
    tech = set(ontology.subtopic_names("Technology"))
    assert {sub for _, sub, _ in src.subtopic_rows()} <= tech
    assert sum(1 for kind, _, _ in src.subtopic_rows() if kind == "default") == 1
    assert 10 <= len(src.kind("rss")["feeds"]) <= 15
    assert all(f["url"].startswith("https://") for f in src.kind("rss")["feeds"])
    ua = src.load()["user_agent"]
    assert "@" not in ua and "teaching-demo" in ua                       # generic, no personal data


# ----------------------------------------------------------------------------- cleaning
def test_strip_html_removes_tags_scripts_and_entities() -> None:
    assert src.strip_html("&lt;p&gt;A <em>short</em> &amp; sweet\n teaser&lt;/p&gt;<script>alert(1)</script>") == \
        "A short & sweet teaser"
    assert src.strip_html(None) == ""


def test_summary_is_cut_at_300_characters_on_a_word() -> None:
    text = "word " * 200
    short = src.shorten(text.strip(), 300)
    assert len(short) <= 300 and short.endswith("…") and not short[:-1].endswith(" ")
    assert src.shorten("short", 300) == "short"
    item = src.make_item("https://x.org/a", "T", "2026-12-28T00:00:00Z", summary="<p>" + "abc " * 500 + "</p>")
    assert item is not None and len(item["summary"]) <= src.summary_max() == 300


def test_canonical_url_and_dates() -> None:
    assert src.canonical_url("https://WWW.Example.com/a?utm_source=x&id=7#top") == "https://www.example.com/a?id=7"
    assert src.canonical_url("javascript:alert(1)") == "" and src.canonical_url("/relative") == ""
    assert src.to_utc("Tue, 29 Dec 2026 14:30:00 +0100") == "2026-12-29 13:30:00"
    assert src.to_utc("2026-12-27T08:15:00Z") == "2026-12-27 08:15:00"
    assert src.to_utc("20261229T121500Z") == "2026-12-29 12:15:00"
    assert src.to_utc("not a date") == ""


# ----------------------------------------------------------------------------- parsers
def test_rss_parser_keeps_metadata_never_the_article_text() -> None:
    items = src.parse_rss(fixture("rss.xml", LONGTEXT="long description " * 60))
    assert [i["title"] for i in items] == ["Building a lakehouse with Delta & DuckDB", "Agentic AI patterns for data teams",
                                            "An old post outside the window"]      # script link and dateless item dropped
    first = items[0]
    assert first["url"] == "https://www.blog.example.com/posts/lakehouse?id=7"
    assert first["published"] == "2026-12-29 13:30:00" and first["author"] == "Jane Doe"
    assert first["tags"] == ["Data Engineering", "Lakehouse"] and first["outlet"] == "blog.example.com"
    assert first["summary"] == "A short teaser about medallion layers."
    assert len(items[1]["summary"]) <= 300
    assert "FULL ARTICLE TEXT" not in json.dumps(items)


def test_atom_parser_uses_summary_not_content() -> None:
    (item,) = src.parse_rss(fixture("atom.xml"))
    assert item["url"] == "https://kg.example.org/ontology-semantic-layer" and item["published"] == "2026-12-27 08:15:00"
    assert item["author"] == "Ada Example" and item["tags"] == ["ontology", "knowledge graph"]
    assert item["summary"] == "How an ontology keeps metrics consistent." and "FULL ARTICLE" not in json.dumps(item)


def test_hn_parser_points_floor_and_discussion_link() -> None:
    items = src.parse_hn(fixture("hn.json"), {"id": "mcp", "min_points": 10})
    assert [i["score"] for i in items] == [312, 45]
    assert items[0]["url"] == "https://github.com/example/duckdb-mcp" and items[0]["comments"] == 87
    assert items[0]["discussion_url"] == "https://news.ycombinator.com/item?id=4000001"
    assert items[1]["url"] == items[1]["discussion_url"]                 # Ask HN: the discussion is the story
    assert items[0]["author"] == "" and "Poster text" not in json.dumps(items)   # no user names, no post text
    assert items[0]["tags"] == ["hn", "mcp"]


def test_arxiv_parser_metadata_only() -> None:
    (item,) = src.parse_arxiv(fixture("arxiv.xml", ABSTRACT_FILLER="filler " * 100))
    assert item["url"] == "https://arxiv.org/abs/2612.12345"           # no version: one paper, one URL
    assert item["title"] == "Agentic Data Pipelines with Knowledge Graphs"
    assert item["author"] == "A. One, B. Two, C. Three et al." and item["tags"] == ["cs.DB", "cs.AI"]
    assert item["summary"].startswith("We study agents") and len(item["summary"]) <= 300
    assert item["outlet"] == "arxiv.org" and item["published"] == "2026-12-26 09:30:00"


def test_hf_papers_parser_links_to_arxiv_and_skips_machine_summaries() -> None:
    items = src.parse_hf_papers(fixture("hf_papers.json"), day="2026-12-27", min_upvotes=10)
    assert len(items) == 1
    (item,) = items
    assert item["url"] == "https://arxiv.org/abs/2612.12345" and item["discussion_url"] == "https://huggingface.co/papers/2612.12345"
    assert item["score"] == 41 and item["comments"] == 3 and item["outlet"] == "huggingface.co"
    assert "MACHINE SUMMARY" not in json.dumps(item) and item["tags"][0] == "agents"


def test_gdelt_doc_parser_and_throttle() -> None:
    items = src.parse_gdelt_doc(fixture("gdelt_doc.json"), {"id": "agentic_ai"})
    assert [i["published"] for i in items] == ["2026-12-29 12:15:00", "2026-12-28 06:00:00"]
    assert items[0]["language"] == "en" and items[0]["outlet"] == "news.example.com" and items[0]["summary"] == ""
    with pytest.raises(src.Throttled):
        src.parse_gdelt_doc(b"Please limit requests to one every 5 seconds or contact us.")
    with pytest.raises(ValueError):
        src.parse_gdelt_doc(b"<html>error</html>")


# ----------------------------------------------------------------------------- the fetch loop (fake network)
def test_fetch_retries_after_a_throttle() -> None:
    answers = [b"Please limit requests to one every 5 seconds", fixture("gdelt_doc.json")]
    waits: list[float] = []
    req = src.Request("gdelt_doc", "q", "GDELT search", "https://api.example/doc", src.parse_gdelt_doc, 7.0, (60.0,))
    items = src.fetch(req, lambda url, timeout: answers.pop(0), waits.append, 30)
    assert len(items) == 2 and waits == [7.0, 60.0, 7.0]                # pause, wait, pause: never two calls back to back


def test_one_failing_source_does_not_stop_the_others(tmp_path: Path) -> None:
    previous = tmp_path / "rss" / "snowflake.json"
    previous.parent.mkdir(parents=True)
    previous.write_text('{"kept": true}', encoding="utf-8")
    calls: list[str] = []

    def fake_get(url: str, timeout: float) -> bytes:
        calls.append(url)
        if "databricks" in url or "snowflake" in url:
            raise OSError("connection refused")
        return fixture("rss.xml", LONGTEXT="text")

    report = src.run(("rss",), out_dir=tmp_path, get=fake_get, sleep=lambda s: None, log=lambda m: None)
    feeds = src.kind("rss")["feeds"]
    assert len(calls) == len(feeds)                                     # every feed was tried, one request each
    assert report["rss"] == {"requests": len(feeds), "ok": len(feeds) - 2, "failed": 2, "items": 2 * (len(feeds) - 2)}
    assert json.loads((tmp_path / "rss" / "databricks.json").read_text())["status"] == "error"
    assert json.loads(previous.read_text()) == {"kept": True}           # a failed fetch keeps the previous file
    doc = json.loads((tmp_path / "rss" / "dbt.json").read_text())
    assert doc["status"] == "ok" and [i["published"][:10] for i in doc["items"]] == ["2026-12-29", "2026-12-28"]  # window


def test_plan_builds_polite_windowed_requests() -> None:
    start, end = src.window()
    assert (start, end) == (dt.datetime(2026, 12, 17), dt.datetime(2026, 12, 31))
    reqs = src.plan(src.KINDS, start, end)
    hf = [r for r in reqs if r.kind == "hf_papers"]
    assert len(hf) == 14 and hf[0].feed == "2026-12-17"
    assert all(r.pause_s >= 3 for r in reqs if r.kind == "arxiv")
    doc = [r for r in reqs if r.kind == "gdelt_doc"]
    assert 6 <= len(doc) <= 10 and all(r.pause_s >= 6 and "startdatetime=20261217000000" in r.url for r in doc)
    assert all("sourcelang%3Aenglish" in r.url for r in doc)
    assert all("typoTolerance=false" in r.url for r in reqs if r.kind == "hn")


def test_ingest_ledger_reports_bad_files(tmp_path: Path) -> None:
    folder = tmp_path / "src"
    (folder / "rss").mkdir(parents=True)
    (folder / "rss" / "broken.json").write_text("{not json", encoding="utf-8")
    (folder / "rss" / "drift.json").write_text('{"items": [{"title": "no url"}]}', encoding="utf-8")
    (folder / "rss" / "failed.json").write_text('{"status": "error", "error": "timeout", "items": []}', encoding="utf-8")
    req = src.Request("rss", "good", "Example blog", "https://x", src.parse_rss, 0)
    src.write_file(folder / "rss" / "good.json", req, *src.window(), src.parse_rss(fixture("atom.xml")))
    con = duckdb.connect()
    con.execute("CREATE SCHEMA bronze; CREATE SCHEMA meta")
    assert ingest.ingest_sources(con, folder) == {"corrupt": 1, "schema_drift": 1, "error": 1, "loaded": 1}
    assert con.execute("SELECT source, feed_name, tags FROM bronze.source_items").fetchall() == \
        [("rss", "Example blog", "ontology;knowledge graph")]
    assert ingest.ingest_sources(con, folder) == {"corrupt": 1, "schema_drift": 1, "error": 1, "loaded": 1}
    assert con.execute("SELECT COUNT(*) FROM bronze.source_items").fetchone() == (1,)      # a re-run replaces


# ----------------------------------------------------------------------------- the build
def _gkg_url(sample: Path, slot: str) -> str:
    _, rows, _ = ingest.read_rows(sample / "gkg" / f"{slot}.gkg.csv.zip")
    web = GKG_COLUMNS.index("V2SourceCollectionIdentifier")
    return next(r[GKG_COLUMNS.index("V2DocumentIdentifier")] for r in rows if r[web] == "1")


def test_build_adds_sources_dedups_by_url_and_keeps_the_world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    slot = "20261230000000"
    sample = tmp_path / "sample"
    for feed, suffix in (("events", ".export.CSV.zip"), ("gkg", ".gkg.csv.zip")):
        (sample / feed).mkdir(parents=True)
        shutil.copy(SAMPLE_DIR / feed / f"{slot}{suffix}", sample / feed)
    world_url = _gkg_url(sample, slot)
    folder = tmp_path / "sample_sources"
    start, end = src.window()

    def write(kind: str, items: list[dict]) -> None:  # type: ignore[type-arg]
        req = src.Request(kind, "fixture", f"{kind} fixture", "https://x", src.parse_rss, 0)
        src.write_file(folder / kind / "fixture.json", req, start, end, src.in_window(items, start, end))  # as src.run() does

    hn = src.parse_hn(fixture("hn.json"), {"id": "mcp", "min_points": 10})
    hn[1] = {**hn[1], "url": world_url}                                  # a story GDELT also has
    write("rss", src.parse_rss(fixture("rss.xml", LONGTEXT="x")) + src.parse_rss(fixture("atom.xml")))
    write("hn", hn)
    write("arxiv", src.parse_arxiv(fixture("arxiv.xml", ABSTRACT_FILLER="")))
    write("hf_papers", src.parse_hf_papers(fixture("hf_papers.json"), day="2026-12-27", min_upvotes=10))
    write("gdelt_doc", src.parse_gdelt_doc(fixture("gdelt_doc.json"), {"id": "agentic_ai"}))
    monkeypatch.setattr(pipeline, "ONLINE_DIR", tmp_path / "online")
    monkeypatch.setattr(pipeline, "FAULTS_DIR", tmp_path / "faults")
    monkeypatch.setattr(pipeline, "SAMPLE_DIR", sample)
    monkeypatch.setattr(pipeline.editions, "sample_dirs", lambda: [])

    plain, mixed = tmp_path / "plain.duckdb", tmp_path / "mixed.duckdb"
    pipeline.build(plain, sources_dir=tmp_path / "none")
    result = pipeline.build(mixed, sources_dir=folder)
    q = result["quality"]
    assert [e["id"] for e in q["errors"] + q["warnings"]] == []

    con = duckdb.connect(str(mixed), read_only=True)
    rows = {r[0]: r[1:] for r in con.execute(
        "SELECT url, source, origin, in_focus, primary_domain, score FROM gold.fct_articles WHERE source <> 'gdelt_gkg' "
        "OR url = ?", [world_url]).fetchall()}
    assert rows[world_url][:2] == ("gdelt_gkg", "world")                 # GDELT wins: the world edition never changes
    assert rows["https://arxiv.org/abs/2612.12345"][0] == "hf_papers"     # HF beats arXiv for the same paper (upvotes)
    assert rows["https://github.com/example/duckdb-mcp"] == ("hn", "sources", True, "Technology", 312)
    assert rows["https://news.example.com/2026/12/agentic-ai-banks"][2] is True     # gdelt_doc: the focus rule matches
    assert rows["https://news.example.com/2026/12/finance-weekly"][2] is False      # ... or not
    assert "https://blog.example.com/posts/old" not in rows                # outside the window: not even written
    assert con.execute("SELECT COUNT(*) - COUNT(DISTINCT url) FROM gold.fct_articles").fetchone() == (0,)
    subs = dict(con.execute("SELECT a.url, b.subtopic FROM gold.bridge_article_subtopic b JOIN gold.fct_articles a "
                            "USING (article_id) WHERE a.source = 'rss'").fetchall())
    assert set(subs.values()) <= set(ontology.subtopic_names("Technology"))
    world_mixed = con.execute("SELECT article_id, url FROM gold.fct_articles WHERE origin = 'world' ORDER BY 1").fetchall()
    trend_mixed = con.execute("SELECT * FROM gold.fct_topic_daily ORDER BY ALL").fetchall()
    con.close()
    con = duckdb.connect(str(plain), read_only=True)
    world_plain = con.execute("SELECT article_id, url FROM gold.fct_articles WHERE origin = 'world' ORDER BY 1").fetchall()
    assert world_mixed == world_plain
    assert trend_mixed == con.execute("SELECT * FROM gold.fct_topic_daily ORDER BY ALL").fetchall()
    con.close()


# ----------------------------------------------------------------------------- the committed warehouse and the app
@pytest.fixture(scope="module")
def warehouse() -> None:
    local.ensure_warehouse()


def test_world_edition_still_shows_exactly_the_world_sample(warehouse) -> None:  # type: ignore[no-untyped-def]
    con = duckdb.connect(str(local.WAREHOUSE), read_only=True)
    world = editions.get("world").article_sql("a")
    n, gkg = con.execute("SELECT COUNT(*), COUNT(*) FILTER (WHERE source = 'gdelt_gkg') "
                         f"FROM gold.fct_articles a WHERE {world}").fetchone()
    per_source = dict(con.execute("SELECT source, COUNT(*) FROM gold.fct_articles GROUP BY 1").fetchall())
    con.close()
    assert n == gkg == WORLD_ARTICLES
    assert {"rss", "hn", "arxiv", "hf_papers"} <= set(per_source)       # the committed sources are loaded


def test_committed_source_files_are_small_and_text_free() -> None:
    files = sorted(src.SOURCES_DIR.glob("*/*.json"))
    assert files and sum(p.stat().st_size for p in files) < 5_000_000
    for path in files:
        doc = json.loads(path.read_text(encoding="utf-8"))
        for item in doc["items"]:
            assert set(item) == set(src.ITEM_FIELDS)
            assert len(item["summary"]) <= 300


def test_feed_in_ai_data_shows_source_badges_and_pills(warehouse, monkeypatch: pytest.MonkeyPatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.delenv("PULSE_PUBLIC_DEMO", raising=False)
    monkeypatch.delenv(editions.ENV_VAR, raising=False)
    at = AppTest.from_file(APP, default_timeout=120)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    pills = next(w for w in at.get("button_group") if w.key == "f_source")
    labels = " | ".join(str(o) for o in pills.options)                   # e.g. 'All sources | GDELT news 4,044 | ...'
    assert "All sources" in labels and "Hacker News" in labels and "Papers" in labels and "GDELT news" in labels
    pills.set_value("hn").run()
    assert not at.exception, [e.value for e in at.exception]
    cards = " ".join(m.value for m in at.markdown)
    assert "class='pulse-source'" in cards and "Hacker News · " in cards
    assert "news.ycombinator.com/item?id=" in cards                     # the badge links to the discussion
    ar = AppTest.from_file(APP, default_timeout=120)                    # the same in Arabic
    ar.query_params["lang"] = "ar"
    ar.run()
    next(w for w in ar.get("button_group") if w.key == "f_source").set_value("hn").run()
    assert not ar.exception, [e.value for e in ar.exception]
    assert "Hacker News · " in " ".join(m.value for m in ar.markdown) and "نقطة" in " ".join(m.value for m in ar.markdown)


def test_world_edition_has_no_source_pills(warehouse, monkeypatch: pytest.MonkeyPatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.delenv("PULSE_PUBLIC_DEMO", raising=False)
    at = AppTest.from_file(APP, default_timeout=120)
    at.query_params["edition"] = "world"
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert not [w for w in at.get("button_group") if w.key == "f_source"]
    assert "pulse-source" not in " ".join(m.value for m in at.markdown)
