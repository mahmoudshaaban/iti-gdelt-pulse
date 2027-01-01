"""Data access for the News Hub: every number on every page comes through this file.

Three ideas students should take away:

1. Read-only, short-lived connections. The pipeline writes the same DuckDB file and DuckDB allows
   one writer, so we open, read and close for every query instead of holding a connection open.
2. Bound parameters (`?`) for anything a user typed or picked. User text is never formatted into SQL,
   so a search for `'; DROP TABLE ...` is just a search that finds nothing.
3. One definition per metric. Formulas such as `article_count` are read from the semantic layer
   (3-semantics/ontology.yaml), so this dashboard, the agents and the Databricks metric view agree.

Editions (3-semantics/editions.yaml): the AI & data edition and the world edition read the same warehouse. The only
difference for article queries is one condition, added in article_where() (and edition_where() for the few queries
that read gold.fct_articles without the filters).
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Any

import duckdb
import pandas as pd
import streamlit as st

from pulse.core import editions
from pulse.core.config import WAREHOUSE
from pulse.semantics import ontology as semantics

# Tone slider bounds. GDELT tone runs from -100 to +100 but news sits between about -25 and +25.
# A slider pushed to an end means "no limit on that side" (so extreme or missing tone is not hidden).
TONE_MIN, TONE_MAX = -30.0, 30.0


# ----------------------------------------------------------------------------- running SQL
def warehouse_stamp() -> tuple[int, int]:
    """Changes whenever the pipeline rewrites the file. Part of the cache key, so a rebuild refreshes every chart."""
    stamp = (0, 0)
    for path in (WAREHOUSE, WAREHOUSE.with_name(WAREHOUSE.name + ".wal")):
        if path.exists():
            s = path.stat()
            stamp = (stamp[0] + s.st_mtime_ns, stamp[1] + s.st_size)
    return stamp


@st.cache_data(show_spinner=False, max_entries=1000)
def _cached_query(query: str, params: tuple[Any, ...], stamp: tuple[int, int]) -> pd.DataFrame:
    # `stamp` is not used in the body: it only makes the cache key change after a rebuild.
    con = duckdb.connect(str(WAREHOUSE), read_only=True)
    try:
        return con.execute(query, list(params)).df()
    finally:
        con.close()


def run(query: str, params: tuple[Any, ...] | list[Any] = ()) -> pd.DataFrame:
    """Run one read-only query with bound parameters and return a DataFrame (cached until the next rebuild)."""
    return _cached_query(query, tuple(params), warehouse_stamp())


def marks(values: tuple[str, ...] | list[str]) -> str:
    """`?, ?, ?` for an IN list. Only question marks are generated: the values themselves stay parameters."""
    return ", ".join("?" for _ in values)


# ----------------------------------------------------------------------------- the semantic layer
def metric(name: str) -> str:
    """The SQL formula of a metric, exactly as written in 3-semantics/ontology.yaml."""
    return str(semantics.load()["metrics"][name]["sql"])


def metric_help(name: str) -> str:
    m = semantics.load()["metrics"][name]
    return f"{m['description']}  Formula: {m['sql']}"


# ----------------------------------------------------------------------------- the edition
def edition() -> editions.Edition:
    """The edition of this page view: ?edition= in the URL, else this session's choice, else PULSE_EDITION / the default.

    prefs.bar() writes it back into the URL after a page change, like the language.
    """
    return editions.get(st.query_params.get("edition") or st.session_state.get("_edition"))


def edition_where(alias: str = "a") -> str:
    """The edition's condition on gold.fct_articles (`a.in_focus` in ai_data). SQL from editions.yaml, never user input."""
    return edition().article_sql(alias)


def trend_domain() -> str | None:
    """Pages on the daily tables (no single articles in history) follow this domain in the edition; None = all domains."""
    return edition().trend_domain


# ----------------------------------------------------------------------------- filters
@dataclass(frozen=True)
class Filters:
    """What the filter bar selected. Frozen (hashable) so it can be part of a cache key."""

    regions: tuple[str, ...] = ()          # empty = the whole world
    countries: tuple[str, ...] = ()        # FIPS codes; empty = every country in the regions
    domains: tuple[str, ...] = ()          # empty = every domain
    subtopics: tuple[str, ...] = ()        # empty = every subtopic of the chosen domains
    start: dt.date | None = None
    end: dt.date | None = None
    keyword: str = ""
    sources: tuple[str, ...] = ()
    tone: tuple[float, float] = (TONE_MIN, TONE_MAX)
    since: dt.datetime | None = None       # only articles published at or after this time (the Feed's time window)
    source_types: tuple[str, ...] = ()     # values of gold.fct_articles.source (gdelt_gkg, rss, hn ...); empty = all


def article_where(f: Filters, domains: tuple[str, ...] | None = None) -> tuple[str, list[Any]]:
    """The WHERE clause (on alias `a` = gold.fct_articles) for the current filters, plus its parameters.

    `domains` overrides the chosen category (to count another category with the same window and region).
    The first clause is the edition's (editions.yaml): every news page of the edition reads only its articles.
    """
    clauses: list[str] = [edition_where("a")]
    params: list[Any] = []
    if f.start and f.end:
        clauses.append("a.published_date BETWEEN ? AND ?")
        params += [f.start, f.end]
    if f.since:
        clauses.append("a.published_at >= ?")
        params.append(f.since)
    if f.subtopics:
        clauses.append("a.article_id IN (SELECT article_id FROM gold.bridge_article_subtopic "
                       f"WHERE subtopic IN ({marks(f.subtopics)}))")
        params += list(f.subtopics)
    doms = f.domains if domains is None else domains
    if doms:  # many-to-many: an article can be Politics AND Economy, so filter through the bridge table
        clauses.append(f"a.article_id IN (SELECT article_id FROM gold.bridge_article_domain WHERE domain IN ({marks(doms)}))")
        params += list(doms)
    if f.countries:  # an article belongs to every country it mentions
        clauses.append("a.article_id IN (SELECT article_id FROM gold.bridge_article_country "
                       f"WHERE country_fips IN ({marks(f.countries)}))")
        params += list(f.countries)
    elif f.regions:
        clauses.append("a.article_id IN (SELECT b.article_id FROM gold.bridge_article_country b "
                       f"JOIN gold.dim_country c USING (country_fips) WHERE c.region IN ({marks(f.regions)}))")
        params += list(f.regions)
    if f.sources:
        clauses.append(f"a.source_name IN ({marks(f.sources)})")
        params += list(f.sources)
    if f.source_types:  # provenance: GDELT, blogs, Hacker News, papers (3-semantics/sources.yaml)
        clauses.append(f"a.source IN ({marks(f.source_types)})")
        params += list(f.source_types)
    if f.keyword.strip():  # contains() has no wildcards, so a typed % or _ means itself
        kw = f.keyword.strip().lower()
        clauses.append("(contains(lower(coalesce(a.title, '')), ?) OR contains(coalesce(a.persons, ''), ?) "
                       "OR contains(coalesce(a.organizations, ''), ?))")
        params += [kw, kw, kw]
    if f.tone[0] > TONE_MIN:
        clauses.append("a.tone >= ?")
        params.append(f.tone[0])
    if f.tone[1] < TONE_MAX:
        clauses.append("a.tone <= ?")
        params.append(f.tone[1])
    return " AND ".join(clauses), params


def articles_cte(f: Filters, domains: tuple[str, ...] | None = None) -> tuple[str, list[Any]]:
    """`WITH fa AS (...)`: the filtered articles. Every news query starts from `fa`, so all charts agree."""
    where, params = article_where(f, domains)
    return f"WITH fa AS (SELECT a.* FROM gold.fct_articles a WHERE {where}) ", params


def articles(f: Filters, body: str, domains: tuple[str, ...] | None = None, extra: tuple[Any, ...] = ()) -> pd.DataFrame:
    """Run `body` (a SELECT that reads from `fa`) on the filtered articles. `extra` = parameters used in `body`."""
    cte, params = articles_cte(f, domains)
    return run(cte + body, [*params, *extra])


def scope_country_clause(f: Filters, alias: str = "c") -> tuple[str, list[Any]]:
    """Restrict country-level charts to the countries in scope (so the World map follows the Scope filter)."""
    if f.countries:
        return f"{alias}.country_fips IN ({marks(f.countries)})", list(f.countries)
    if f.regions:
        return f"{alias}.region IN ({marks(f.regions)})", list(f.regions)
    return "TRUE", []


def events_where(f: Filters) -> tuple[str, list[Any]]:
    """WHERE clause for the CAMEO events tables (alias `e`, joined to dim_country `c`).

    Events have no domain, keyword, source or tone per article, so only date and geography apply.
    """
    clauses, params = [], []
    if f.start and f.end:
        clauses.append("e.event_date BETWEEN ? AND ?")
        params += [f.start, f.end]
    if f.since:
        clauses.append("e.event_date >= ?")
        params.append(f.since.date())
    geo, geo_params = scope_country_clause(f)
    clauses.append(geo)
    return " AND ".join(clauses), params + geo_params


# ----------------------------------------------------------------------------- options for the filter bar
def date_bounds() -> tuple[dt.date, dt.date]:
    df = run(f"SELECT MIN(d) AS lo, MAX(d) AS hi FROM (SELECT published_date AS d FROM gold.fct_articles a "
             f"WHERE {edition_where('a')} UNION ALL SELECT event_date FROM gold.fct_events_daily)")
    lo, hi = df.lo[0], df.hi[0]
    if pd.isna(lo):
        today = dt.date.today()
        return today, today
    return pd.Timestamp(lo).date(), pd.Timestamp(hi).date()


def countries_in(regions: tuple[str, ...]) -> pd.DataFrame:
    """Countries (with article counts) in the chosen regions, busiest first, for the dependent multiselect."""
    where = f"WHERE c.region IN ({marks(regions)})" if regions else ""
    return run(f"""SELECT c.country_fips, c.country_name, c.region, COUNT(DISTINCT b.article_id) AS articles
                   FROM gold.dim_country c LEFT JOIN (
                       SELECT x.country_fips, x.article_id FROM gold.bridge_article_country x
                       JOIN gold.fct_articles a USING (article_id) WHERE {edition_where('a')}) b USING (country_fips)
                   {where} GROUP BY ALL ORDER BY articles DESC, c.country_name""", regions)


def sources() -> pd.DataFrame:
    return run(f"SELECT source_name, {metric('article_count')} AS articles FROM gold.fct_articles a "
               f"WHERE source_name IS NOT NULL AND {edition_where('a')} GROUP BY 1 ORDER BY 2 DESC, 1")


def domain_list() -> list[str]:
    """Domains in teaching order (sort_order from the semantic layer)."""
    return run("SELECT domain FROM gold.dim_domain ORDER BY sort_order").domain.tolist()


def latest_time() -> dt.datetime | None:
    """The newest article's time: the data's 'now' for '5 h ago' and for the time windows."""
    df = run(f"SELECT MAX(published_at) AS t FROM gold.fct_articles a WHERE {edition_where('a')}")
    return None if df.empty or pd.isna(df.t[0]) else pd.Timestamp(df.t[0]).to_pydatetime()


# ----------------------------------------------------------------------------- the feed
# What one story card needs (alias s = the story row, c = its country). Shared with filters.feed().
# source ... discussion_url: the provenance badge of a card ("Hacker News · 312 points", "arXiv", "Databricks blog").
FEED_COLUMNS = """s.article_id, s.published_at, s.title, s.url, s.source_name, s.primary_domain, s.tone, s.outlets,
               c.country_name, c.country_fips, s.source, s.source_label, s.score, s.comments, s.discussion_url, s.summary,
               (SELECT string_agg(b.subtopic, ' · ' ORDER BY b.theme_hits DESC, b.subtopic)
                FROM gold.bridge_article_subtopic b
                WHERE b.article_id = s.article_id AND b.domain = s.primary_domain) AS subtopics"""


def source_counts(f: Filters) -> dict[str, int]:
    """Articles per source (gdelt_gkg, rss, hn ...) for the current filters, without the source filter itself."""
    import dataclasses

    df = articles(dataclasses.replace(f, source_types=()), "SELECT source, COUNT(*) AS n FROM fa GROUP BY 1")
    return {str(k): int(v) for k, v in zip(df.source, df.n, strict=True)}


def feed(f: Filters, limit: int, order: str = "newest") -> pd.DataFrame:
    """One row per story: the same title from several outlets is shown once, with a count (`outlets`).

    order="newest"  -> newest first (the feed)
    order="outlets" -> the stories most outlets are running first (the "top story" above the feed)
    """
    # Only two fixed ORDER BY texts can be chosen, never text from the user, so this f-string is safe.
    order_by = "s.outlets DESC, s.published_at DESC, s.article_id" if order == "outlets" else "s.published_at DESC, s.article_id"
    return articles(f, f"""
        , stories AS (                                      -- continues the `WITH fa AS (...)` of articles_cte
            SELECT fa.*, lower(trim(coalesce(fa.title, fa.url))) AS story,
                   -- DISTINCT outlets: one site repeating its own title (a press-release service) is still one outlet
                   COUNT(DISTINCT fa.source_name) OVER (PARTITION BY lower(trim(coalesce(fa.title, fa.url)))) AS outlets,
                   ROW_NUMBER() OVER (PARTITION BY lower(trim(coalesce(fa.title, fa.url)))
                                      ORDER BY fa.published_at DESC, fa.article_id) AS rn
            FROM fa)
        SELECT {FEED_COLUMNS}
        FROM stories s LEFT JOIN gold.dim_country c ON c.country_fips = s.primary_country_fips
        WHERE s.rn = 1
        ORDER BY {order_by}
        LIMIT ?""", extra=(limit,))


def category_pulse() -> pd.DataFrame:
    """Articles per category on the newest day and on the day before (worldwide), for the feed's "pulse" panel.

    Counts the edition's articles of the last two days through the domain bridge (the same numbers as the live rows
    of gold.fct_topic_daily in the world edition, and only on-topic articles in the AI & data edition).
    """
    return run(f"""
        WITH d AS (SELECT a.published_date AS day, b.domain, COUNT(DISTINCT a.article_id) AS articles
                   FROM gold.fct_articles a JOIN gold.bridge_article_domain b USING (article_id)
                   WHERE {edition_where('a')} AND a.published_date IS NOT NULL GROUP BY ALL),
             hi AS (SELECT MAX(day) AS d FROM d)
        SELECT d.domain, hi.d AS day,
               COALESCE(SUM(d.articles) FILTER (WHERE d.day = hi.d), 0) AS today,
               COALESCE(SUM(d.articles) FILTER (WHERE d.day = hi.d - 1), 0) AS before
        FROM d, hi GROUP BY ALL ORDER BY today DESC""")


def story_count(f: Filters) -> int:
    return int(articles(f, "SELECT COUNT(DISTINCT lower(trim(coalesce(title, url)))) AS n FROM fa").n[0])


# ----------------------------------------------------------------------------- trends (gold.fct_topic_daily)
def topic_level(f: Filters) -> tuple[str, list[Any]]:
    """Which rows of the trend table to read: one per domain (All), or one per subtopic of the chosen domain."""
    if f.domains:
        return "t.domain = ? AND t.subtopic <> 'All'", [f.domains[0]]
    return "t.domain <> 'All' AND t.subtopic = 'All'", []


def trend_bounds() -> tuple[dt.date, dt.date]:
    df = run("SELECT MIN(day) AS lo, MAX(day) AS hi FROM gold.fct_topic_daily")
    if df.empty or pd.isna(df.lo[0]):
        today = dt.date.today()
        return today, today
    return pd.Timestamp(df.lo[0]).date(), pd.Timestamp(df.hi[0]).date()
