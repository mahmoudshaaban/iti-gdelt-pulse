"""Knowledge graph: the news as a network of topics, places, people, organisations and outlets.

How it is built (graph.py does the SQL):
  ontology classes  -> node kinds   Domain, Subtopic, Country, Person, Organisation, Source (outlet)
  relationships     -> edges        two nodes are linked when the same articles mention both; weight = shared articles
Node size = articles, colour = node kind (click a kind in the legend to hide or show it), edge width = shared articles.

What the reader can do:
  hover   a node or an edge for a quick summary (kind, articles, tone, latest headline)
  click   a node (or an edge) to drill through: its stories, its trend and its strongest neighbours open below
  focus   on a node: the graph is redrawn around it (1 or 2 hops); "Show the whole graph" goes back
  search  for a node by name; the category, region, search and time filters above apply to everything
"""
from __future__ import annotations

import json
import math

import pandas as pd
import streamlit as st

import charts
import filters
import graph
import i18n
import learning
import ui
from i18n import t

NS = "knowledge_graph"
STATE = {"kg_focus": None, "kg_sel": [], "kg_epoch": 0, "kg_last_click": None}   # the page's own session state


def tk(key: str, **values: object) -> str:
    """Shortcut: tk("details.stories") reads knowledge_graph.details.stories in the chosen language."""
    return t(f"{NS}.{key}", **values)


# ----------------------------------------------------------------------------- names shown to readers
def label(nid: str, countries: dict[str, str]) -> str:
    """The text of a node in the reader's language. Names of people, organisations and outlets are data: kept as they are
    (only capitalised, because GDELT stores them in lower case)."""
    kind, key = graph.split_id(nid)
    if kind == "domain":
        return i18n.name("domain", key)
    if kind == "subtopic":
        return i18n.name("subtopic", key.split(" / ", 1)[-1])
    if kind == "country":
        return countries.get(key, key)
    if kind in ("person", "organization"):
        return key.title()
    return key


def kind_word(kind: str) -> str:
    return tk(f"kinds.{kind}")


# ----------------------------------------------------------------------------- state changes (button callbacks)
def select(*ids: str) -> None:
    """Open the details panel of one node (or of an edge: its two ends)."""
    st.session_state.kg_sel = list(ids)


def focus(nid: str, hops: int) -> None:
    """Redraw the graph around one node. A new chart key also clears the chart's last click."""
    st.session_state.update(kg_focus=nid, kg_hops=hops, kg_sel=[nid], kg_find=None, kg_epoch=st.session_state.kg_epoch + 1)


def reset() -> None:
    """Back to the whole graph, nothing selected."""
    st.session_state.update(kg_focus=None, kg_sel=[], kg_find=None, kg_epoch=st.session_state.kg_epoch + 1)


def on_find() -> None:
    if st.session_state.get("kg_find"):
        select(st.session_state.kg_find)


# ----------------------------------------------------------------------------- the chart
def chart_option(nodes: pd.DataFrame, edges: pd.DataFrame, countries: dict[str, str]) -> dict:
    """ECharts option: one category per node kind (legend toggles it), item tooltips with the quick summary."""
    categories = [{"name": kind_word(k), "itemStyle": {"color": graph.KIND_COLORS[k]}} for k in graph.KINDS]
    biggest = float(nodes.articles.max())
    data = []
    for row in nodes.itertuples():
        nid = graph.node_id(row.kind, row.key)
        name = label(nid, countries)
        data.append({
            "id": nid, "name": name, "value": int(row.articles), "category": graph.KINDS.index(row.kind),
            "symbolSize": round(graph.size(row.articles, biggest), 1),
            "label": {"show": bool(row.articles >= biggest * 0.04 or row.kind == "domain")},   # small nodes: label on hover
            "tooltip": graph.tip(name, [kind_word(row.kind), tk("tip.articles", n=f"{int(row.articles):,}"),
                                        ui.tone_word(row.tone),
                                        tk("tip.latest", title=ui.clean_title(row.headline, row.url))]),
        })
    heaviest = float(edges.weight.max()) if not edges.empty else 1.0
    links = []
    for e in edges.itertuples():
        a, b = graph.node_id(e.kind_a, e.key_a), graph.node_id(e.kind_b, e.key_b)
        links.append({"source": a, "target": b, "value": int(e.weight),
                      "lineStyle": {"width": round(0.4 + 5 * math.log1p(e.weight) / math.log1p(heaviest), 2)},
                      "tooltip": graph.tip(f"{label(a, countries)} ↔ {label(b, countries)}",
                                           [tk("tip.shared", n=f"{int(e.weight):,}")])})
    return graph.option(data, links, categories, repulsion=160, gravity=0.3)   # ~100 nodes stay inside the frame


def clicked_ids(event: dict | None) -> list[str] | None:
    """The node ids behind a NEW click (a node -> [id], an edge -> [source, target]); None when nothing new happened.

    The chart keeps returning its last click on every rerun, so we compare with the click we already handled.
    """
    if not event:
        return None
    stamp = json.dumps(event, sort_keys=True, default=str)
    if stamp == st.session_state.kg_last_click:
        return None
    st.session_state.kg_last_click = stamp
    data = event.get("data") or {}
    if event.get("dataType") == "edge" and data.get("source"):
        return [data["source"], data["target"]]
    return [data["id"]] if data.get("id") else None


# ----------------------------------------------------------------------------- the details panel (drill-through)
def feed_button(nid: str, name: str) -> None:
    """'Read all these stories in the Feed': domain, subtopic and country become filters, a person or an
    organisation becomes the search text. Outlets have no filter in the Feed, so they get no button."""
    kind, key = graph.split_id(nid)
    values = {"domain": {"domain": key, "sub": filters.ALL}, "country": {"country": key},
              "person": {"query": key}, "organization": {"query": key}}.get(kind)
    if kind == "subtopic":
        domain, sub = key.split(" / ", 1)
        values = {"domain": domain, "sub": sub}
    if values and st.button(tk("details.open_feed", name=name), icon=":material/feed:", key=f"kg_feed_{nid}"):
        filters.set_filter(page="views/feed.py", **values)


def trend(f: filters.Filters, nid: str) -> None:
    """A small line: articles per day for the node, in the current filters."""
    df = graph.daily(f, nid)
    if df.empty:
        return
    days = [i18n.date(d, "day") for d in df.day]
    charts.show(charts.base(
        grid={"left": 8, "right": 8, "top": 24, "bottom": 4, "containLabel": True},
        title={"text": tk("details.trend"), "textStyle": {"fontSize": 12, "fontWeight": "normal"}},
        tooltip={"trigger": "axis"}, xAxis={"type": "category", "data": days}, yAxis={"type": "value", "minInterval": 1},
        series=[{"type": "line", "data": df.n.astype(int).tolist(), "smooth": True, "areaStyle": {"opacity": 0.15},
                 "name": tk("details.articles"), "color": charts.ITI_RED}]),
        key=f"kg_trend_{nid}", height=160, clickable=False)


def details(f: filters.Filters, sel: list[str], nodes: pd.DataFrame, countries: dict[str, str]) -> None:
    """Drill-through for the selected node (or edge): numbers, trend, latest stories, strongest neighbours, actions."""
    names = [label(nid, countries) for nid in sel]
    st.subheader(" ↔ ".join(names) if len(sel) > 1 else names[0], divider="red", anchor=False)
    left, right = st.columns([2, 3], gap="large")
    with left:
        if len(sel) == 1:
            nid = sel[0]
            kind, key = graph.split_id(nid)
            row = nodes[(nodes.kind == kind) & (nodes.key == key)]
            st.markdown(f":gray-badge[{kind_word(kind)}]")
            if not row.empty:
                c1, c2 = st.columns(2)
                c1.metric(tk("details.articles"), f"{int(row.articles.iloc[0]):,}")
                tone = row.tone.iloc[0]
                c2.metric(tk("details.tone"), "–" if pd.isna(tone) else f"{tone:+.1f}", help=tk("details.tone_help"))
            trend(f, nid)
            b1, b2 = st.columns(2)
            b1.button(tk("details.focus1"), icon=":material/center_focus_strong:", on_click=focus, args=(nid, 1),
                      key=f"kg_f1_{nid}", width="stretch", help=tk("details.focus_help"))
            b2.button(tk("details.focus2"), icon=":material/hub:", on_click=focus, args=(nid, 2), key=f"kg_f2_{nid}",
                      width="stretch", help=tk("details.focus_help"))
            feed_button(nid, names[0])
            st.markdown(f"**{tk('details.neighbours')}**")
            near = graph.neighbours(f, nid)
            for n in near.itertuples():
                other = graph.node_id(n.kind, n.key)
                st.button(i18n.bidi(f"{label(other, countries)} · {kind_word(n.kind)} · {int(n.shared):,}"),
                          on_click=select, args=(other,), key=f"kg_nb_{nid}_{other}", type="tertiary",
                          help=tk("details.neighbour_help"))
        else:
            st.caption(tk("details.edge_help"))
            for nid, name in zip(sel, names, strict=True):
                st.button(tk("details.open_node", name=name), on_click=select, args=(nid,), key=f"kg_end_{nid}",
                          icon=":material/arrow_outward:")
    with right:
        st.markdown(f"**{tk('details.stories')}**")
        df = graph.stories(f, sel)
        if df.empty:
            st.caption(tk("details.no_stories"))
        else:
            ui.headline_cards(df)


# ============================================================================= the page
for k, v in STATE.items():
    st.session_state.setdefault(k, v)
st.session_state.setdefault("kg_hops", 1)

st.title(tk("title"))
ui.lesson(tk("lesson_concept"), tk("lesson"))
f = filters.bar()
with st.expander(tk("what_title"), icon=":material/school:"):
    st.markdown(tk("what_body"))
    learning.page_link("academy_ontology", tk("academy_link"), section="knowledge_graph", icon=":material/school:")

countries = filters.country_names()
focus_id = st.session_state.kg_focus
nodes, edges = graph.build(f, focus_id, int(st.session_state.kg_hops or 1))
if nodes.empty:
    ui.empty()
    if focus_id:
        st.button(tk("reset"), on_click=reset, icon=":material/zoom_out_map:")
    st.stop()

# Toolbar: find a node, and (when focused) the number of hops and the way back to the whole graph.
ids = [graph.node_id(k, v) for k, v in zip(nodes.kind, nodes.key, strict=True)]
find_labels = {nid: i18n.bidi(f"{label(nid, countries)} · {kind_word(graph.split_id(nid)[0])}") for nid in ids}
c1, c2, c3 = st.columns([3, 2, 2], vertical_alignment="bottom")
c1.selectbox(tk("search"), sorted(ids, key=lambda x: find_labels[x].lower()), index=None, key="kg_find",
             placeholder=tk("search_placeholder"), format_func=lambda x: find_labels.get(x, x), on_change=on_find,
             label_visibility="collapsed")
if focus_id:
    hop_labels = {1: tk("hops_1"), 2: tk("hops_2")}
    c2.segmented_control(tk("hops_label"), [1, 2], key="kg_hops", format_func=hop_labels.get, label_visibility="collapsed")
    c3.button(tk("reset"), on_click=reset, icon=":material/zoom_out_map:", width="stretch", help=tk("reset_help"))
    st.info(tk("focus_on", name=label(focus_id, countries), hops=hop_labels.get(st.session_state.kg_hops or 1)),
            icon=":material/center_focus_strong:")

st.caption(tk("stats", nodes=len(nodes), edges=len(edges)))
key = f"kg_{st.session_state.get('_chart_epoch', 0)}_{st.session_state.kg_epoch}_{st.session_state.kg_hops or 1}"
picked = clicked_ids(charts.show(chart_option(nodes, edges, countries), key=key, height=620))
if picked:
    select(*picked)

sel = [nid for nid in st.session_state.kg_sel if nid]
if sel:
    details(f, sel, nodes, countries)
else:
    st.caption(tk("hint"))
