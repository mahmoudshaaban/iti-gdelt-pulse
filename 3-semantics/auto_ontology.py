"""Automatic ontology construction, OFFLINE: the machine PROPOSES classes and relations, a human DECIDES.

    python 3-semantics/auto_ontology.py                 reads data/warehouse/gdelt.duckdb (run `python run.py build` first)
    python 3-semantics/auto_ontology.py --db other.duckdb --min-support 20

Tools such as NVIDIA auto-ontology (github.com/NVIDIA/auto-ontology), OntoBricks' "Generate" wizard or an LLM
reading documents (NVIDIA's txt2kg playbook) all follow the same loop:

    1. PROFILE the data          what values occur, how often, together with what        (this script: SQL)
    2. PROPOSE candidates        classes, relations, synonyms, with the EVIDENCE behind each (this script: counts)
    3. NAME and DESCRIBE them    turn "TAX_FNCACT" into "Occupation / role"                (an LLM; here: a stub)
    4. REVIEW                    a domain expert accepts, edits or rejects each candidate (a person, always)
    5. PUBLISH                   only accepted candidates go into ontology.yaml / domains.yaml, by pull request

This script does steps 1 and 2 with plain SQL on our warehouse, so it runs in a second, needs no API key and costs
nothing. It writes 3-semantics/generated/auto_ontology_candidates.yaml. NOTHING it proposes enters the ontology
by itself: the file says `status: needs_human_review`, and ontology.yaml is never opened for writing.

What it proposes (each with support counts, so a reviewer can judge the evidence):
  - candidate CLASSES from frequent GDELT theme families (e.g. TAX_FNCACT, 1,240 themes = occupations and roles),
    with how many of their articles our 7 domains already cover;
  - candidate CLASSES Person and Organization: GDELT extracts them for every article, our ontology has neither;
  - candidate RELATIONS from co-occurrence: theme pairs that appear together far more often than chance (lift),
    and person -> organisation pairs named in the same articles.

The lesson is in the review notes: co-occurrence is not meaning. "xinhua" next to a person is the news agency that
wrote the story, not the person's employer. A model can name the pattern; only a human who knows the domain can say
whether the relation is true. That is the review gate, the same idea as the approval gate for agent actions.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Any

import duckdb
import yaml

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "src"))

from pulse.core.config import WAREHOUSE  # noqa: E402
from pulse.semantics import ontology as semantics  # noqa: E402

OUT_FILE = HERE / "generated" / "auto_ontology_candidates.yaml"

# GDELT theme family: TAX_* themes carry their real family in the 2nd token (TAX_FNCACT_ATHLETE -> TAX_FNCACT);
# every other theme in its 1st token (ECON_INFLATION -> ECON, WB_135_TRANSPORT -> WB).
FAMILY_SQL = "CASE WHEN split_part(theme, '_', 1) = 'TAX' THEN 'TAX_' || split_part(theme, '_', 2) " \
             "ELSE split_part(theme, '_', 1) END"


def pascal(text: str) -> str:
    """'TAX_FNCACT' -> 'TaxFncact': a placeholder class name. A good name is the LLM's and the reviewer's job."""
    return "".join(part.capitalize() for part in re.split(r"[^A-Za-z0-9]+", text) if part)


def rows(con: duckdb.DuckDBPyConnection, sql: str, params: list[Any] | None = None) -> list[dict[str, Any]]:
    cur = con.execute(sql, params or [])
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]


# ---------------------------------------------------------------------------------------------- 1+2. profile, propose
def theme_family_classes(con: duckdb.DuckDBPyConnection, min_support: int, limit: int) -> list[dict[str, Any]]:
    """Frequent theme families -> candidate classes (or new domains / subtopics), with domain coverage."""
    found = rows(con, f"""
        WITH fam AS (SELECT article_id, theme, {FAMILY_SQL} AS family FROM silver.article_themes),
        covered AS (SELECT DISTINCT article_id FROM gold.bridge_article_domain)
        SELECT family,
               COUNT(DISTINCT fam.article_id)                               AS support,
               COUNT(DISTINCT theme)                                        AS distinct_themes,
               COUNT(DISTINCT covered.article_id)                           AS covered_by_domains,
               (SELECT COUNT(*) FROM ref.domain_rules r
                 WHERE starts_with(r.theme_pattern, family))                AS domain_patterns
        FROM fam LEFT JOIN covered USING (article_id)
        GROUP BY family HAVING COUNT(DISTINCT fam.article_id) >= ?
        ORDER BY support DESC, family LIMIT ?""", [min_support, limit])
    out = []
    for f in found:
        top = rows(con, f"""SELECT theme, COUNT(DISTINCT article_id) AS articles FROM silver.article_themes
                            WHERE {FAMILY_SQL} = ? GROUP BY theme ORDER BY articles DESC, theme LIMIT 5""", [f["family"]])
        known = f["domain_patterns"] > 0
        out.append({
            "proposed_name": pascal(f["family"]),
            "kind": "class (theme family)",
            "evidence": {"theme_family": f["family"], "support_articles": f["support"],
                         "distinct_themes": f["distinct_themes"],
                         "already_covered_by_a_domain": round(f["covered_by_domains"] / f["support"], 2)},
            "examples": [f"{t['theme']} ({t['articles']})" for t in top],
            "already_in_ontology": known,
            "suggested_action": "already used in domains.yaml: check the patterns still fit" if known
            else "decide: new domain, new subtopic, a class of its own, or ignore",
            "review": "pending",
        })
    return out


def entity_classes(con: duckdb.DuckDBPyConnection, onto: dict[str, Any]) -> list[dict[str, Any]]:
    """GDELT names people and organisations in every article; propose them when the ontology has no such class."""
    out = []
    for column, name in (("persons", "Person"), ("organizations", "Organization")):
        stats = rows(con, f"""
            WITH m AS (SELECT DISTINCT article_id, trim(x) AS v
                       FROM (SELECT article_id, UNNEST(string_split({column}, ';')) AS x
                             FROM gold.fct_articles WHERE {column} IS NOT NULL) WHERE trim(x) <> '')
            SELECT COUNT(DISTINCT article_id) AS support, COUNT(DISTINCT v) AS distinct_values FROM m""")[0]
        top = rows(con, f"""
            SELECT v, COUNT(DISTINCT article_id) AS articles
            FROM (SELECT article_id, trim(UNNEST(string_split({column}, ';'))) AS v FROM gold.fct_articles
                  WHERE {column} IS NOT NULL) WHERE v <> '' GROUP BY v ORDER BY articles DESC, v LIMIT 5""")
        out.append({
            "proposed_name": name,
            "kind": "class (named entity)",
            "evidence": {"column": f"gold.fct_articles.{column}", "support_articles": stats["support"],
                         "distinct_values": stats["distinct_values"]},
            "examples": [f"{t['v']} ({t['articles']})" for t in top],
            "already_in_ontology": name in onto["classes"],
            "suggested_action": f"add class {name} (table: a new gold.dim_{name.lower()} built from the "
                                f"{column} column) and relation Article mentions{name} {name}; needs entity "
                                "resolution first (spellings, duplicates)",
            "review": "pending",
        })
    return out


def theme_relations(con: duckdb.DuckDBPyConnection, min_support: int, top_themes: int, limit: int) -> list[dict[str, Any]]:
    """Theme pairs that occur together much more than chance -> candidate 'related to' links (lift > 1)."""
    found = rows(con, """
        WITH n AS (SELECT COUNT(DISTINCT article_id) AS total FROM silver.article_themes),
        top AS (SELECT theme, COUNT(DISTINCT article_id) AS cnt FROM silver.article_themes
                GROUP BY theme ORDER BY cnt DESC, theme LIMIT ?),
        t AS (SELECT DISTINCT a.article_id, a.theme FROM silver.article_themes a JOIN top USING (theme)),
        pairs AS (SELECT x.theme AS a, y.theme AS b, COUNT(*) AS support
                  FROM t x JOIN t y ON x.article_id = y.article_id AND x.theme < y.theme
                  GROUP BY 1, 2 HAVING COUNT(*) >= ?)
        SELECT p.a, p.b, p.support,
               ROUND(p.support / ta.cnt, 2)                                   AS confidence_a_to_b,
               ROUND(p.support * n.total / (ta.cnt * tb.cnt), 2)              AS lift
        FROM pairs p JOIN top ta ON ta.theme = p.a JOIN top tb ON tb.theme = p.b, n
        WHERE split_part(p.a, '_', 1) <> split_part(p.b, '_', 1)      -- skip pairs from the same family (trivial)
        ORDER BY lift DESC, support DESC, p.a, p.b LIMIT ?""", [top_themes, min_support, limit])
    return [{"proposed_name": "relatedTo", "kind": "relation (theme co-occurrence)",
             "from": f["a"], "to": f["b"],
             "evidence": {"support_articles": f["support"], "confidence": float(f["confidence_a_to_b"]),
                          "lift": float(f["lift"])},
             "suggested_action": "if the link is real, put both themes in the same domain or subtopic "
                                 "(domains.yaml), or record it as skos:related",
             "review": "pending"} for f in found]


def person_org_relations(con: duckdb.DuckDBPyConnection, min_support: int, limit: int) -> list[dict[str, Any]]:
    """Person and organisation named in the same articles -> candidate 'affiliatedWith' (often wrong: review!)."""
    found = rows(con, """
        WITH p AS (SELECT DISTINCT article_id, trim(UNNEST(string_split(persons, ';'))) AS person
                   FROM gold.fct_articles WHERE persons IS NOT NULL),
        o AS (SELECT DISTINCT article_id, trim(UNNEST(string_split(organizations, ';'))) AS org
              FROM gold.fct_articles WHERE organizations IS NOT NULL),
        pc AS (SELECT person, COUNT(*) AS cnt FROM p WHERE person <> '' GROUP BY 1)
        SELECT p.person, o.org, COUNT(*) AS support, ROUND(COUNT(*) / ANY_VALUE(pc.cnt), 2) AS confidence
        FROM p JOIN o USING (article_id) JOIN pc USING (person)
        WHERE p.person <> '' AND o.org <> ''
        GROUP BY 1, 2 HAVING COUNT(*) >= ?
        ORDER BY support DESC, confidence DESC, p.person, o.org LIMIT ?""", [min_support, limit])
    return [{"proposed_name": "affiliatedWith", "kind": "relation (person-organisation co-mention)",
             "from": f"Person: {f['person']}", "to": f"Organization: {f['org']}",
             "evidence": {"support_articles": f["support"], "confidence": float(f["confidence"])},
             "suggested_action": "co-mention is not affiliation: the organisation may be the news agency, "
                                 "a rival or a place; accept only with an outside source",
             "review": "pending"} for f in found]


# ---------------------------------------------------------------------------------------------- 3. name (LLM hook)
def name_candidates(candidates: dict[str, list[dict[str, Any]]]) -> dict[str, list[dict[str, Any]]]:
    """Where an LLM plugs in. Offline, this keeps the placeholder names.

    In a real pipeline, send each candidate's evidence and examples (never whole tables) to a model and ask for a
    business name, a one-line definition and synonyms, for example:
      - NVIDIA auto-ontology does this step with Nemotron models served by NVIDIA NIM (its Build toolkit names
        terms and writes descriptions); its MCP server then exposes the reviewed terms to agents;
      - an agentic_core agent with Claude and a READ-only tool over this file, whose output_contract is this YAML;
      - OntoBricks' Generate wizard (Detect -> Review -> Complete) on Databricks.
    Whatever model you use, it writes into the SAME review file, `review: pending`. The gate does not move.
    """
    return candidates


# ---------------------------------------------------------------------------------------------- 4. the review file
HEADER = """\
# GENERATED by 3-semantics/auto_ontology.py from the warehouse. Do not edit by hand; re-run it instead.
#
# REVIEW GATE: these are MACHINE PROPOSALS, not ontology. Nothing here is used by the agents, the app or Databricks.
# A domain expert reads each candidate, sets review: accepted | rejected | edited, and copies only accepted ones
# into 3-semantics/ontology.yaml or domains.yaml in a pull request (then `python run.py build` and the evals).
# Typical traps: a theme family that is GDELT plumbing (GENERAL_*, CRISISLEX_*), a co-mention that is not a
# relation, the same person spelled three ways, an "organisation" that is the outlet that wrote the story.
"""


def propose(db: Path, min_support: int = 25, limit: int = 12) -> dict[str, Any]:
    """Profile the warehouse (read-only) and return the review document. Raises if the warehouse is missing."""
    if not Path(db).exists():
        raise FileNotFoundError(f"{db} not found: run `python run.py build` first")
    onto = semantics.load()
    con = duckdb.connect(str(db), read_only=True)
    try:
        articles = con.execute("SELECT COUNT(*) FROM gold.fct_articles").fetchone()[0]   # type: ignore[index]
        candidates = name_candidates({
            "classes": entity_classes(con, onto) + theme_family_classes(con, min_support, limit),
            "relations": theme_relations(con, min_support, top_themes=60, limit=limit)
                         + person_org_relations(con, max(3, min_support // 5), limit),
        })
    finally:
        con.close()
    return {
        "status": "needs_human_review",
        "gate": {"approved": False, "reviewer": None,
                 "rule": "A person reviews every candidate. Only accepted ones are copied into ontology.yaml or "
                         "domains.yaml, by pull request. This file is never read by the agents."},
        "method": {"steps": ["profile (SQL)", "propose with support counts", "name (LLM hook: off)", "human review"],
                   "min_support": min_support, "articles_profiled": int(articles),
                   "llm": "none: offline illustration (see name_candidates in auto_ontology.py)"},
        "compare_with": "3-semantics/ontology.yaml (classes: " + ", ".join(onto["classes"]) + ")",
        "candidate_classes": candidates["classes"],
        "candidate_relations": candidates["relations"],
    }


def write(doc: dict[str, Any], out: Path = OUT_FILE) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(HEADER + yaml.safe_dump(doc, sort_keys=False, allow_unicode=True, width=120), encoding="utf-8")
    return out


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--db", type=Path, default=WAREHOUSE, help="DuckDB warehouse to profile (read-only)")
    p.add_argument("--min-support", type=int, default=25, help="minimum number of articles behind a candidate")
    p.add_argument("--out", type=Path, default=OUT_FILE)
    a = p.parse_args()
    doc = propose(a.db, a.min_support)
    path = write(doc, a.out)
    print(f"wrote {path.relative_to(ROOT) if path.is_relative_to(ROOT) else path}: "
          f"{len(doc['candidate_classes'])} candidate classes, {len(doc['candidate_relations'])} candidate relations "
          "-> status: needs_human_review (nothing was added to ontology.yaml)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
