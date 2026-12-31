"""Offline tests for the data side: pipeline, data contracts, chaos lab, semantic layer.

Every test builds its OWN small warehouse in a temporary folder (4 slots x 2 feeds), so the tests
never touch data/warehouse/ and run in a few seconds.

    cd iti-gdelt-pulse && .venv/bin/python -m pytest tests/test_pipeline.py -q
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

import duckdb
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from pulse.apps import local  # noqa: E402
from pulse.contracts.quality import load_checks, load_contracts  # noqa: E402
from pulse.core.config import SAMPLE_DIR  # noqa: E402
from pulse.ops import chaos  # noqa: E402
from pulse.pipelines import build as pipeline  # noqa: E402
from pulse.pipelines import forecast  # noqa: E402
from pulse.semantics import ontology as semantics  # noqa: E402

SLOTS = ["20261230000000", "20261230060000", "20261230120000", "20261230180000"]   # last day of the sample


@pytest.fixture()
def lab(tmp_path, monkeypatch):
    """A private copy of 4 sample slots (both feeds) + empty online/faults folders + a temp warehouse."""
    sample = tmp_path / "sample"
    for feed, suffix in (("events", ".export.CSV.zip"), ("gkg", ".gkg.csv.zip")):
        (sample / feed).mkdir(parents=True)
        for slot in SLOTS:
            shutil.copy(SAMPLE_DIR / feed / f"{slot}{suffix}", sample / feed)
    # Point the pipeline and the chaos lab at the private folders (module-level names, so patch both modules).
    for module in (pipeline, chaos):
        monkeypatch.setattr(module, "SAMPLE_DIR", sample)
        monkeypatch.setattr(module, "FAULTS_DIR", tmp_path / "faults")
    monkeypatch.setattr(pipeline, "ONLINE_DIR", tmp_path / "online")
    return tmp_path / "warehouse.duckdb"


def failing(result: dict) -> set[str]:
    q = result["quality"]
    return {c["id"] for c in q["errors"] + q["warnings"]}


# ----------------------------------------------------------------------------- pipeline
def test_build_loads_both_feeds_and_every_check_passes(lab):
    result = pipeline.build(lab)
    assert result["files"] == {"loaded": 8}                       # 4 events + 4 gkg
    assert result["rows"]["bronze.events"] > 0 and result["rows"]["bronze.gkg"] > 0
    assert result["rows"]["gold.fct_articles"] == result["rows"]["silver.articles"]
    assert failing(result) == set()
    assert result["quality"]["total"] == len(load_checks())       # every contract check ran


def test_rebuild_is_idempotent(lab):
    first = pipeline.build(lab)
    second = pipeline.build(lab)
    assert second["files"] == {"skipped": 8}                      # the ledger remembers every file
    assert second["rows"] == first["rows"]                        # nothing loaded twice


def test_gold_star_schema_is_consistent(lab):
    pipeline.build(lab)
    con = duckdb.connect(str(lab), read_only=True)
    try:
        # every article has exactly one primary domain, and every bridged domain is a known domain
        assert con.execute("SELECT COUNT(*) FROM gold.fct_articles WHERE primary_domain IS NULL").fetchone()[0] == 0
        known = {r[0] for r in con.execute("SELECT domain FROM gold.dim_domain").fetchall()}
        assert known == set(semantics.domain_names())
        # Norway is a real country in Europe (the "Norway problem" would make it 'Other')
        region = con.execute("SELECT region FROM gold.dim_country WHERE country_fips = 'NO'").fetchone()[0]
        assert region == "Europe & Central Asia"
    finally:
        con.close()


# ----------------------------------------------------------------------------- chaos lab -> contracts -> re-ingest
@pytest.mark.parametrize("fault, expected_check", [
    ("corrupt_zip", "ingest.no_corrupt_files"),
    ("schema_drift", "ingest.no_schema_drift"),
    ("empty_file", "ingest.no_empty_files"),
    ("duplicate_flood", "bronze.events.no_duplicate_flood"),
    ("null_spike", "silver.events.actor_country_null_spike"),
    ("poisoned_headline", "silver.articles.no_injected_instructions"),     # the newest gkg file this time
])
def test_each_fault_is_caught_by_its_contract_and_fixed_by_reingest(lab, fault, expected_check):
    pipeline.build(lab)
    name = chaos.inject(fault, db_path=lab)                        # breaks the newest sample file
    broken = pipeline.build(lab)
    assert expected_check in failing(broken)                       # the right contract turns red...
    assert failing(broken) <= {expected_check, "bronze.events.has_rows"}   # ...and only that one (nothing crashes)
    fixed = pipeline.reingest(name, lab)                           # what the ops agent does after approval
    assert fixed["ok"] and failing(fixed) == set()


def test_reingest_rejects_paths(lab):
    pipeline.build(lab)
    assert pipeline.reingest("../secrets.zip", lab)["ok"] is False
    assert pipeline.reingest("not-a-gdelt-file.txt", lab)["ok"] is False


# ----------------------------------------------------------------------------- contracts and semantics (no data needed)
def test_contracts_generate_schema_required_and_unique_checks():
    ids = {c.id for c in load_checks()}
    assert "silver.events.schema" in ids
    assert "silver.events.global_event_id.required" in ids
    assert "silver.articles.url.unique" in ids
    assert len(ids) == len(load_checks())                         # check ids are unique
    for contract in load_contracts():
        assert contract["kind"] == "DataContract" and contract["schema"]


def test_semantic_layer_has_no_yaml_traps():
    codes = [fips for fips, _name, _region in semantics.country_rows()]
    assert all(isinstance(c, str) and len(c) == 2 for c in codes)   # unquoted NO would load as False
    assert len(codes) == len(set(codes))                             # a country sits in exactly one region
    assert all(rule for _domain, rule in semantics.domain_rule_rows())
    assert semantics.lookup("technology")["domains"]                 # agents can resolve domain words
    assert "14" in semantics.lookup("protest")["event_types"]        # ...and CAMEO words


# ----------------------------------------------------------------------------- subtopics, history, forecast, refresh
def test_subtopics_stay_inside_their_domain(lab):
    pipeline.build(lab)
    con = duckdb.connect(str(lab), read_only=True)
    try:
        subs = con.execute("SELECT COUNT(*), COUNT(DISTINCT subtopic) FROM gold.bridge_article_subtopic").fetchone()
        known = {s for d in semantics.domain_names() for s in semantics.subtopic_names(d)}
        seen = {r[0] for r in con.execute("SELECT DISTINCT subtopic FROM gold.bridge_article_subtopic").fetchall()}
    finally:
        con.close()
    assert subs[0] > 0 and subs[1] > 10
    assert seen <= known                                          # only subtopics written in domains.yaml


def test_a_replaced_sample_starts_a_fresh_warehouse(lab):
    pipeline.build(lab)
    two = [p for p in pipeline.input_files() if p.name.startswith(SLOTS[0])]   # pretend the sample shrank to one slot
    result = pipeline.build(lab, files=two)
    assert result["files"] == {"loaded": 2}                       # loaded again from scratch, not "skipped"
    con = duckdb.connect(str(lab), read_only=True)
    try:
        files = {r[0] for r in con.execute("SELECT DISTINCT _source_file FROM bronze.gkg").fetchall()}
    finally:
        con.close()
    assert files == {f"{SLOTS[0]}.gkg.csv.zip"}                    # old files are gone, not mixed in


def test_holt_forecast_follows_a_trend_and_damps_it():
    rising = [0.10 + 0.01 * i for i in range(12)]                 # +1 point a week
    future, sigma = forecast.holt(rising)
    assert len(future) == forecast.HORIZON_WEEKS
    assert future[0] > rising[-1]                                 # keeps going up...
    assert future[-1] - future[-2] < future[1] - future[0]        # ...but more slowly each week (damped)
    flat, sigma_flat = forecast.holt([0.2] * 12)
    assert all(abs(v - 0.2) < 1e-9 for v in flat) and sigma_flat == 0
    assert forecast.label(0.25) == "rising" and forecast.label(-0.2) == "cooling" and forecast.label(0.0) == "steady"


def test_get_latest_news_is_throttled(tmp_path, monkeypatch):
    from pulse.apps import local

    online = tmp_path / "online"
    online.mkdir()
    (online / ".last_refresh").touch()                            # a refresh just happened
    monkeypatch.setattr(local, "ONLINE_DIR", online)
    result = local.refresh_latest(db_path=tmp_path / "w.duckdb")
    assert result["ok"] is False and "10 minutes" in result["reason"]   # no download, no rebuild


def test_old_warehouse_is_brought_up_to_date(tmp_path: Path) -> None:
    """After a git pull or a redeploy the old warehouse file is still there: the app must rebuild it, not trust it."""
    db = tmp_path / "old.duckdb"
    con = duckdb.connect(str(db))                     # a warehouse left over from last week's sample
    con.execute("CREATE SCHEMA meta; CREATE TABLE meta.ingest_log (file VARCHAR);"
                "INSERT INTO meta.ingest_log VALUES ('20261214000000.export.CSV.zip')")
    con.close()
    local.ensure_warehouse(db)
    con = duckdb.connect(str(db), read_only=True)
    try:
        files = {r[0] for r in con.execute("SELECT file FROM meta.ingest_log").fetchall()}
        assert "20261214000000.export.CSV.zip" not in files          # the old sample is gone
        assert con.execute("SELECT count(*) FROM gold.fct_topic_daily").fetchone()[0] > 0   # new tables exist
    finally:
        con.close()
