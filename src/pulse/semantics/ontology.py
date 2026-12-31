"""Read the semantic layer (3-semantics/*.yaml) and answer "what does this word mean?".

Three files, one meaning:
  ontology.yaml   classes, relationships, CAMEO event codes, metric formulas, caveat
  domains.yaml    GKG themes -> news domains (Technology, Economy, Politics...)
  regions.yaml    FIPS country codes -> country names and world regions

Used by:
  - the pipeline, to load the ref.* tables (and from them gold.dim_country, dim_domain, dim_cameo_root)
  - the analyst agent's `lookup_ontology` tool, so the model uses OUR definitions
    (e.g. "protest" = CAMEO root 14, "technology" = domain Technology) instead of guessing
  - 3-semantics/build.py, which generates OWL, Unity Ontology pages and metric views
"""
from __future__ import annotations

from functools import lru_cache
from typing import Any

import yaml

from pulse.core.config import DOMAINS_FILE, ONTOLOGY_FILE, REGIONS_FILE


def _read(path: Any) -> dict[str, Any]:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


@lru_cache(maxsize=1)
def load() -> dict[str, Any]:
    """The ontology (parsed once per process)."""
    return _read(ONTOLOGY_FILE)


@lru_cache(maxsize=1)
def domains() -> dict[str, Any]:
    return _read(DOMAINS_FILE)


@lru_cache(maxsize=1)
def regions() -> dict[str, Any]:
    return _read(REGIONS_FILE)


# ----------------------------------------------------------------------------- rows for the ref.* tables
def cameo_rows() -> list[tuple[str, str, int, str]]:
    """ref.cameo_root: (code, name, quad_class, quad_class_name)."""
    onto = load()
    quads = {int(k): v["name"] for k, v in onto["quad_classes"].items()}
    return [(code, name, int(quad), quads[int(quad)]) for code, (name, quad, _syn) in sorted(onto["cameo_root_codes"].items())]


def country_rows() -> list[tuple[str, str, str]]:
    """ref.countries: (fips, name, region)."""
    return [(fips, name, region) for region, countries in regions()["regions"].items() for fips, name in countries.items()]


def domain_rows() -> list[tuple[str, str, int, int]]:
    """ref.domains: (domain, description, sort_order, min_hits). sort_order breaks ties for the primary domain."""
    d = domains()
    return [(name, v["description"], i, int(v.get("min_hits", d["min_hits"])))     # a domain may override min_hits
            for i, (name, v) in enumerate(d["domains"].items())]


def domain_rule_rows() -> list[tuple[str, str]]:
    """ref.domain_rules: (domain, theme LIKE pattern)."""
    return [(name, pattern) for name, v in domains()["domains"].items() for pattern in v["themes"]]


def subtopic_rule_rows() -> list[tuple[str, str, str, int]]:
    """ref.subtopic_rules: (domain, subtopic, theme LIKE pattern, sort_order). sort_order = order in domains.yaml."""
    rows = []
    for name, v in domains()["domains"].items():
        for i, (sub, patterns) in enumerate(v.get("subtopics", {}).items()):
            rows += [(name, sub, pattern, i) for pattern in patterns]
    return rows


def subtopic_names(domain: str) -> list[str]:
    """The subtopics of one domain, in the order of domains.yaml (empty for an unknown domain)."""
    return list(domains()["domains"].get(domain, {}).get("subtopics", {}))


def region_names() -> list[str]:
    return list(regions()["regions"])


def domain_names() -> list[str]:
    return list(domains()["domains"])


# ----------------------------------------------------------------------------- the agent's lookup tool
def _matches(term: str, name: str, synonyms: list[str]) -> bool:
    name = name.lower()
    return term in name or name in term or any(term in s or s in term for s in synonyms)


def lookup(term: str) -> dict[str, Any]:
    """Find everything in the semantic layer that matches `term` (case-insensitive).

    Returns matching metrics (with their SQL formula), news domains, regions, event types (CAMEO codes),
    classes and dimensions, plus the caveat. Empty sections mean "not defined here".
    """
    onto, t = load(), term.lower().strip()
    hits: dict[str, Any] = {"term": term, "metrics": {}, "domains": {}, "subtopics": {}, "regions": {}, "event_types": {},
                            "classes": {}, "dimensions": {}}

    for name, m in onto["metrics"].items():
        if _matches(t, name.replace("_", " "), m.get("synonyms", [])):
            hits["metrics"][name] = {"sql": m["sql"], "table": m["table"], "description": m["description"]}

    for name, d in domains()["domains"].items():
        if _matches(t, name, d.get("synonyms", [])):
            hits["domains"][name] = {"description": d["description"],
                                     "how_to_filter": "JOIN gold.bridge_article_domain USING (article_id) "
                                                      f"WHERE domain = '{name}'"}

    for name, d in domains()["domains"].items():
        for sub in d.get("subtopics", {}):
            if t and (t in sub.lower() or sub.lower() in t):
                hits["subtopics"][sub] = {"domain": name,
                                          "how_to_filter": "JOIN gold.bridge_article_subtopic USING (article_id) "
                                                           f"WHERE subtopic = '{sub}'"}

    for region, countries in regions()["regions"].items():
        if t in region.lower() or t in {"mena", "middle east"} and region.startswith("Middle East"):
            hits["regions"][region] = {"countries": len(countries),
                                       "how_to_filter": f"JOIN gold.dim_country ... WHERE region = '{region}'"}
        for fips, name in countries.items():
            if t == name.lower():
                hits["regions"][region] = {"country": name, "country_fips": fips}

    for code, (name, quad, synonyms) in onto["cameo_root_codes"].items():
        if _matches(t, name, synonyms):
            hits["event_types"][code] = {"name": name, "quad_class": quad}

    for name, c in onto["classes"].items():
        if t in name.lower():
            hits["classes"][name] = c

    for name, d in onto["dimensions"].items():
        if t in name:
            hits["dimensions"][name] = d

    hits["caveat"] = onto["caveat"]
    return hits
