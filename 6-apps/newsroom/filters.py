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

import datetime as dt
from typing import Any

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


def defaults() -> dict[str, Any]:
    return {"f_domain": ALL, "f_sub": ALL, "f_region": WORLD, "f_country": "", "f_query": "", "f_window": "7d"}


def _init() -> None:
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
    return Filters(regions=() if region == WORLD else (region,),
                   countries=(s["f_country"],) if s["f_country"] else (),
                   domains=() if domain == ALL else (domain,),
                   subtopics=() if sub == ALL or domain == ALL else (sub,),
                   keyword=s["f_query"], since=since)


def _counts(f: Filters, column: str) -> dict[str, int]:
    """Articles per domain (or per subtopic) for the current window, region and search: the numbers on the tabs."""
    if column == "domain":
        df = queries.articles(Filters(regions=f.regions, countries=f.countries, keyword=f.keyword, since=f.since),
                              "SELECT b.domain AS k, COUNT(DISTINCT fa.article_id) AS n "
                              "FROM fa JOIN gold.bridge_article_domain b USING (article_id) GROUP BY 1")
        total = queries.articles(Filters(regions=f.regions, countries=f.countries, keyword=f.keyword, since=f.since),
                                 "SELECT COUNT(*) AS n FROM fa").n[0]
        return {ALL: int(total), **dict(zip(df.k, df.n.astype(int), strict=True))}
    df = queries.articles(Filters(regions=f.regions, countries=f.countries, domains=f.domains, keyword=f.keyword,
                                  since=f.since),
                          "SELECT s.subtopic AS k, COUNT(DISTINCT fa.article_id) AS n FROM fa "
                          "JOIN gold.bridge_article_subtopic s USING (article_id) WHERE s.domain = ? GROUP BY 1",
                          extra=(f.domains[0],))
    total = queries.articles(Filters(regions=f.regions, countries=f.countries, domains=f.domains, keyword=f.keyword,
                                     since=f.since), "SELECT COUNT(*) AS n FROM fa").n[0]
    return {ALL: int(total), **dict(zip(df.k, df.n.astype(int), strict=True))}


def bar(window: bool = True, search: bool = True, region: bool = True, subtopics: bool = True,
        categories: bool = True) -> Filters:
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
    st.session_state["_filters"] = f
    return f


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

