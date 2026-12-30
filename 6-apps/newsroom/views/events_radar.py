"""Events radar: WHAT is happening between actors (GDELT Events feed, CAMEO codes), next to what the news talks about."""
from __future__ import annotations

import altair as alt
import pandas as pd
import streamlit as st

import filters
import queries
import ui
from queries import metric

f = filters.current()
names = filters.country_names()

st.title("Events radar")
ui.lesson("Ontology", "The raw data says EventRootCode = 14; people say protest. The ontology writes that meaning down "
          "once (CAMEO root codes and quad classes), and every chart here uses its formulas.")
ui.chips(f, names)
st.caption("Events have no domain, headline, source or tone filter, so only Scope, Countries and Dates apply on this page.")

where, params = queries.events_where(f)
# USING (event_root_code, quad_class): both tables have quad_class, joining on both keeps the column unambiguous
FROM = ("FROM gold.fct_events_daily e JOIN gold.dim_country c USING (country_fips) "
        "LEFT JOIN gold.dim_cameo_root r USING (event_root_code, quad_class) WHERE " + where)


def events(select: str, tail: str = "") -> pd.DataFrame:
    """Run a SELECT on the filtered events (the date and geography filters are already in FROM)."""
    return queries.run(f"SELECT {select} {FROM} {tail}", params)


kpi = events(f"{metric('event_count')} AS events, {metric('conflict_share')} AS conflict, "
             f"{metric('avg_goldstein')} AS goldstein, {metric('event_coverage')} AS coverage")
if not kpi.events[0]:
    ui.empty("events")
    st.stop()
k1, k2, k3, k4 = st.columns(4, border=True)
k1.metric("Events", f"{int(kpi.events[0]):,}", help=queries.metric_help("event_count"))
k2.metric("Conflict share", f"{kpi.conflict[0]:.0%}", help=queries.metric_help("conflict_share"))
k3.metric("Average Goldstein", f"{kpi.goldstein[0]:+.2f}", help=queries.metric_help("avg_goldstein"))
k4.metric("Article mentions", f"{int(kpi.coverage[0]):,}", help=queries.metric_help("event_coverage"))

QUAD_COLORS = alt.Scale(domain=["Verbal Cooperation", "Material Cooperation", "Verbal Conflict", "Material Conflict"],
                        range=["#84b9f3", "#257de0", "#f18a59", "#dc3c3d"])   # blues = cooperation, warm = conflict

left, right = st.columns(2)
with left:
    st.subheader("Event types")
    types = events(f"r.event_root_name AS event_type, r.quad_class_name AS quad, {metric('event_count')} AS events",
                   "GROUP BY ALL ORDER BY events DESC")
    chart = (alt.Chart(types).mark_bar(cornerRadiusEnd=4)
             .encode(x=alt.X("events:Q", title="Events"), y=alt.Y("event_type:N", sort="-x", title=None),
                     color=alt.Color("quad:N", scale=QUAD_COLORS, title="Quad class", legend=alt.Legend(orient="bottom")),
                     tooltip=["event_type", "quad", alt.Tooltip("events:Q", format=",")])
             .properties(height=420))
    st.altair_chart(chart)
with right:
    st.subheader("Conflict share by country")
    min_events = st.slider("Only countries with at least N events", 5, 200, 20, key="er_min")
    share = queries.run(f"SELECT c.country_name AS country, {metric('event_count')} AS events, "
                        f"{metric('conflict_share')} AS conflict_share {FROM} GROUP BY 1 HAVING SUM(events) >= ? "
                        "ORDER BY conflict_share DESC LIMIT 15", [*params, min_events])
    if share.empty:
        st.caption("No country has that many events in the current scope.")
    else:
        bars = (alt.Chart(share).mark_bar(cornerRadiusEnd=4, color="#dc3c3d")
                .encode(x=alt.X("conflict_share:Q", title="Conflict share", axis=alt.Axis(format="%"),
                                scale=alt.Scale(domain=[0, 1])),
                        y=alt.Y("country:N", sort="-x", title=None),
                        tooltip=["country", alt.Tooltip("events:Q", format=","), alt.Tooltip("conflict_share:Q", format=".0%")])
                .properties(height=360))
        st.altair_chart(bars)
    st.caption(f"Formula: `{metric('conflict_share')}`. The minimum hides countries where 2 of 3 events is not a trend.")

st.subheader("Events per day by region")
by_region = events(f"e.event_date AS day, c.region, {metric('event_count')} AS events", "GROUP BY ALL ORDER BY 1")
st.altair_chart(alt.Chart(by_region).mark_line(point=True, strokeWidth=2)
                .encode(x=alt.X("day:T", title=None, axis=alt.Axis(format="%d %b")), y=alt.Y("events:Q", title="Events"),
                        color=alt.Color("region:N", title="Region", legend=alt.Legend(orient="bottom")),
                        tooltip=[alt.Tooltip("day:T", format="%d %b"), "region", "events"])
                .properties(height=300))

st.subheader("Protest radar")
protests = queries.run(f"SELECT e.event_date AS day, c.country_name AS country, {metric('event_count')} AS events {FROM} "
                       "AND e.event_root_code = '14' GROUP BY ALL ORDER BY 1", params)
if protests.empty:
    st.caption("No protests (CAMEO root 14) in the current scope and dates.")
else:
    top5 = protests.groupby("country").events.sum().nlargest(5).index.tolist()   # 5 lines stay readable
    protests = protests[protests.country.isin(top5)]
    st.altair_chart(alt.Chart(protests).mark_line(point=True, strokeWidth=2)
                    .encode(x=alt.X("day:T", title=None, axis=alt.Axis(format="%d %b")),
                            y=alt.Y("events:Q", title="Protest events"),
                            color=alt.Color("country:N", title="Country", sort=top5, legend=alt.Legend(orient="bottom")),
                            tooltip=[alt.Tooltip("day:T", format="%d %b"), "country", "events"])
                    .properties(height=280))
    st.caption("Top 5 countries by protest events. Protest = CAMEO root code 14, defined in 3-semantics/ontology.yaml.")

st.subheader("Evidence: the articles behind the events")
type_names = queries.run("SELECT event_root_code, event_root_name FROM gold.dim_cameo_root ORDER BY 1")
labels = dict(zip(type_names.event_root_code, type_names.event_root_name, strict=True))
pick = st.multiselect("Event types", list(labels), format_func=lambda c: f"{c} {labels[c]}", key="er_types",
                      placeholder="All event types")
type_clause = f"AND e.event_root_code IN ({queries.marks(pick)})" if pick else ""
src = queries.run(f"""SELECT e.event_date AS date, c.country_name AS country, r.event_root_name AS event_type,
                             e.actor1_name AS actor_1, e.actor2_name AS actor_2, e.action_geo_name AS place,
                             e.num_articles AS mentions, e.goldstein, e.source_url
                      FROM gold.fct_event_sources e JOIN gold.dim_country c USING (country_fips)
                      LEFT JOIN gold.dim_cameo_root r USING (event_root_code, quad_class)
                      WHERE {where} {type_clause}
                      ORDER BY e.num_articles DESC, e.event_date DESC LIMIT 300""", [*params, *pick])
st.dataframe(src, hide_index=True, width="stretch", height=380, column_config={
    "source_url": st.column_config.LinkColumn("source", display_text=r"https?://(?:www\.)?([^/]+)"),
    "goldstein": st.column_config.NumberColumn(format="%+.1f", help="-10 destabilising ... +10 stabilising"),
})
st.caption("Every event row links to the news article GDELT coded it from: the citation an agent should give too.")
