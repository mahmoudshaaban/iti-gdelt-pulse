"""GDELT Pulse News Hub: one place to follow world news, and a tour of an agentic data product.

    python iti-gdelt-pulse/run.py          (builds the warehouse if needed, then opens this app)

How this app is organised (read in this order):
    app.py        this file: page setup, the top bar (language, theme), the sidebar, the page list (st.navigation)
    i18n.py       translations: t("feed.title") reads locales/<en|ar|de>/feed.yaml; name() for ontology names
    prefs.py      the reader's language and theme, kept in the URL; right-to-left layout for Arabic
    filters.py    the filter bar (category tabs, subcategory chips, search, region, time) -> a Filters object
    queries.py    every SQL query: read-only connections, bound parameters, metric formulas from the ontology
    ui.py         colours per domain, lesson line, headline cards, agent traces, Mermaid diagrams (defined once)
    academy.py    helpers for the Academy pages: live excerpts from the repo, GitHub links, callouts, quizzes
    views/*.py    one file per page

Editions (3-semantics/editions.yaml): the AI & data edition is the default; the world edition opens with ?edition=world
or PULSE_EDITION=world. The edition hides pages here, picks the articles in queries.article_where() and the languages
in prefs.bar().

Pages, grouped the way the lecture runs:
    News         Latest news · World map · Trends · Outlook        (data engineering, semantic layer, forecasting)
    Agents       Ask the analyst · Daily briefing · Chaos lab + Ops  (agentic AI, human in the loop)
    Trust        Data trust                                         (data contracts)
    Academy      Start here · Foundations · Ontologies · Contracts · Agentic · Harness · Specs · Project map · Quiz
                 (self-study: how the demo was built end to end, with live excerpts, diagrams and quizzes)
"""
from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

HERE = Path(__file__).resolve().parent                  # 6-apps/newsroom/
ROOT = HERE.parents[1]                                  # iti-gdelt-pulse/
for path in (HERE, ROOT / "src"):                       # so `import queries` and `import pulse` work from anywhere
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import filters  # noqa: E402
import i18n  # noqa: E402
import prefs  # noqa: E402
import queries  # noqa: E402
import ui  # noqa: E402
from i18n import t  # noqa: E402
from pulse.apps import local  # noqa: E402

# Branding: the session is run at ITI (Information Technology Institute), so its logo is on every page.
ASSETS = HERE / "assets"
ITI_ICON = str(ASSETS / "iti-logo.png")                 # the ITI mark: browser tab, sidebar top, brand bar on every page

st.set_page_config(page_title=t("common.app.page_title"), page_icon=ITI_ICON,
                   layout="wide", initial_sidebar_state="auto")   # auto: open on desktop, closed on phones
st.logo(ITI_ICON, size="large")                          # top of the sidebar; st.logo is max 32 px high, so the mark only

local.ensure_warehouse()                                # first start: build the warehouse from the sample (a few seconds)
edition = prefs.edition()                               # 3-semantics/editions.yaml: ai_data (default) or ?edition=world

# The page list. Titles come from locales/<lang>/common.yaml (nav.*), so the menu follows the chosen language.
# url_path is fixed in English, so a link to a page works in every language.
NEWS = [("feed", ":material/feed:"), ("explore", ":material/explore:"), ("knowledge_graph", ":material/hub:"),
        ("world_map", ":material/public:"), ("trends", ":material/trending_up:"),
        ("outlook", ":material/insights:"), ("events_radar", ":material/radar:")]
AGENTS = [("ask_analyst", ":material/forum:"), ("daily_briefing", ":material/summarize:"),
          ("chaos_ops", ":material/science:")]
TRUST = [("data_trust", ":material/verified:"), ("lifecycle", ":material/autorenew:")]
ACADEMY = [("academy_start", ":material/flag:"), ("academy_roadmap", ":material/route:"),
           ("academy_demos", ":material/developer_board:"),
           ("academy_foundations", ":material/layers:"),
           ("academy_ontology", ":material/hub:"), ("academy_contracts", ":material/handshake:"),
           ("academy_agents", ":material/smart_toy:"), ("academy_harness", ":material/shield:"),
           ("academy_specs", ":material/checklist:"),
           ("learn", ":material/map:"), ("academy_quiz", ":material/quiz:")]


def _pages(items: list[tuple[str, str]]) -> list:
    """One st.Page per (file name, icon), without the pages the edition hides; Latest news is the default page."""
    return [st.Page(f"views/{key}.py", title=t(f"common.nav.{key}"), icon=icon, url_path=key, default=key == "feed")
            for key, icon in items if key not in edition.hide_pages]


pages = {
    t("common.nav.news"): _pages(NEWS),
    t("common.nav.agents"): _pages(AGENTS),
    t("common.nav.trust"): _pages(TRUST),
    t("common.nav.academy"): _pages(ACADEMY),   # self-study: how the demo was built, and the ideas behind it
}
page = st.navigation(pages, expanded=True)            # show every page: the Academy has nine

with st.sidebar:
    st.markdown(f"### {t('common.app.name')}")
    st.caption(f"**{t(edition.text_key('title'))}** · {t(edition.text_key('tagline'))}")
    st.session_state["_filters"] = filters.from_state()  # pages without the filter bar (agents) read filters.current()

    latest = queries.latest_time()
    st.caption(t("common.sidebar.newest", when=i18n.date(latest, "time")) if latest else t("common.sidebar.no_data"))
    if st.button(t("common.sidebar.refresh"), icon=":material/refresh:", width="stretch",
                 help=t("common.sidebar.refresh_help")):
        with st.spinner(t("common.sidebar.refreshing")):
            result = local.refresh_latest()
        if result["ok"]:
            st.toast(t("common.sidebar.loaded", n=len(result["files"])), icon=":material/check:")
            st.cache_data.clear()
        else:
            st.toast(result["reason"], icon=":material/info:")

    st.divider()
    st.subheader(t("common.sidebar.agent_mode"))
    if ui.PUBLIC_DEMO:                                   # shared link: never spend money on visitors' questions
        st.session_state["live"] = False
        st.caption(t("common.sidebar.offline") + " " + t("common.sidebar.public_note"))
    else:
        st.toggle(t("common.sidebar.live_toggle"), key="live", value=False, help=t("common.sidebar.live_help"))
        st.caption(t("common.sidebar.live") if st.session_state["live"] else t("common.sidebar.offline"))

# A slim bar above every page: ITI mark + session name on one side, language and theme on the other.
# Drawn here once, so no page has to repeat it (and the choices are always in the same place).
prefs.rtl_css()                                         # Arabic: right-to-left text, charts and code stay left-to-right
mark, title, choose = st.columns([1, 7, 5], vertical_alignment="center")
mark.image(ITI_ICON, width=64)
title.markdown(f"**{t('common.app.brand_title')}**  \n:gray[{t('common.app.brand_sub')} · {t(edition.text_key('title'))}]")
with choose:
    prefs.bar()
st.divider()

page.run()
