"""The global sidebar filters. They apply to every news page, so you set them once and browse.

How state works (worth knowing for any Streamlit app):
- each widget has a `key`; its value lives in st.session_state[key] and survives page changes
- defaults are written into session_state ONCE, and widgets are created without `value=`/`default=`
  (giving both makes Streamlit warn, and the reset button would fight the widget)
- a chart click cannot change a widget that is already drawn, so it leaves a note in
  st.session_state["_pending"] and reruns; the note is applied here, before the widgets are drawn
"""
from __future__ import annotations

import datetime as dt
from typing import Any

import streamlit as st

import queries
from pulse.core.config import FOCUS_REGION
from pulse.semantics import ontology as semantics
from queries import TONE_MAX, TONE_MIN, Filters

SCOPES = {"focus": f"Focus region ({FOCUS_REGION})", "world": "World", "choose": "Choose regions"}


def defaults() -> dict[str, Any]:
    lo, hi = queries.date_bounds()
    return {"f_scope": "focus", "f_regions": [FOCUS_REGION], "f_countries": [], "f_domains": [], "f_dates": (lo, hi),
            "f_keyword": "", "f_sources": [], "f_tone": (TONE_MIN, TONE_MAX)}


def reset() -> None:
    """Button callback: callbacks run before the script, so changing widget state here is allowed."""
    st.session_state.update(defaults())


def set_filter(**values: Any) -> None:
    """Called from a chart click: remember the new filter values and rerun (see the module docstring)."""
    st.session_state["_pending"] = {f"f_{k}": v for k, v in values.items()}
    st.session_state["_chart_epoch"] = st.session_state.get("_chart_epoch", 0) + 1   # new chart keys = cleared selections
    st.rerun()


def sidebar() -> Filters:
    """Draw the filters and return what they select."""
    for key, value in defaults().items():
        st.session_state.setdefault(key, value)
    st.session_state.update(st.session_state.pop("_pending", {}))

    st.subheader("Filters")
    scope = st.radio("Scope", list(SCOPES), format_func=SCOPES.get, key="f_scope", horizontal=False,
                     help="Which part of the world to follow. An article belongs to every country it mentions.")
    if scope == "focus":
        regions: tuple[str, ...] = (FOCUS_REGION,)
    elif scope == "world":
        regions = ()
    else:
        regions = tuple(st.multiselect("Regions", semantics.region_names(), key="f_regions", placeholder="All regions"))

    # Dependent filter: only offer countries inside the chosen regions (busiest first).
    options = queries.countries_in(regions)
    names = dict(zip(options.country_fips, options.country_name, strict=True))
    counts = dict(zip(options.country_fips, options.articles, strict=True))
    st.session_state["f_countries"] = [c for c in st.session_state["f_countries"] if c in names]   # drop out-of-scope picks
    countries = st.multiselect("Countries", list(names), key="f_countries", placeholder="All countries in scope",
                               format_func=lambda c: f"{names[c]} ({counts[c]:,})")

    domains = st.multiselect("News domains", queries.domain_list(), key="f_domains", placeholder="All domains",
                             help="Technology, Economy, Politics... derived from GKG themes in 3-semantics/domains.yaml.")

    lo, hi = queries.date_bounds()
    picked = st.session_state["f_dates"]
    st.session_state["f_dates"] = tuple(min(max(d, lo), hi) for d in picked)   # keep inside the data after a rebuild
    dates = st.date_input("Dates", key="f_dates", min_value=lo, max_value=hi, format="YYYY-MM-DD")
    start, end = (dates[0], dates[-1]) if isinstance(dates, (tuple, list)) and dates else (lo, hi)  # half-picked range

    keyword = st.text_input("Search headlines, people, organisations", key="f_keyword", placeholder="e.g. gaza, imf, nvidia")

    src = queries.sources()
    src_counts = dict(zip(src.source_name, src.articles, strict=True))
    sources = st.multiselect("Sources", list(src_counts), key="f_sources", placeholder="All sources",
                             format_func=lambda s: f"{s} ({src_counts.get(s, 0)})")

    tone = st.slider("Tone", TONE_MIN, TONE_MAX, key="f_tone", step=0.5,
                     help="GDELT tone of the article text: below 0 is negative, above 0 positive. "
                          "Ends of the slider mean no limit.")

    st.button("Reset filters", on_click=reset, width="stretch")
    return Filters(regions=regions, countries=tuple(countries), domains=tuple(domains),
                   start=start if isinstance(start, dt.date) else lo, end=end if isinstance(end, dt.date) else hi,
                   keyword=keyword, sources=tuple(sources), tone=(float(tone[0]), float(tone[1])))


def country_names() -> dict[str, str]:
    """FIPS code -> country name, for chips and labels."""
    df = queries.countries_in(())
    return dict(zip(df.country_fips, df.country_name, strict=True))


def current() -> Filters:
    """The filters chosen in the sidebar on this run (set by app.py before the page runs)."""
    return st.session_state.get("_filters", Filters())
