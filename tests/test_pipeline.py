"""Offline tests for the data side: pipeline, data contracts, chaos lab, semantic layer.

Every test builds its OWN small warehouse in a temporary folder (4 slots x 2 feeds), so the tests
never touch data/warehouse/ and run in a few seconds.

    cd iti-gdelt-pulse && .venv/bin/python -m pytest tests/test_pipeline.py -q
"""
from __future__ import annotations

import re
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
    monkeypatch.setattr(pipeline.editions, "sample_dirs", lambda: [tmp_path / "sample_focus"])   # empty unless a test fills it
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


# ----------------------------------------------------------------------------- lineage (parsed from the SQL)
def test_lineage_parser_reads_targets_and_sources_but_not_ctes_or_comments():
    from pulse.pipelines import lineage

    sql = """
    -- CREATE OR REPLACE TABLE gold.in_a_comment AS SELECT * FROM silver.nope
    CREATE OR REPLACE TABLE silver.b AS
    WITH typed AS (SELECT * FROM bronze.a)              -- typed is a CTE: no schema, so not a source
    SELECT * FROM typed;
    CREATE OR REPLACE TABLE gold.c AS
    SELECT * FROM silver.b x JOIN ref.r USING (k) LEFT JOIN silver.b y USING (k);
    """
    steps = lineage.parse_sql(sql, "x.sql")
    assert set(steps) == {"silver.b", "gold.c"}
    assert steps["silver.b"].sources == ["bronze.a"]
    assert steps["gold.c"].sources == ["ref.r", "silver.b"]          # sorted, de-duplicated
    assert lineage.statement(sql, "gold.c").startswith("CREATE OR REPLACE TABLE gold.c")


def test_lineage_of_the_real_pipeline_runs_from_files_to_gold():
    from pulse.pipelines import lineage

    steps = lineage.pipeline_steps()
    assert steps["silver.articles"].sources == ["bronze.gkg", "bronze.source_items", "ref.sources"]
    assert "silver.articles" in steps["gold.fct_articles"].sources
    assert "file:GDELT GKG (*.gkg.csv.zip)" in lineage.upstream(steps, "gold.fct_articles")
    assert "gold.topic_outlook" in lineage.downstream(steps, "bronze.gkg")
    depth = lineage.depth(steps)
    for step in steps.values():                                       # every arrow points left to right
        assert all(depth[s] < depth[step.target] for s in step.sources)


# ----------------------------------------------------------------------------- ontology export (OntoBricks) and auto-ontology
def load_script(name: str):
    """Import a script of 3-semantics/ (the folder name has a dash, so it is not a package)."""
    import importlib.util

    path = Path(__file__).resolve().parents[1] / "3-semantics" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"semantics_{name}", path)
    module = importlib.util.module_from_spec(spec)                # type: ignore[arg-type]
    spec.loader.exec_module(module)                               # type: ignore[union-attr]
    return module


def test_ontology_export_is_turtle_with_a_unity_catalog_mapping(tmp_path):
    export = load_script("export_owl")
    owl, r2rml = export.write(out=tmp_path)
    onto = semantics.load()
    owl_text, r2rml_text = owl.read_text(encoding="utf-8"), r2rml.read_text(encoding="utf-8")
    try:
        import rdflib
    except ImportError:                                           # no rdflib: the structural checks below still run
        rdflib = None
    if rdflib is not None:
        g = rdflib.Graph().parse(data=owl_text, format="turtle")
        owl_ns, base = rdflib.Namespace("http://www.w3.org/2002/07/owl#"), rdflib.Namespace(onto["namespace"])
        assert set(g.subjects(rdflib.RDF.type, owl_ns.Class)) == {base[c] for c in onto["classes"]}
        assert len(list(g.subjects(rdflib.RDF.type, owl_ns.ObjectProperty))) == len(onto["relationships"])
        m = rdflib.Graph().parse(data=r2rml_text, format="turtle")
        rr = rdflib.Namespace("http://www.w3.org/ns/r2rml#")
        assert len(set(m.subjects(rdflib.RDF.type, rr.TriplesMap))) == len(onto["classes"]) + len(onto["relationships"])
    for text in (owl_text, r2rml_text):
        body = re.sub(r'"""[^"]*"""|"(?:[^"\\]|\\.)*"|<[^>\s]*>', '""', text)      # drop literals and IRIs
        body = "\n".join(line for line in body.splitlines() if not line.lstrip().startswith("#"))
        used = set(re.findall(r"(?<![\w:])([a-z][A-Za-z0-9]*):(?=[A-Za-z_])", body))
        declared = set(re.findall(r"^@prefix (\w*):", text, flags=re.M))
        assert used <= declared, used - declared                  # every prefix used is declared
        blocks = [b for b in re.split(r"\n\s*\n", body) if b.strip() and not b.lstrip().startswith("@")]
        assert all(b.rstrip().endswith(" .") for b in blocks)     # every statement is closed
    for name, c in onto["classes"].items():
        assert f":{name} a owl:Class" in owl_text
        assert f'ucmap:table "iti_gdelt.{c["table"]}"' in owl_text  # the class says where its rows live
        assert f"rr:class :{name} ]" in r2rml_text                # and how a row becomes a node
    assert owl_text.count("\n    ontobricks:dataset ") == len(onto["classes"])   # OntoBricks links each class to its table


def test_ontology_export_refuses_a_class_without_a_mapping(tmp_path):
    export = load_script("export_owl")
    onto = {**semantics.load()}
    onto["classes"] = {**onto["classes"], "Person": {"description": "A person.", "table": "gold.dim_person", "key": "id"}}
    assert export.check(onto) == ["class Person has no ENTITY_MAP entry"]
    with pytest.raises(ValueError, match="Person"):
        export.write(onto, out=tmp_path)


def test_auto_ontology_proposes_candidates_with_support_and_waits_for_review(lab, tmp_path):
    from pulse.core.config import ONTOLOGY_FILE

    pipeline.build(lab)
    before = ONTOLOGY_FILE.read_bytes()
    auto = load_script("auto_ontology")
    doc = auto.propose(lab, min_support=5)
    assert doc["status"] == "needs_human_review" and doc["gate"]["approved"] is False
    classes, relations = doc["candidate_classes"], doc["candidate_relations"]
    assert {"Person", "Organization"} <= {c["proposed_name"] for c in classes}   # GDELT has them, our ontology not
    assert len(classes) > 2 and relations
    for cand in classes + relations:
        assert cand["evidence"]["support_articles"] >= 1 and cand["review"] == "pending"
    out = auto.write(doc, tmp_path / "candidates.yaml")
    text = out.read_text(encoding="utf-8")
    assert text.startswith("# GENERATED") and "REVIEW GATE" in text
    assert ONTOLOGY_FILE.read_bytes() == before                    # the machine never edits the reviewed ontology
