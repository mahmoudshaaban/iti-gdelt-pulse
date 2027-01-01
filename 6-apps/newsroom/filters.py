"""The filter bar at the top of the news pages: categories, subcategories, search, region and time window.

Designed like a news reader, not like a BI tool:
- one row of category tabs (All · Politics · Economy ...), with how many articles each has right now
- under it, the subcategories of the chosen category (Economy -> Markets & finance, Prices & inflation ...)
- one line for search, region and time window
Everything else (tone, sources...) was dropped from the screen: fewer controls, faster browsing.

How state works (worth knowing for any Streamlit app):
- each widget has a `key`; its value lives in st.session_state[key] and survives page changes,
  so the Feed, the World map and the agents all see the same choice
- defaults are written into session_state ONCE, and widgets are created without `value=`/`default=`
  (giving both makes Streamlit warn)
- a click on a chart cannot change a widget that is already drawn, so it leaves a note in
  st.session_state["_pending"] and reruns; the note is applied here, before the widgets are drawn

How translation works here: a widget's options are the English values from the semantic layer ("Economy",
"Europe & Central Asia"), because SQL and session_state need them; `format_func` turns each value into the
text the reader sees (i18n.name for ontology names, t() for our own words). Switching language never resets a filter.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
from typing import Any

import pandas as pd
import streamlit as st

import i18n
import queries
import ui
from i18n import t
from pulse.semantics import ontology as semantics
from queries import Filters

# The option VALUES stay English ("All", "World", "Economy"...): they go into SQL and into session_state.
# Only what the reader sees is translated, with format_func (see bar()).
ALL = "All"
WORLD = "World"
WINDOWS = ["24h", "3d", "7d"]                        # labels: filters.windows.<value> in locales/<lang>/filters.yaml
WINDOW_HOURS = {"24h": 24, "3d": 72, "7d": 168}
# Source pills (labels: filters.source.<group>): a group = one or more values of gold.fct_articles.source
# (3-semantics/sources.yaml). Shown only when the edition has more than one group (ai_data; the world edition is GDELT).
SOURCE_GROUPS = {"gdelt": ("gdelt_gkg", "gdelt_doc"), "blogs": ("rss",), "hn": ("hn",), "papers": ("arxiv", "hf_papers")}


def defaults() -> dict[str, Any]:
    return {"f_domain": ALL, "f_sub": ALL, "f_region": WORLD, "f_country": "", "f_query": "", "f_window": "7d", "f_tag": "",
            "f_source": ALL}


def _init() -> None:
    if "f_tag" not in st.session_state:                 # a shared link such as ?tag=person:donald trump opens filtered
        st.session_state["f_tag"] = str(st.query_params.get("tag", ""))
    for key, value in defaults().items():
        st.session_state.setdefault(key, value)
    st.session_state.update(st.session_state.pop("_pending", {}))


def set_filter(page: str | None = None, **values: Any) -> None:
    """Called from a chart click or a 'show me' button: remember the new values and rerun (see the module docstring).

    `page` (e.g. "views/feed.py") opens that page with the new filters, such as "read these stories" from Trends.
    """
    st.session_state["_pending"] = {f"f_{k}": v for k, v in values.items()}
    st.session_state["_chart_epoch"] = st.session_state.get("_chart_epoch", 0) + 1   # new chart keys = cleared selections
    if page:
        st.switch_page(page)
    st.rerun()


def reset() -> None:
    """Button callback: callbacks run before the script, so changing widget state here is allowed."""
    st.session_state.update(defaults())


def from_state() -> Filters:
    """The Filters object for the current choice, without drawing anything (app.py uses it for the agent pages)."""
    _init()
    s = st.session_state
    latest = queries.latest_time()
    since = latest - dt.timedelta(hours=WINDOW_HOURS.get(s["f_window"], 168)) if latest else None
    region, domain, sub = s["f_region"] or WORLD, s["f_domain"] or ALL, s["f_sub"] or ALL   # None = a tab un-clicked
    group = s.get("f_source") or ALL
    return Filters(regions=() if region == WORLD else (region,),
                   source_types=SOURCE_GROUPS.get(group, ()),
                   countries=(s["f_country"],) if s["f_country"] else (),
                   domains=() if domain == ALL else (domain,),
                   subtopics=() if sub == ALL or domain == ALL else (sub,),
                   keyword=s["f_query"], since=since)


def _counts(f: Filters, column: str) -> dict[str, int]:
    """Articles per domain (or per subtopic) for the current window, region and search: the numbers on the tabs."""
    if column == "domain":
        scope = Filters(regions=f.regions, countries=f.countries, keyword=f.keyword, since=f.since, source_types=f.source_types)
        df = queries.articles(scope, "SELECT b.domain AS k, COUNT(DISTINCT fa.article_id) AS n "
                                     "FROM fa JOIN gold.bridge_article_domain b USING (article_id) GROUP BY 1")
        total = queries.articles(scope, "SELECT COUNT(*) AS n FROM fa").n[0]
        return {ALL: int(total), **dict(zip(df.k, df.n.astype(int), strict=True))}
    df = queries.articles(Filters(regions=f.regions, countries=f.countries, domains=f.domains, keyword=f.keyword,
                                  since=f.since, source_types=f.source_types),
                          "SELECT s.subtopic AS k, COUNT(DISTINCT fa.article_id) AS n FROM fa "
                          "JOIN gold.bridge_article_subtopic s USING (article_id) WHERE s.domain = ? GROUP BY 1",
                          extra=(f.domains[0],))
    total = queries.articles(Filters(regions=f.regions, countries=f.countries, domains=f.domains, keyword=f.keyword,
                                     since=f.since, source_types=f.source_types), "SELECT COUNT(*) AS n FROM fa").n[0]
    return {ALL: int(total), **dict(zip(df.k, df.n.astype(int), strict=True))}


def bar(window: bool = True, search: bool = True, region: bool = True, subtopics: bool = True,
        categories: bool = True, sources: bool = True) -> Filters:
    """Draw the filter bar and return what it selects.

    Pages hide what they cannot use: Trends has its own periods and no regions (history is counted per topic).
    """
    _init()
    s = st.session_state
    domains = [ALL, *queries.domain_list()]
    if s["f_domain"] not in domains:                        # None (the selected tab clicked again) or a removed domain
        s["f_domain"] = ALL

    picked = None
    if categories:
        counts = _counts(from_state(), "domain")
        # Labels are built NOW, during the page run, and format_func only looks them up. A lambda that called t()
        # later could run outside the page (tests do that) and read the wrong language.
        tab_labels = {d: i18n.bidi(f"{_domain_label(d)} · {counts.get(d, 0):,}") for d in domains}
        picked = st.segmented_control(t("filters.category"), domains, key="f_domain", label_visibility="collapsed",
                                      format_func=tab_labels.get)
    if subtopics and picked and picked != ALL:
        subs = [ALL, *semantics.subtopic_names(picked)]
        if s["f_sub"] not in subs:
            s["f_sub"] = ALL
        sub_counts = _counts(from_state(), "subtopic")
        chip_labels = {x: i18n.bidi(f"{i18n.name('subtopic', x)} {sub_counts.get(x, 0):,}") for x in subs}
        chip_labels[ALL] = t("filters.all_in", domain=_domain_label(picked))   # "All Economy" / "كل الاقتصاد"
        st.pills(t("filters.subcategory"), subs, key="f_sub", label_visibility="collapsed", format_func=chip_labels.get)

    if sources:
        source_pills()
    c1, c2, c3, c4 = st.columns([4, 2, 2, 1], vertical_alignment="bottom")
    if search:
        c1.text_input(t("filters.search"), key="f_query", placeholder=t("filters.search_placeholder"),
                      label_visibility="collapsed")
    if region:
        region_labels = {r: i18n.name("region", r) for r in semantics.region_names()}
        region_labels[WORLD] = t("common.words.world")
        c2.selectbox(t("filters.region"), [WORLD, *semantics.region_names()], key="f_region", label_visibility="collapsed",
                     format_func=region_labels.get)
    if window:
        window_labels = {w: t(f"filters.windows.{w}") for w in WINDOWS}
        c3.selectbox(t("filters.time"), WINDOWS, key="f_window", format_func=window_labels.get, label_visibility="collapsed")
    c4.button(t("filters.reset"), on_click=reset, width="stretch", help=t("filters.reset_help"))
    f = from_state()
    if f.countries:
        name = country_names().get(f.countries[0], f.countries[0])
        if st.button(t("filters.country_chip", name=name), icon=":material/close:", help=t("filters.country_chip_help")):
            set_filter(country="")
    active = tag()
    if active:                                              # the tag chip: what is filtered, and a click removes it
        st.button(t("filters.tag_chip", name=ui.tag_label(*active)), icon=":material/close:", key="tag-chip",
                  help=t("filters.tag_chip_help"), on_click=set_tag, args=("",), type="primary")
    _tag_to_url()
    st.session_state["_filters"] = f
    return f


def daily_bar(**kwargs: Any) -> Filters:
    """bar() for the pages built on the daily tables (Trends, Outlook, World map).

    History is stored as daily counts per topic, not as articles, so these pages cannot apply the edition's article
    rule. An edition with a `trend_domain` (ai_data: Technology) shows that domain and its subcategories instead,
    without category tabs, and says so in one line.
    """
    locked = queries.trend_domain()
    if locked is None:
        return bar(**kwargs)
    f = bar(**{**kwargs, "categories": False, "sources": False})
    st.caption(t("common.edition.daily_note", domain=i18n.name("domain", locked)))
    return dataclasses.replace(f, domains=(locked,), subtopics=(), source_types=())


def source_pills() -> None:
    """Pills under the categories: All · GDELT news · Blogs · Hacker News · Papers, with counts, when there is a choice.

    The counts follow the other filters (category, search, region, window); the world edition holds GDELT rows only,
    so it draws nothing.
    """
    s = st.session_state
    counts = queries.source_counts(from_state())
    groups = [g for g, kinds in SOURCE_GROUPS.items() if any(counts.get(k) for k in kinds)]
    if s.get("f_source") not in (ALL, *groups):
        s["f_source"] = ALL
    if len(groups) < 2 and s.get("f_source") in (ALL, None):
        return
    sizes = {g: sum(counts.get(k, 0) for k in SOURCE_GROUPS[g]) for g in groups}
    labels = {g: i18n.bidi(f"{t(f'filters.source.{g}')} {sizes[g]:,}") for g in groups}
    labels[ALL] = t("filters.source.all")
    st.pills(t("filters.source.label"), [ALL, *groups], key="f_source", format_func=labels.get,
             label_visibility="collapsed", help=t("filters.source.help"))


def country_names() -> dict[str, str]:
    """FIPS code -> country name in the reader's language, for chips and labels."""
    df = queries.countries_in(())
    return {fips: ui.country_label(fips, english) for fips, english in zip(df.country_fips, df.country_name, strict=True)}


def _domain_label(domain: str) -> str:
    """The tab text for a category: 'All' or the domain name, both in the reader's language."""
    return t("common.words.all") if domain == ALL else i18n.name("domain", domain)


def current() -> Filters:
    """The filters chosen on this run (pages without the bar, such as the agents, read them here)."""
    return st.session_state.get("_filters") or from_state()



# ----------------------------------------------------------------------------- the tag filter: people, organisations, themes
# A tag is one string "kind:value", for example "person:donald trump", "org:google" or "theme:ECON_INFLATION".
# It lives in st.session_state["f_tag"] (so every news page sees it) and in the URL (?tag=...), so a reload or a
# shared link keeps it. The Explore page and the Latest news feed apply it; Reset clears it with the other filters.
TAG_KINDS = ("person", "org", "theme")


def tag() -> tuple[str, str] | None:
    """The active tag as (kind, value), or None."""
    kind, _, value = str(st.session_state.get("f_tag") or "").partition(":")
    return (kind, value) if kind in TAG_KINDS and value else None


def tag_key(kind: str, value: str) -> str:
    """(kind, value) -> the "kind:value" string stored in session_state and in the URL."""
    return f"{kind}:{value}"


def set_tag(key: str) -> None:
    """Apply a tag ("kind:value", or "" to clear it). Safe as a widget callback: f_tag is not a widget's key."""
    st.session_state["f_tag"] = key
    st.session_state["_chart_epoch"] = st.session_state.get("_chart_epoch", 0) + 1   # chips and charts forget old clicks


def _tag_to_url() -> None:
    """Streamlit empties the URL on a page change: write the tag back (or remove it), like prefs.bar() does for lang."""
    if st.session_state.get("f_tag"):
        st.query_params["tag"] = st.session_state["f_tag"]
    elif "tag" in st.query_params:
        del st.query_params["tag"]


def tag_clause(alias: str = "a") -> tuple[str, list[Any]]:
    """SQL condition (on gold.fct_articles `alias`) for the active tag, plus its parameter. No tag: TRUE.

    persons and organizations are ';'-separated lowercase lists in the gold table, so we split them and look for an
    exact member (a "donald trump" tag must not match "donald trump jr"). Themes come from silver.article_themes.
    """
    active = tag()
    if not active:
        return "TRUE", []
    kind, value = active
    if kind == "theme":
        return f"{alias}.article_id IN (SELECT article_id FROM silver.article_themes WHERE theme = ?)", [value]
    column = "persons" if kind == "person" else "organizations"   # only two fixed column names reach the SQL text
    return f"list_contains(string_split(coalesce({alias}.{column}, ''), ';'), ?)", [value]


def articles(f: Filters, body: str, extra: tuple[Any, ...] = ()) -> pd.DataFrame:
    """queries.articles() plus the active tag: run `body` (a SELECT that reads from `fa`) on the filtered articles."""
    where, params = queries.article_where(f)
    tag_sql, tag_params = tag_clause()
    cte = f"WITH fa AS (SELECT a.* FROM gold.fct_articles a WHERE {where} AND {tag_sql}) "
    return queries.run(cte + body, [*params, *tag_params, *extra])


def story_count(f: Filters) -> int:
    """Stories (distinct headlines) for the filters and the tag: the number in the feed's caption."""
    if not tag():
        return queries.story_count(f)
    return int(articles(f, "SELECT COUNT(DISTINCT lower(trim(coalesce(title, url)))) AS n FROM fa").n[0])


def feed(f: Filters, limit: int, order: str = "newest") -> pd.DataFrame:
    """queries.feed() plus the active tag (one row per story, newest first or most outlets first).

    Without a tag this IS queries.feed(). With one, it runs the same story query on the tagged articles.
    (If the tag moves into queries.Filters one day, this copy can go.)
    """
    if not tag():
        return queries.feed(f, limit, order)
    order_by = "s.outlets DESC, s.published_at DESC, s.article_id" if order == "outlets" else "s.published_at DESC, s.article_id"
    return articles(f, f"""
        , stories AS (
            SELECT fa.*, COUNT(DISTINCT fa.source_name) OVER (PARTITION BY lower(trim(coalesce(fa.title, fa.url)))) AS outlets,
                   ROW_NUMBER() OVER (PARTITION BY lower(trim(coalesce(fa.title, fa.url)))
                                      ORDER BY fa.published_at DESC, fa.article_id) AS rn
            FROM fa)
        SELECT {queries.FEED_COLUMNS}
        FROM stories s LEFT JOIN gold.dim_country c ON c.country_fips = s.primary_country_fips
        WHERE s.rn = 1 ORDER BY {order_by} LIMIT ?""", extra=(limit,))


# Themes worth showing as tags: the ones the semantic layer (3-semantics/domains.yaml) maps to a subtopic.
# The thousands of other GKG themes (TAX_ETHNICITY, CRISISLEX_CRISISLEXREC ...) are machine noise for a reader.
CURATED_THEMES = ("SELECT DISTINCT theme FROM silver.article_themes t "
                  "WHERE EXISTS (SELECT 1 FROM ref.subtopic_rules r WHERE t.theme LIKE r.theme_pattern)")


def story_tags(article_ids: tuple[str, ...]) -> dict[str, list[tuple[str, str]]]:
    """The chips for news cards: first person, first organisation and the most specific curated theme per article."""
    if not article_ids:
        return {}
    df = queries.run(f"""
        WITH curated AS ({CURATED_THEMES}),
             popular AS (SELECT theme, COUNT(*) AS n FROM silver.article_themes WHERE theme IN (SELECT theme FROM curated)
                         GROUP BY 1),
             -- the most SPECIFIC theme: the rarest one that is still common enough (30+ articles) to be worth a click;
             -- the most common one would put "Forests, rivers, oceans" (any mention of a river) on half the cards
             top_theme AS (SELECT t.article_id, arg_min(t.theme, p.n) AS theme
                           FROM silver.article_themes t JOIN popular p USING (theme) WHERE p.n >= 30
                           AND t.article_id IN ({queries.marks(article_ids)}) GROUP BY 1)
        SELECT a.article_id, nullif(split_part(coalesce(a.persons, ''), ';', 1), '') AS person,
               nullif(split_part(coalesce(a.organizations, ''), ';', 1), '') AS org, tt.theme
        FROM gold.fct_articles a LEFT JOIN top_theme tt USING (article_id)
        WHERE a.article_id IN ({queries.marks(article_ids)})""", [*article_ids, *article_ids])
    out: dict[str, list[tuple[str, str]]] = {}
    for r in df.itertuples():
        out[r.article_id] = [(kind, value) for kind, value in (("person", r.person), ("org", r.org), ("theme", r.theme))
                             if isinstance(value, str) and value]
    return out
