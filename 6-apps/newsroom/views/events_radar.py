"""Events radar: WHAT is happening between actors (GDELT Events feed, CAMEO codes), next to what the news talks about.

The lesson: the raw data says EventRootCode = 14; people say "protest". The ontology (3-semantics/ontology.yaml)
writes that meaning down once (CAMEO root codes, quad classes, metric formulas) and every chart here uses it.
Names shown to readers (event types, regions, countries) are translated with i18n.name(); the SQL keeps the codes.

A Sankey shows who does what to whom: actor 1 country -> event type -> actor 2 country. Hover a node or a flow for
its events, average Goldstein and tone; click it to drill through to the events and their source articles.
"""
from __future__ import annotations

import html

import altair as alt
import pandas as pd
import streamlit as st

import charts
import filters
import i18n
import queries
import ui
from i18n import t
from queries import metric

st.title(t("events_radar.title"))
ui.lesson(t("events_radar.lesson_concept"), t("events_radar.lesson"))
f = filters.bar(search=False, subtopics=False, categories=False)
st.caption(t("events_radar.scope_note"))

where, params = queries.events_where(f)
# USING (event_root_code, quad_class): both tables have quad_class, joining on both keeps the column unambiguous
FROM = ("FROM gold.fct_events_daily e JOIN gold.dim_country c USING (country_fips) "
        "LEFT JOIN gold.dim_cameo_root r USING (event_root_code, quad_class) WHERE " + where)

# The ontology table gives the English names: CAMEO root code -> event type, quad class 1..4 -> quad class name.
# Those English names are the keys of locales/<lang>/semantics.yaml (cameo: and quad:), so name() translates them.
_cameo = queries.run("SELECT event_root_code, event_root_name, quad_class, quad_class_name FROM gold.dim_cameo_root ORDER BY 1")
CAMEO_EN = dict(zip(_cameo.event_root_code, _cameo.event_root_name, strict=True))
QUAD_EN = dict(zip(_cameo.quad_class.astype(int), _cameo.quad_class_name, strict=False))   # 20 rows, 4 distinct pairs


def cameo_label(code: str) -> str:
    """'Protest' / 'احتجاج' / 'Protest' for CAMEO root code '14'."""
    return i18n.name("cameo", CAMEO_EN.get(code, code))


def quad_label(quad: object) -> str:
    """Quad class 1..4 (verbal / material, cooperation / conflict) in the reader's language."""
    if pd.isna(quad):
        return t("events_radar.unknown")
    return i18n.name("quad", QUAD_EN.get(int(quad), str(quad)))


def events(select: str, tail: str = "") -> pd.DataFrame:
    """Run a SELECT on the filtered events (the date and geography filters are already in FROM)."""
    return queries.run(f"SELECT {select} {FROM} {tail}", params)


# ----------------------------------------------------------------------------- who does what to whom (Sankey, drills)
SANKEY_TOP = 8          # actor countries per side and event types in the flow: more nodes would be unreadable
QUAD_HEX = {1: "#84b9f3", 2: "#257de0", 3: "#f18a59", 4: "#dc3c3d"}   # same colours as the bar chart below


def actor_flows() -> pd.DataFrame:
    """Events per (actor 1 country, CAMEO root, actor 2 country), with Goldstein and tone sums. Aggregated in SQL.

    The facts come from gold.fct_event_sources; only the two actor country codes (CAMEO, e.g. USA) are read from
    silver.events, because the gold tables keep the place of the event, not the nationality of the actors.
    """
    return queries.run(f"""
        WITH actors AS (SELECT DISTINCT global_event_id, actor1_country, actor2_country FROM silver.events
                        WHERE actor1_country IS NOT NULL AND actor2_country IS NOT NULL)
        SELECT a.actor1_country AS a1, e.event_root_code AS code, a.actor2_country AS a2, e.quad_class,
               COUNT(*) AS events, SUM(e.goldstein) AS gold_sum, SUM(e.avg_tone) AS tone_sum
        FROM gold.fct_event_sources e JOIN actors a USING (global_event_id) JOIN gold.dim_country c USING (country_fips)
        WHERE {where} GROUP BY ALL""", params)


def flow_tip(title: str, events: int, gold_sum: float, tone_sum: float, hint: str) -> str:
    """Hover card of a node or a flow: events, average Goldstein and average tone."""
    rows = [t("events_radar.flow.tip", n=f"{events:,}", g=f"{gold_sum / events:+.1f}", tone=f"{tone_sum / events:+.1f}")]
    return f"<b>{html.escape(title)}</b><br/>{html.escape(rows[0])}<br/><span style='opacity:.7'>{html.escape(hint)}</span>"


def sankey_options(flows: pd.DataFrame) -> dict:
    """ECharts Sankey: actor 1 country -> event type -> actor 2 country. Node names carry a side prefix
    ("a1:USA", "a2:USA") because a Sankey needs unique names; the label shows only the code."""
    hint = t("events_radar.flow.click")
    nodes, links = [], []
    sides = [("a1", t("events_radar.flow.actor1")), ("code", t("events_radar.types.type")), ("a2", t("events_radar.flow.actor2"))]
    for col, role in sides:
        sums = flows.groupby(col).agg(events=("events", "sum"), g=("gold_sum", "sum"), tone=("tone_sum", "sum"),
                                      quad=("quad_class", "first")).reset_index()
        for r in sums.itertuples():
            value = getattr(r, col)
            label = cameo_label(value) if col == "code" else value
            color = QUAD_HEX.get(int(r.quad), "#8A8F98") if col == "code" else "#6B7A8F"
            nodes.append({"name": f"{col}:{value}", "kind": col, "value_key": value, "label": {"formatter": label},
                          "itemStyle": {"color": color},
                          "tooltip": {"formatter": flow_tip(f"{role}: {label}", int(r.events), r.g, r.tone, hint)}})
    for left, right in (("a1", "code"), ("code", "a2")):
        pairs = flows.groupby([left, right]).agg(events=("events", "sum"), g=("gold_sum", "sum"),
                                                 tone=("tone_sum", "sum")).reset_index()
        for r in pairs.itertuples():
            a, b = getattr(r, left), getattr(r, right)
            title = f"{cameo_label(a) if left == 'code' else a} → {cameo_label(b) if right == 'code' else b}"
            links.append({"source": f"{left}:{a}", "target": f"{right}:{b}", "value": int(r.events),
                          left: a, right: b, "tooltip": {"formatter": flow_tip(title, int(r.events), r.g, r.tone, hint)}})
    return charts.base(series=[{
        "type": "sankey", "data": nodes, "links": links, "nodeAlign": "justify", "nodeGap": 10, "left": 10, "right": 90,
        "top": 10, "bottom": 10, "emphasis": {"focus": "adjacency"}, "draggable": False,
        "lineStyle": {"color": "gradient", "opacity": 0.35, "curveness": 0.5}, "label": {"fontSize": 11}}])


def flow_filter(item: dict) -> tuple[str, list]:
    """SQL condition (and parameters) for the clicked node or flow, so the evidence below shows exactly those events."""
    data = item.get("data") or {}
    keys = {k: data[k] for k in ("a1", "code", "a2") if k in data}     # a flow carries its two ends
    if not keys and data.get("kind") in ("a1", "code", "a2"):          # a node carries its kind and value
        keys = {data["kind"]: data["value_key"]}
    column = {"a1": "a.actor1_country", "code": "e.event_root_code", "a2": "a.actor2_country"}
    return " AND ".join(f"{column[k]} = ?" for k in keys) or "TRUE", list(keys.values())


def actor(code: object, actor_name: object) -> str:
    """'USA · PRESIDENT': the actor's country code, then its name when GDELT has one."""
    return f"{code} · {actor_name}" if isinstance(actor_name, str) else str(code)


def flow_evidence(item: dict) -> None:
    """Drill-through from the Sankey: the events behind the clicked node or flow, each with its source article."""
    cond, extra = flow_filter(item)
    rows = queries.run(f"""
        WITH actors AS (SELECT DISTINCT global_event_id, actor1_country, actor2_country FROM silver.events)
        SELECT e.event_date AS date, a.actor1_country AS a1, e.actor1_name, e.event_root_code, a.actor2_country AS a2,
               e.actor2_name, e.action_geo_name AS place, e.num_articles AS mentions, e.goldstein, e.avg_tone,
               e.source_url
        FROM gold.fct_event_sources e JOIN actors a USING (global_event_id) JOIN gold.dim_country c USING (country_fips)
        WHERE {where} AND {cond} ORDER BY e.num_articles DESC, e.event_date DESC LIMIT 20""", [*params, *extra])
    with st.container(border=True):
        st.markdown(f"**{t('events_radar.flow.evidence', n=len(rows))}**")
        if rows.empty:
            st.caption(t("events_radar.protest.none"))
            return
        col = st.column_config
        st.dataframe(pd.DataFrame({
            "date": rows.date, "actor_1": [actor(c, n) for c, n in zip(rows.a1, rows.actor1_name, strict=True)],
            "event_type": [cameo_label(c) for c in rows.event_root_code],
            "actor_2": [actor(c, n) for c, n in zip(rows.a2, rows.actor2_name, strict=True)],
            "place": rows.place, "mentions": rows.mentions, "goldstein": rows.goldstein, "tone": rows.avg_tone,
            "source_url": rows.source_url}), hide_index=True, width="stretch", height=300, column_config={
            "date": col.DateColumn(t("events_radar.evidence.date"), format="YYYY-MM-DD"),
            "actor_1": col.TextColumn(t("events_radar.evidence.actor_1")),
            "event_type": col.TextColumn(t("events_radar.types.type")),
            "actor_2": col.TextColumn(t("events_radar.evidence.actor_2")),
            "place": col.TextColumn(t("events_radar.evidence.place")),
            "mentions": col.NumberColumn(t("events_radar.evidence.mentions"), format="%d"),
            "goldstein": col.NumberColumn("Goldstein", format="%+.1f", help=t("events_radar.evidence.goldstein_help")),
            "tone": col.NumberColumn(t("events_radar.flow.tone"), format="%+.1f"),
            "source_url": col.LinkColumn(t("events_radar.evidence.source"), display_text=r"https?://(?:www\.)?([^/]+)")})


# ----------------------------------------------------------------------------- headline numbers (metrics from the ontology)
kpi = events(f"{metric('event_count')} AS events, {metric('conflict_share')} AS conflict, "
             f"{metric('avg_goldstein')} AS goldstein, {metric('event_coverage')} AS coverage")
if not kpi.events[0]:
    ui.empty("events")
    st.stop()
k1, k2, k3, k4 = st.columns(4, border=True)
k1.metric(t("events_radar.kpi.events"), f"{int(kpi.events[0]):,}", help=queries.metric_help("event_count"))
k2.metric(t("events_radar.kpi.conflict"), f"{kpi.conflict[0]:.0%}", help=queries.metric_help("conflict_share"))
k3.metric(t("events_radar.kpi.goldstein"), f"{kpi.goldstein[0]:+.2f}", help=queries.metric_help("avg_goldstein"))
k4.metric(t("events_radar.kpi.mentions"), f"{int(kpi.coverage[0]):,}", help=queries.metric_help("event_coverage"))

# Blues = cooperation, warm colours = conflict. The scale is keyed by the translated names, in a fixed order.
QUADS = [quad_label(q) for q in (1, 2, 3, 4)]
QUAD_COLORS = alt.Scale(domain=QUADS, range=["#84b9f3", "#257de0", "#f18a59", "#dc3c3d"])

left, right = st.columns(2)
with left:
    st.subheader(t("events_radar.types.title"))
    types = events(f"e.event_root_code AS code, e.quad_class AS quad_class, {metric('event_count')} AS events",
                   "GROUP BY ALL ORDER BY events DESC")
    types["event_type"] = [cameo_label(c) for c in types.code]
    types["quad"] = [quad_label(q) for q in types.quad_class]
    chart = (alt.Chart(types).mark_bar(cornerRadiusEnd=4)
             .encode(x=alt.X("events:Q", title=t("events_radar.kpi.events")), y=alt.Y("event_type:N", sort="-x", title=None),
                     color=alt.Color("quad:N", scale=QUAD_COLORS, title=t("events_radar.types.quad"),
                                     legend=alt.Legend(orient="bottom", columns=2)),
                     tooltip=[alt.Tooltip("event_type:N", title=t("events_radar.types.type")),
                              alt.Tooltip("quad:N", title=t("events_radar.types.quad")),
                              alt.Tooltip("events:Q", title=t("events_radar.kpi.events"), format=",")])
             .properties(height=420))
    st.altair_chart(chart)
with right:
    st.subheader(t("events_radar.conflict.title"))
    min_events = st.slider(t("events_radar.conflict.min"), 5, 200, 20, key="er_min")
    share = queries.run(f"SELECT c.country_fips, c.country_name, {metric('event_count')} AS events, "
                        f"{metric('conflict_share')} AS conflict_share {FROM} GROUP BY 1, 2 HAVING SUM(events) >= ? "
                        "ORDER BY conflict_share DESC LIMIT 15", [*params, min_events])
    if share.empty:
        st.caption(t("events_radar.conflict.none"))
    else:
        share["country"] = [ui.country_label(c, n) for c, n in zip(share.country_fips, share.country_name, strict=True)]
        bars = (alt.Chart(share).mark_bar(cornerRadiusEnd=4, color="#dc3c3d")
                .encode(x=alt.X("conflict_share:Q", title=t("events_radar.kpi.conflict"), axis=alt.Axis(format="%"),
                                scale=alt.Scale(domain=[0, 1])),
                        y=alt.Y("country:N", sort="-x", title=None),
                        tooltip=[alt.Tooltip("country:N", title=t("events_radar.country")),
                                 alt.Tooltip("events:Q", title=t("events_radar.kpi.events"), format=","),
                                 alt.Tooltip("conflict_share:Q", title=t("events_radar.kpi.conflict"), format=".0%")])
                .properties(height=360))
        st.altair_chart(bars)
    st.caption(t("events_radar.conflict.caption", formula=metric("conflict_share")))

# ----------------------------------------------------------------------------- who does what to whom
st.subheader(t("events_radar.flow.title"))
flows = actor_flows()
if flows.empty:
    st.caption(t("events_radar.flow.none"))
else:
    total = int(flows.events.sum())
    # Keep the biggest actors and event types only (aggregated already; this just trims the long tail).
    keep = {c: flows.groupby(c).events.sum().nlargest(SANKEY_TOP).index for c in ("a1", "code", "a2")}
    flows = flows[flows.a1.isin(keep["a1"]) & flows.code.isin(keep["code"]) & flows.a2.isin(keep["a2"])]
    st.caption(t("events_radar.flow.how", shown=f"{int(flows.events.sum()):,}", total=f"{total:,}", k=SANKEY_TOP))
    picked = charts.show(sankey_options(flows), key="er-sankey", height=520)
    if picked and isinstance(picked.get("data"), dict):
        flow_evidence(picked)
    else:
        st.caption(t("events_radar.flow.hint"))

# ----------------------------------------------------------------------------- over time
st.subheader(t("events_radar.by_region.title"))
by_region = events(f"e.event_date AS day, c.region, {metric('event_count')} AS events", "GROUP BY ALL ORDER BY 1")
by_region["region_label"] = [i18n.name("region", r) for r in by_region.region]
by_region["when"] = [i18n.date(d, "day") for d in by_region.day]                 # tooltip date in the reader's language
st.altair_chart(alt.Chart(by_region).mark_line(point=True, strokeWidth=2)
                .encode(x=alt.X("day:T", title=None, axis=ui.time_axis("day")),
                        y=alt.Y("events:Q", title=t("events_radar.kpi.events")),
                        color=alt.Color("region_label:N", title=t("events_radar.region"), legend=alt.Legend(orient="bottom")),
                        tooltip=[alt.Tooltip("when:N", title=t("events_radar.day")),
                                 alt.Tooltip("region_label:N", title=t("events_radar.region")),
                                 alt.Tooltip("events:Q", title=t("events_radar.kpi.events"), format=",")])
                .properties(height=300))

st.subheader(t("events_radar.protest.title"))
protests = queries.run(f"SELECT e.event_date AS day, c.country_fips, c.country_name, {metric('event_count')} AS events "
                       f"{FROM} AND e.event_root_code = '14' GROUP BY ALL ORDER BY 1", params)
if protests.empty:
    st.caption(t("events_radar.protest.none"))
else:
    protests["country"] = [ui.country_label(c, n) for c, n in zip(protests.country_fips, protests.country_name, strict=True)]
    protests["when"] = [i18n.date(d, "day") for d in protests.day]
    top5 = protests.groupby("country").events.sum().nlargest(5).index.tolist()   # 5 lines stay readable
    protests = protests[protests.country.isin(top5)]
    st.altair_chart(alt.Chart(protests).mark_line(point=True, strokeWidth=2)
                    .encode(x=alt.X("day:T", title=None, axis=ui.time_axis("day")),
                            y=alt.Y("events:Q", title=t("events_radar.protest.axis")),
                            color=alt.Color("country:N", title=t("events_radar.country"), sort=top5,
                                            legend=alt.Legend(orient="bottom")),
                            tooltip=[alt.Tooltip("when:N", title=t("events_radar.day")),
                                     alt.Tooltip("country:N", title=t("events_radar.country")),
                                     alt.Tooltip("events:Q", title=t("events_radar.protest.axis"), format=",")])
                    .properties(height=280))
    st.caption(t("events_radar.protest.caption"))

# ----------------------------------------------------------------------------- evidence: every event links to its article
st.subheader(t("events_radar.evidence.title"))
type_labels = {c: i18n.bidi(f"{c} {cameo_label(c)}") for c in CAMEO_EN}     # built during the run (see filters.bar)
pick = st.multiselect(t("events_radar.evidence.types"), list(CAMEO_EN), format_func=type_labels.get,
                      key="er_types", placeholder=t("events_radar.evidence.all_types"))
type_clause = f"AND e.event_root_code IN ({queries.marks(pick)})" if pick else ""
src = queries.run(f"""SELECT e.event_date AS date, e.country_fips, c.country_name, e.event_root_code,
                             e.actor1_name AS actor_1, e.actor2_name AS actor_2, e.action_geo_name AS place,
                             e.num_articles AS mentions, e.goldstein, e.source_url
                      FROM gold.fct_event_sources e JOIN gold.dim_country c USING (country_fips)
                      WHERE {where} {type_clause}
                      ORDER BY e.num_articles DESC, e.event_date DESC LIMIT 300""", [*params, *pick])
# Translate the names for display; actors, places and links are data and stay as GDELT wrote them.
table = pd.DataFrame({
    "date": src.date,
    "country": [ui.country_label(c, n) for c, n in zip(src.country_fips, src.country_name, strict=True)],
    "event_type": [cameo_label(c) for c in src.event_root_code],
    "actor_1": src.actor_1, "actor_2": src.actor_2, "place": src.place,
    "mentions": src.mentions, "goldstein": src.goldstein, "source_url": src.source_url,
})
col = st.column_config
st.dataframe(table, hide_index=True, width="stretch", height=380, column_config={
    "date": col.DateColumn(t("events_radar.evidence.date"), format="YYYY-MM-DD"),
    "country": col.TextColumn(t("events_radar.country")),
    "event_type": col.TextColumn(t("events_radar.types.type")),
    "actor_1": col.TextColumn(t("events_radar.evidence.actor_1")),
    "actor_2": col.TextColumn(t("events_radar.evidence.actor_2")),
    "place": col.TextColumn(t("events_radar.evidence.place")),
    "mentions": col.NumberColumn(t("events_radar.evidence.mentions"), format="%d"),
    "goldstein": col.NumberColumn("Goldstein", format="%+.1f", help=t("events_radar.evidence.goldstein_help")),
    "source_url": col.LinkColumn(t("events_radar.evidence.source"), display_text=r"https?://(?:www\.)?([^/]+)"),
})
st.caption(t("events_radar.evidence.caption"))
