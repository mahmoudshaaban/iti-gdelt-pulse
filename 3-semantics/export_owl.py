"""Export the reviewed ontology for OntoBricks: OWL classes AND where each one lives in Unity Catalog.

    python 3-semantics/export_owl.py      (also run by: python run.py semantics)     works from any folder

build.py already writes `generated/gdelt.ttl`: the MEANING (classes, relations, CAMEO codes, domains, regions).
A knowledge-graph tool needs one more thing: WHERE the instances of each class sit in the lakehouse. This script
writes two files, in the shape OntoBricks (github.com/databrickslabs/ontobricks, v0.10) documents and imports:

    generated/gdelt_ontobricks.ttl   OWL ontology (Turtle). Each class and relation carries its Unity Catalog mapping:
                                       ontobricks:dataset  OntoBricks' own annotation: a JSON array of linked UC tables
                                                           (docs/advanced_features.md, "Custom vocabulary")
                                       ucmap:table / ucmap:keyColumn / ucmap:labelColumn / ucmap:sql
                                                           OUR small, clearly named mapping vocabulary, plain
                                                           owl:AnnotationProperty, readable by any RDF tool
    generated/gdelt_r2rml.ttl        W3C R2RML mapping: one TriplesMap per class (rows -> typed nodes) and one per
                                     relationship (join -> edges). OntoBricks: Context -> Mapping -> Import.

    ontology.yaml (classes, relationships)  +  ENTITY_MAP / RELATION_SQL below (the physical side)
          │
          ├──► gdelt_ontobricks.ttl     what an Article IS, and that it lives in iti_gdelt.gold.fct_articles
          └──► gdelt_r2rml.ttl          how a row of that table BECOMES the node <...#Article/{article_id}>

Instance IRIs follow OntoBricks' rule `{base_uri}{ClassLocalName}/{id}` (advanced_features.md, section 6), so the
graph OntoBricks builds and the CAMEO / domain / region individuals written here share the same node IRIs.

Why is the physical mapping in Python and not in ontology.yaml? ontology.yaml is the reviewed MEANING and is read
by the agents; the SQL below is plumbing for one tool. `test_ontology_export_*` checks that both stay in step: a
class or relation added to the YAML without a mapping here fails the tests.

No extra libraries: Turtle is plain text. tests/test_pipeline.py parses the output with rdflib when it is installed.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OUT = HERE / "generated"
sys.path.insert(0, str(ROOT / "src"))

from pulse.semantics import ontology as semantics  # noqa: E402

CATALOG = "iti_gdelt"                                   # same Unity Catalog name as build.py
ONTOBRICKS_NS = "http://ontobricks.com/schema#"         # OntoBricks' custom vocabulary (ONTOBRICKS_NS in its code)
UCMAP_NS = "https://example.org/gdelt-pulse/ucmap#"     # our mapping vocabulary (names say what they hold)

# ---------------------------------------------------------------------------------------------- physical mapping
# class -> (rows that hold its instances, key column = the id in the node IRI, label column = the caption, attributes)
# `table` is the ontology.yaml table; `sql` is used when that table repeats the key (e.g. one Source per article),
# so each node is produced once.
ENTITY_MAP: dict[str, dict[str, Any]] = {
    "Article":   {"table": "gold.fct_articles", "key": "article_id", "label": "title",
                  "attributes": {"url": "anyURI", "publishedDate": ("published_date", "date"), "tone": "decimal",
                                 "sourceName": ("source_name", "string")}},
    "Event":     {"table": "gold.fct_event_sources", "key": "global_event_id", "label": "action_geo_name",
                  "attributes": {"eventDate": ("event_date", "date"), "goldstein": "decimal",
                                 "numArticles": ("num_articles", "integer")}},
    "Actor":     {"table": "gold.fct_event_sources", "key": "actor_name", "label": "actor_name",
                  "sql": "SELECT actor1_name AS actor_name FROM {c}.gold.fct_event_sources WHERE actor1_name IS NOT NULL "
                         "UNION SELECT actor2_name FROM {c}.gold.fct_event_sources WHERE actor2_name IS NOT NULL"},
    "Country":   {"table": "gold.dim_country", "key": "country_fips", "label": "country_name",
                  "attributes": {"lat": "decimal", "lon": "decimal"}},
    "Region":    {"table": "gold.dim_country", "key": "region", "label": "region",
                  "sql": "SELECT DISTINCT region FROM {c}.gold.dim_country WHERE region IS NOT NULL"},
    "Domain":    {"table": "gold.dim_domain", "key": "domain", "label": "domain",
                  "attributes": {"description": "string"}},
    "Source":    {"table": "gold.fct_articles", "key": "source_name", "label": "source_name",
                  "sql": "SELECT DISTINCT source_name FROM {c}.gold.fct_articles WHERE source_name IS NOT NULL"},
    "EventType": {"table": "gold.dim_cameo_root", "key": "event_root_code", "label": "event_root_name"},
    "QuadClass": {"table": "gold.dim_cameo_root", "key": "quad_class", "label": "quad_class_name",
                  "sql": "SELECT DISTINCT quad_class, quad_class_name FROM {c}.gold.dim_cameo_root"},
}

# relationship -> (SQL returning the two ends, subject id column, object id column). One row = one edge.
RELATION_SQL: dict[str, tuple[str, str, str]] = {
    "coversDomain": ("SELECT article_id, domain FROM {c}.gold.bridge_article_domain", "article_id", "domain"),
    "mentions":     ("SELECT article_id, country_fips FROM {c}.gold.bridge_article_country", "article_id", "country_fips"),
    "publishedBy":  ("SELECT article_id, source_name FROM {c}.gold.fct_articles WHERE source_name IS NOT NULL",
                     "article_id", "source_name"),
    "inRegion":     ("SELECT country_fips, region FROM {c}.gold.dim_country WHERE region IS NOT NULL", "country_fips", "region"),
    "occurredIn":   ("SELECT global_event_id, country_fips FROM {c}.gold.fct_event_sources WHERE country_fips IS NOT NULL",
                     "global_event_id", "country_fips"),
    "hasType":      ("SELECT global_event_id, event_root_code FROM {c}.gold.fct_event_sources", "global_event_id",
                     "event_root_code"),
    "citedIn":      ("SELECT e.global_event_id, a.article_id FROM {c}.gold.fct_event_sources e "
                     "JOIN {c}.gold.fct_articles a ON a.url = e.source_url", "global_event_id", "article_id"),
    "belongsTo":    ("SELECT event_root_code, quad_class FROM {c}.gold.dim_cameo_root", "event_root_code", "quad_class"),
    "initiatedBy":  ("SELECT global_event_id, actor1_name FROM {c}.gold.fct_event_sources WHERE actor1_name IS NOT NULL",
                     "global_event_id", "actor1_name"),
    "targets":      ("SELECT global_event_id, actor2_name FROM {c}.gold.fct_event_sources WHERE actor2_name IS NOT NULL",
                     "global_event_id", "actor2_name"),
}

XSD = {"string", "decimal", "integer", "date", "anyURI"}


def lit(text: Any, lang: str = "en") -> str:
    """A Turtle string literal, with a language tag unless lang is empty (escape backslashes and quotes)."""
    s = str(text).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{s}"@{lang}' if lang else f'"{s}"'


def plain(text: Any) -> str:
    """A literal without a language tag (SQL, JSON, table names are not English prose)."""
    return lit(text, lang="")


def sql_of(cls: str) -> str:
    """The SELECT that lists the instances of `cls` (its table, or the deduplicating SQL)."""
    e = ENTITY_MAP[cls]
    return e["sql"].format(c=CATALOG) if "sql" in e else f"SELECT * FROM {CATALOG}.{e['table']}"


def attributes(cls: str) -> dict[str, tuple[str, str]]:
    """attribute name -> (column, xsd type). A bare type means the column has the attribute's name."""
    out = {}
    for name, spec in ENTITY_MAP[cls].get("attributes", {}).items():
        column, xsd = spec if isinstance(spec, tuple) else (name, spec)
        out[name] = (column, xsd)
    return out


def iri(base: str, cls: str, value: str) -> str:
    """The node IRI OntoBricks mints for one instance: {base_uri}{ClassLocalName}/{id}."""
    return f"<{base}{cls}/{value}>"


def check(onto: dict) -> list[str]:
    """Problems that would make the export lie: a class or relation of ontology.yaml without a mapping, or the reverse."""
    problems = []
    classes = set(onto["classes"])
    rels = {r["name"] for r in onto["relationships"]}
    problems += [f"class {c} has no ENTITY_MAP entry" for c in sorted(classes - set(ENTITY_MAP))]
    problems += [f"ENTITY_MAP has unknown class {c}" for c in sorted(set(ENTITY_MAP) - classes)]
    problems += [f"relationship {r} has no RELATION_SQL entry" for r in sorted(rels - set(RELATION_SQL))]
    problems += [f"RELATION_SQL has unknown relationship {r}" for r in sorted(set(RELATION_SQL) - rels)]
    for c in sorted(classes & set(ENTITY_MAP)):
        mapped, declared = ENTITY_MAP[c]["table"], onto["classes"][c]["table"]
        if mapped != declared:
            problems.append(f"class {c}: ENTITY_MAP table {mapped} != ontology.yaml {declared}")
        problems += [f"class {c}: attribute {a} has unknown type {t}" for a, (_col, t) in attributes(c).items() if t not in XSD]
    return problems


# ---------------------------------------------------------------------------------------------- 1. the OWL file
def to_owl(onto: dict, domains: dict, regions: dict) -> str:
    base = onto["namespace"]
    lines = [
        "# GENERATED by 3-semantics/export_owl.py from ontology.yaml, domains.yaml and regions.yaml. Do not edit by hand.",
        "# OWL ontology for OntoBricks (Ontology -> Import -> OWL). The R2RML mapping is in gdelt_r2rml.ttl.",
        f"@prefix :           <{base}> .",
        "@prefix owl:        <http://www.w3.org/2002/07/owl#> .",
        "@prefix rdf:        <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .",
        "@prefix rdfs:       <http://www.w3.org/2000/01/rdf-schema#> .",
        "@prefix skos:       <http://www.w3.org/2004/02/skos/core#> .",
        "@prefix xsd:        <http://www.w3.org/2001/XMLSchema#> .",
        f"@prefix ontobricks: <{ONTOBRICKS_NS}> .",
        f"@prefix ucmap:      <{UCMAP_NS}> .",
        "",
        f"<{base.rstrip('#')}> a owl:Ontology ;",
        f"    rdfs:label {lit('GDELT Pulse')} ;",
        f"    owl:versionInfo {plain(onto['version'])} ;",
        f"    rdfs:comment {lit(onto['caveat'])} .",
        "",
        "# ---- Mapping vocabulary: where a class or relation lives in Unity Catalog (annotations, no logic)",
    ]
    for name, text in (("table", "Unity Catalog table (catalog.schema.table) that holds the instances of this class."),
                       ("keyColumn", "Column whose value identifies one instance; it becomes the last part of the node IRI."),
                       ("labelColumn", "Column used as the human-readable label (rdfs:label) of each instance."),
                       ("column", "Column that holds the value of this attribute."),
                       ("sql", "SELECT that returns the instances (class) or the two ends of each edge (relation).")):
        lines += [f"ucmap:{name} a owl:AnnotationProperty ;", f"    rdfs:comment {lit(text)} .", ""]

    lines.append("# ---- Classes, each linked to its gold table (ontobricks:dataset is OntoBricks' own annotation)")
    for name, c in onto["classes"].items():
        e = ENTITY_MAP[name]
        full = f"{CATALOG}.{e['table']}"
        catalog, schema, table = full.split(".")
        dataset = [{"catalog": catalog, "schema": schema, "name": table, "type": "TABLE", "fullName": full,
                    "key_column": e["key"]}]
        lines += [f":{name} a owl:Class ;",
                  f"    rdfs:label {lit(name)} ;",
                  f"    rdfs:comment {lit(c['description'])} ;",
                  f"    ontobricks:dataset {plain(json.dumps(dataset))} ;",
                  f"    ucmap:table {plain(full)} ;",
                  f"    ucmap:keyColumn {plain(e['key'])} ;",
                  f"    ucmap:labelColumn {plain(e['label'])} ;",
                  f"    ucmap:sql {plain(sql_of(name))} .", ""]

    lines.append("# ---- Attributes (owl:DatatypeProperty): columns shown on a node")
    for cls in onto["classes"]:
        for attr, (column, xsd) in attributes(cls).items():
            lines += [f":{cls[0].lower() + cls[1:]}_{attr} a owl:DatatypeProperty ;",
                      f"    rdfs:label {lit(attr)} ;",
                      f"    rdfs:domain :{cls} ;",
                      f"    rdfs:range xsd:{xsd} ;",
                      f"    ucmap:column {plain(column)} .", ""]

    lines.append("# ---- Relationships (owl:ObjectProperty): each one is a join in the gold star schema")
    for r in onto["relationships"]:
        sql, _s, _o = RELATION_SQL[r["name"]]
        lines += [f":{r['name']} a owl:ObjectProperty ;",
                  f"    rdfs:label {lit(r['name'])} ;",
                  f"    rdfs:domain :{r['from']} ;",
                  f"    rdfs:range :{r['to']} ;",
                  f"    rdfs:comment {lit('Joined via ' + r['via'] + '.')} ;",
                  f"    ucmap:sql {plain(sql.format(c=CATALOG))} .", ""]

    lines.append("# ---- Controlled vocabulary as individuals, with the SAME IRIs as the graph nodes (Class/id)")
    quads = {int(k): v["name"] for k, v in onto["quad_classes"].items()}
    for q, name in sorted(quads.items()):
        lines += [f"{iri(base, 'QuadClass', str(q))} a :QuadClass ;", f"    rdfs:label {lit(name)} .", ""]
    for code, (name, quad, synonyms) in sorted(onto["cameo_root_codes"].items()):
        lines += [f"{iri(base, 'EventType', code)} a :EventType ;",
                  f"    rdfs:label {lit(name)} ;",
                  f"    skos:notation {plain(code)} ;",
                  f"    skos:altLabel {' , '.join(lit(s) for s in synonyms)} ;",
                  f"    :belongsTo {iri(base, 'QuadClass', str(int(quad)))} .", ""]
    for name, d in domains["domains"].items():
        lines += [f"{iri(base, 'Domain', quote_id(name))} a :Domain ;",
                  f"    rdfs:label {lit(name)} ;",
                  f"    skos:definition {lit(d['description'])} ;",
                  f"    skos:altLabel {' , '.join(lit(s) for s in (d.get('synonyms') or [name]))} .", ""]
    for name in regions["regions"]:
        lines += [f"{iri(base, 'Region', quote_id(name))} a :Region ;", f"    rdfs:label {lit(name)} .", ""]
    return "\n".join(lines)


def quote_id(value: str) -> str:
    """Percent-encode an id the way R2RML encodes template values (spaces and '&' are not allowed in an IRI)."""
    return re.sub(r"[^A-Za-z0-9_.~-]", lambda m: "".join(f"%{b:02X}" for b in m.group().encode()), value)


# ---------------------------------------------------------------------------------------------- 2. the R2RML file
def to_r2rml(onto: dict) -> str:
    base = onto["namespace"]
    lines = [
        "# GENERATED by 3-semantics/export_owl.py. Do not edit by hand.",
        "# W3C R2RML (https://www.w3.org/TR/r2rml/) in the shape OntoBricks imports (Context -> Mapping -> Import):",
        "# rr:class on the subject map of each class, rr:predicate + an object rr:template for each relationship.",
        "@prefix rr:   <http://www.w3.org/ns/r2rml#> .",
        "@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .",
        f"@prefix :     <{base}> .",
        f"@prefix map:  <{base.rstrip('#')}/mapping#> .",
        "",
        "# ---- Classes: one row -> one typed node with a label and its attributes",
    ]
    for name in onto["classes"]:
        e = ENTITY_MAP[name]
        table = f'rr:tableName {plain(CATALOG + "." + e["table"])}' if "sql" not in e \
            else f'rr:sqlQuery """{sql_of(name)}"""'
        lines += [f"map:{name}Map a rr:TriplesMap ;",
                  f"    rr:logicalTable [ {table} ] ;",
                  f"    rr:subjectMap [ rr:template {plain(base + name + '/{' + e['key'] + '}')} ; rr:class :{name} ] ;",
                  f"    rr:predicateObjectMap [ rr:predicate rdfs:label ; rr:objectMap [ rr:column {plain(e['label'])} ] ]"]
        for attr, (column, _xsd) in attributes(name).items():
            lines[-1] += " ;"
            lines.append(f"    rr:predicateObjectMap [ rr:predicate :{name[0].lower() + name[1:]}_{attr} ; "
                         f"rr:objectMap [ rr:column {plain(column)} ] ]")
        lines[-1] += " ."
        lines.append("")

    lines.append("# ---- Relationships: one row of the join -> one edge between two nodes")
    for r in onto["relationships"]:
        sql, subject_col, object_col = RELATION_SQL[r["name"]]
        lines += [f"map:{r['name']}Map a rr:TriplesMap ;",
                  f'    rr:logicalTable [ rr:sqlQuery """{sql.format(c=CATALOG)}""" ] ;',
                  f"    rr:subjectMap [ rr:template {plain(base + r['from'] + '/{' + subject_col + '}')} ] ;",
                  f"    rr:predicateObjectMap [ rr:predicate :{r['name']} ; "
                  f"rr:objectMap [ rr:template {plain(base + r['to'] + '/{' + object_col + '}')} ] ] .", ""]
    return "\n".join(lines)


def write(onto: dict | None = None, out: Path = OUT) -> list[Path]:
    """Write both files and return their paths. Raise if ontology.yaml and the mapping disagree."""
    onto = onto or semantics.load()
    problems = check(onto)
    if problems:
        raise ValueError("ontology.yaml and export_owl.py disagree:\n  " + "\n  ".join(problems))
    out.mkdir(exist_ok=True)
    owl, r2rml = out / "gdelt_ontobricks.ttl", out / "gdelt_r2rml.ttl"
    owl.write_text(to_owl(onto, semantics.domains(), semantics.regions()) + "\n", encoding="utf-8")
    r2rml.write_text(to_r2rml(onto) + "\n", encoding="utf-8")
    return [owl, r2rml]


def main() -> int:
    paths = write()
    print("wrote 3-semantics/generated/: " + ", ".join(p.name for p in paths) + " (OWL + R2RML for OntoBricks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
