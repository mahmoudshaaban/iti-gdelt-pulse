"""Levelled lessons for the Academy: every concept explained three times, Beginner -> Intermediate -> Advanced.

One Academy section = one concept (for example "medallion architecture"). It is drawn by `concept()` as:

    ## Medallion architecture            [Beginner · Intermediate · Advanced]  <- level flags: which levels exist
    one-line summary
    ┌ Beginner ┬ Intermediate ┬ Advanced ┐  <- three tabs; the reader's chosen level is open first
    │ explanation (markdown)              │
    │ Learn more: curated links           │  <- docs, videos, courses, papers, each with its level
    │ [Go deeper: Intermediate ->]        │  <- a button that opens the next tab
    └─────────────────────────────────────┘
    Related: Ontology › Semantic layer · Data contracts › Checks      <- cross-references to other sections

The text lives in the page's locale file, never in Python, so it is translated like everything else:

    # locales/en/academy_foundations.yaml
    sections:
      medallion:                         # section id: also the anchor (#medallion) and the cross-reference target
        title: Medallion architecture
        summary: Raw, clean and business-ready data in three layers.
        beginner:
          body: |                        # markdown
            Think of a kitchen: ...
          links:                         # optional; real, well-known pages only
            - {title: "Databricks: What is a medallion architecture?", url: "https://...", kind: docs}
        intermediate: {body: ..., links: [...]}
        advanced: {body: ..., links: [...]}
        see_also:                        # optional cross-references: page = views/<page>.py, section = its section id
          - {page: academy_contracts, section: checks}

Two more building blocks, also read from the locale file:

    diagrams:                            # learning.diagram(page, "pipeline"): a Mermaid diagram + links per block
      pipeline:
        title: From GDELT to the app
        code: |                          # Mermaid: flowchart, block-beta, sequenceDiagram, erDiagram, mindmap ...
          flowchart LR
            A[GDELT files] --> B[Bronze] --> C[Silver] --> D[Gold]
        caption: Each arrow is one SQL step.
        links:                           # "explore each block": a button per block, to the section that explains it
          - {label: Bronze, page: academy_foundations, section: medallion}
    tables:                              # learning.table(page, "layers"): an illustrative comparison table
      layers:
        title: The three layers at a glance
        columns: [Layer, Holds, Example table]
        rows:
          - [Bronze, raw copy, bronze.events]

Link kinds: docs, article, video, course, book, paper, repo, tool (each gets an icon).

Why three tabs and not three pages? A reader stays on one idea and climbs as far as they want; the same idea at
three depths shows how the simple picture and the technical detail connect.
"""
from __future__ import annotations

import sys
from typing import Any

import pandas as pd
import streamlit as st
from streamlit.errors import StreamlitPageNotFoundError

import i18n
import progress
from i18n import t

LEVELS = ("beginner", "intermediate", "advanced")
LEVEL_COLORS = {"beginner": "green", "intermediate": "orange", "advanced": "red"}   # Streamlit badge colours
LEVEL_ICONS = {"beginner": "🌱", "intermediate": "🌿", "advanced": "🌳"}            # seedling -> plant -> tree
KIND_ICONS = {"docs": "📘", "article": "📰", "video": "🎬", "course": "🎓", "book": "📚", "paper": "📄",
              "repo": "💻", "tool": "🛠️"}


# ----------------------------------------------------------------------------- level flags
def level_label(level: str) -> str:
    """'🌱 Beginner' in the reader's language."""
    return f"{LEVEL_ICONS[level]} {t(f'learning.levels.{level}')}"


def level_badge(level: str) -> str:
    """A coloured markdown badge for a level, e.g. :green-badge[🌱 Beginner]. Use inside st.markdown."""
    return f":{LEVEL_COLORS[level]}-badge[{level_label(level)}]"


# ----------------------------------------------------------------------------- the reader's level
# The level lives under a plain session key, not under a widget key: Streamlit forgets a widget's value on pages
# where the widget is not drawn, and the level must survive a visit to the News pages. It is also kept in the URL.
LEVEL_KEY = "level"
PICKERS = ("_level_top", "_level_side")              # the same choice, shown at the top of the page and in the sidebar


def chosen_level() -> str:
    """The level the reader picked (opens first in every section). Beginner until they choose."""
    level = st.session_state.get(LEVEL_KEY) or st.query_params.get("level", "beginner")
    return level if level in LEVELS else "beginner"


def _on_level_change(widget_key: str) -> None:
    level = st.session_state.get(widget_key) or chosen_level()   # a segmented control can be clicked off: keep it
    st.session_state[LEVEL_KEY] = level
    st.query_params["level"] = level


def level_picker() -> None:
    """'My level: Beginner | Intermediate | Advanced', at the top of an Academy page and in its sidebar.

    Every section then opens at that level (its tab is marked ✓), and the Academy links carry it to the next page.
    """
    level = chosen_level()
    st.session_state[LEVEL_KEY] = level
    for key in PICKERS:                              # both pickers show the current choice on every run
        st.session_state[key] = level
    with st.container(border=True):
        st.segmented_control(t("learning.my_level"), list(LEVELS), key=PICKERS[0], format_func=level_label,
                             on_change=_on_level_change, args=(PICKERS[0],), help=t("learning.my_level_help"))
        st.caption(t("learning.now_reading", level=level_label(level)))
    with st.sidebar:                                 # stays in view while the reader scrolls a long lesson
        st.segmented_control(t("learning.my_level"), list(LEVELS), key=PICKERS[1], format_func=level_label,
                             on_change=_on_level_change, args=(PICKERS[1],))

    # Learning progress (progress.py): every Academy page calls this picker, so it is the one place that draws the
    # page's own progress bar, the overall gauge in the sidebar, and writes the ticks back into the URL (?p=).
    progress.sync_url()
    progress.page_bar(_calling_page())
    progress.sidebar()


def _calling_page() -> str:
    """The page that called level_picker(), e.g. 'academy_ontology'.

    Streamlit runs each page file with its own __file__, so the caller's frame tells us which page this is,
    without changing every page to pass its name.
    """
    caller = sys._getframe(2).f_globals.get("__file__", "")   # 0 = here, 1 = level_picker, 2 = the page
    return str(caller).replace("\\", "/").rsplit("/", 1)[-1].removesuffix(".py")


# ----------------------------------------------------------------------------- links between pages
def page_link(page: str, label: str, section: str | None = None, icon: str | None = None) -> None:
    """A link to another app page that keeps language, theme and level, and can jump to one of its sections."""
    params = {k: st.query_params[k] for k in ("lang", "theme", "level", "edition") if k in st.query_params}
    params.update(progress.url_param())              # the reader's ticks travel too (?p=, see progress.py)
    if section:
        params["section"] = section                  # the target page scrolls to this section (see concept())
    try:
        st.page_link(f"views/{page}.py", label=label, icon=icon, query_params=params)
    except StreamlitPageNotFoundError:               # page not in the menu (or a test that runs one page alone)
        st.markdown(f"🔗 {label}")


def section_title(page: str, section: str) -> str:
    """The translated title of a section on any Academy page (used for cross-references)."""
    return t(f"{page}.sections.{section}.title")


# ----------------------------------------------------------------------------- one concept, three levels
def _links(links: list[dict[str, Any]], where: tuple[str, str, str] | None = None) -> None:
    """'Learn more' list: icon for the kind of resource, title as a link (opens a new tab).

    With `where` = (page, section, level), each link gets a small "done" checkbox beside it (progress.py); the
    link itself stays clickable, because the box and the link sit in two columns.
    """
    safe = [(n, item) for n, item in enumerate(links) if str(item.get("url", "")).startswith("https://")]   # https only
    if not safe:
        return
    st.markdown(f"**{t('learning.learn_more')}**")
    if where is None:
        st.markdown("\n".join(f"- {KIND_ICONS.get(item.get('kind', ''), '🔗')} "
                              f"[{i18n.whole(item.get('title', item['url']))}]({item['url']})" for _, item in safe))
        return
    page, section, level = where
    for n, item in safe:                             # n = position in the YAML list: part of the item id
        box, text = st.columns([1, 22], gap="small", vertical_alignment="center")
        with box:
            progress.checkbox(progress.link_id(page, section, level, n), t("learning.progress.link_box"),
                              label_visibility="collapsed", help=t("learning.progress.link_box"))
        text.markdown(f"{KIND_ICONS.get(item.get('kind', ''), '🔗')} "
                      f"[{i18n.whole(item.get('title', item['url']))}]({item['url']})")


def _tab_label(level: str) -> str:
    """The tab title: the reader's own level is marked with ✓."""
    return level_label(level) + (" ✓" if level == chosen_level() else "")


def _go_deeper(tab_key: str, level: str) -> None:
    """Button callback: open the next level's tab."""
    st.session_state[tab_key] = _tab_label(level)    # a keyed st.tabs holds the label of the open tab


def _progress_badge(page: str, section: str) -> str:
    """' ✓ Studied' when the section and all its links are ticked, ' 2 / 7' when some are, '' when none."""
    ticked, total = progress.counts(progress.section_items(page, section))
    if not total or not ticked:
        return ""
    if ticked == total:
        return f" :green-badge[✓ {t('learning.progress.complete')}]"
    return f" :gray-badge[{ticked} / {total}]"


def concept(page: str, section: str) -> None:
    """Draw one section (title, level flags, three tabs, links, cross-references) from locales/<lang>/<page>.yaml."""
    data = i18n.tl_dict(f"{page}.sections.{section}")
    if not data:                                     # not written yet: show nothing rather than a broken box
        return
    levels = [lv for lv in LEVELS if isinstance(data.get(lv), dict)]
    st.header(data.get("title", section), anchor=section, divider="red")
    st.markdown(" ".join(level_badge(lv) for lv in levels) + _progress_badge(page, section)
                + (f"  \n{data['summary']}" if data.get("summary") else ""))

    if st.query_params.get("section") == section:    # the reader followed a cross-reference to this section
        st.html(f"<script>document.getElementById({section!r})?.scrollIntoView({{behavior: 'smooth'}});</script>",
                unsafe_allow_javascript=True)

    # The key changes with the language and the reader's level, so a new choice reopens every section at that level.
    tab_key = f"_lvl_tab_{i18n.lang()}_{chosen_level()}_{page}_{section}"
    start = chosen_level() if chosen_level() in levels else levels[0]
    tabs = st.tabs([_tab_label(lv) for lv in levels], key=tab_key, default=_tab_label(start), on_change="rerun")
    for i, (tab, level) in enumerate(zip(tabs, levels, strict=True)):
        with tab:
            part = data[level]
            st.markdown(part.get("body", ""))
            _links(part.get("links") or [], where=(page, section, level))
            if i + 1 < len(levels):                  # not the last level yet: offer the next one
                nxt = levels[i + 1]
                st.button(t("learning.go_deeper", level=level_label(nxt)), key=f"{tab_key}_next_{level}",
                          on_click=_go_deeper, args=(tab_key, nxt), icon=":material/arrow_downward:")

    progress.checkbox(f"s:{page}.{section}", t("learning.progress.studied"), where="sec_",
                      help=t("learning.progress.studied_help"))

    related = data.get("see_also") or []
    if related:
        st.caption(t("learning.related"))
        cols = st.columns(min(len(related), 3))
        for col, ref in zip(cols * (len(related) // len(cols) + 1), related, strict=False):
            with col:
                target = str(ref.get("page", page))
                label = f"{t(f'common.nav.{target}')} › {section_title(target, str(ref.get('section', '')))}"
                page_link(target, label, section=ref.get("section"), icon=":material/link:")


# ----------------------------------------------------------------------------- diagrams and tables
def diagram(page: str, diagram_id: str, height: int = 380) -> None:
    """A Mermaid diagram from locales/<lang>/<page>.yaml (diagrams.<id>), with a link button for each block.

    Mermaid's own click links are switched off for safety (securityLevel strict), so the links to the details of
    each block are drawn as buttons under the diagram: a visual map whose parts all lead somewhere.
    """
    import ui  # imported here: ui imports queries (the database) on load

    data = i18n.tl_dict(f"{page}.diagrams.{diagram_id}")
    if not data.get("code"):
        return
    if data.get("title"):
        st.markdown(f"**{data['title']}**")
    ui.mermaid(str(data["code"]), height=int(data.get("height", height)))
    if data.get("caption"):
        st.caption(str(data["caption"]))
    links = data.get("links") or []
    if links:
        st.caption(t("learning.explore_blocks"))
        cols = st.columns(min(len(links), 4))
        for i, ref in enumerate(links):
            with cols[i % len(cols)]:
                target = str(ref.get("page", page))
                label = str(ref.get("label") or section_title(target, str(ref.get("section", ""))))
                page_link(target, label, section=ref.get("section"), icon=":material/arrow_outward:")


def table(page: str, table_id: str) -> None:
    """An illustrative table from locales/<lang>/<page>.yaml (tables.<id>: title, columns, rows, caption)."""
    data = i18n.tl_dict(f"{page}.tables.{table_id}")
    columns, rows = data.get("columns") or [], data.get("rows") or []
    if not columns or not rows:
        return
    if data.get("title"):
        st.markdown(f"**{data['title']}**")
    frame = pd.DataFrame([list(map(str, row)) + [""] * (len(columns) - len(row)) for row in rows], columns=columns)
    st.dataframe(frame, hide_index=True, width="stretch")
    if data.get("caption"):
        st.caption(str(data["caption"]))
