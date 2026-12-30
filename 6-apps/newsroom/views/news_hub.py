"""News Hub: the landing page. Everything the sidebar selects, at a glance, from gold.fct_articles."""
from __future__ import annotations

import math

import altair as alt
import pandas as pd
import pydeck as pdk
import streamlit as st

import filters
import queries
import ui
from queries import metric

f = filters.current()
names = filters.country_names()
epoch = st.session_state.get("_chart_epoch", 0)

st.title("News Hub")
ui.lesson("Data engineering", "Every chart below reads the same filtered gold table and uses the metric formulas from "
          "the ontology, so the numbers agree with each other and with the agents.")
ui.chips(f, names)

# ----------------------------------------------------------------------------- KPI row
kpi = queries.articles(f, f"""
    SELECT {metric('article_count')} AS articles, {metric('source_count')} AS sources, {metric('article_tone')} AS tone,
           (SELECT COUNT(DISTINCT country_fips) FROM gold.bridge_article_country
            WHERE article_id IN (SELECT article_id FROM fa)) AS countries
    FROM fa""")
if kpi.articles[0] == 0:
    ui.empty()
    st.stop()

# Delta = last day in the range vs the day before (the news-desk question "is it busier than yesterday?")
daily = queries.articles(f, f"""SELECT published_date AS day, {metric('article_count')} AS articles,
                                {metric('source_count')} AS sources, {metric('article_tone')} AS tone
                                FROM fa GROUP BY 1 ORDER BY 1""")
delta: dict[str, float | None] = {"articles": None, "sources": None, "tone": None}
if len(daily) >= 2:
    last, prev = daily.iloc[-1], daily.iloc[-2]
    delta = {k: float(last[k] - prev[k]) for k in delta}
    delta_note = f"Change on {pd.Timestamp(last.day):%d %b} vs the day before."
else:
    delta_note = "Pick at least two days to see day-on-day change."

c1, c2, c3, c4 = st.columns(4, border=True)
c1.metric("Articles", f"{int(kpi.articles[0]):,}", None if delta["articles"] is None else f"{delta['articles']:+,.0f}",
          help=queries.metric_help("article_count"))
c2.metric("Sources", f"{int(kpi.sources[0]):,}", None if delta["sources"] is None else f"{delta['sources']:+,.0f}",
          help=queries.metric_help("source_count"))
c3.metric("Countries mentioned", f"{int(kpi.countries[0]):,}", help="Distinct countries in gold.bridge_article_country.")
tone = kpi.tone[0]
c4.metric("Average tone", "n/a" if pd.isna(tone) else f"{tone:+.2f}",
          None if delta["tone"] is None else f"{delta['tone']:+.2f}", help=queries.metric_help("article_tone"))
st.caption(delta_note)

# ----------------------------------------------------------------------------- domain mix + trend
left, right = st.columns([2, 3])
with left:
    st.subheader("Domain mix")
    mix = queries.articles(f, f"""SELECT d.domain, {metric('article_count')} AS articles, {metric('article_tone')} AS tone
                                  FROM fa JOIN gold.bridge_article_domain d USING (article_id) GROUP BY 1 ORDER BY 2 DESC""")
    if mix.empty:
        st.caption("None of these articles matched a domain rule (they are Unclassified).")
    else:
        pick = alt.selection_point(name="pick", fields=["domain"])
        bar = (alt.Chart(mix).mark_bar(cornerRadiusEnd=4)
               .encode(x=alt.X("articles:Q", title="Articles"), y=alt.Y("domain:N", sort="-x", title=None),
                       color=ui.domain_color(legend=False),
                       opacity=alt.condition(pick, alt.value(1), alt.value(0.45)),
                       tooltip=["domain", alt.Tooltip("articles:Q", format=","), alt.Tooltip("tone:Q", format="+.2f")])
               .add_params(pick).properties(height=260))
        event = st.altair_chart(bar, on_select="rerun", key=f"mix-{epoch}")
        st.caption("Click a bar to filter every page to that domain. An article can count in several domains.")
        chosen = [p["domain"] for p in (event.selection.get("pick") or []) if "domain" in p] if event else []
        if chosen and tuple(chosen) != f.domains:
            filters.set_filter(domains=chosen)
with right:
    st.subheader("Articles per day by domain")
    trend = queries.articles(f, f"""SELECT published_date AS day, d.domain, {metric('article_count')} AS articles
                                    FROM fa JOIN gold.bridge_article_domain d USING (article_id) GROUP BY ALL ORDER BY 1""")
    if not trend.empty:
        area = (alt.Chart(trend).mark_area(opacity=0.85, stroke="white", strokeWidth=1)
                .encode(x=alt.X("day:T", title=None, axis=alt.Axis(format="%d %b")),
                        y=alt.Y("articles:Q", stack=True, title="Articles"),
                        color=ui.domain_color(), order=alt.Order("domain:N"),
                        tooltip=[alt.Tooltip("day:T", format="%d %b"), "domain", alt.Tooltip("articles:Q", format=",")])
                .properties(height=300))
        st.altair_chart(area)

# ----------------------------------------------------------------------------- world map
st.subheader("Where the news is")
geo_where, geo_params = queries.scope_country_clause(f)
geo = queries.articles(f, f"""
    SELECT c.country_fips, c.country_name, c.region, c.lat, c.lon, {metric('article_count')} AS articles,
           {metric('article_tone')} AS tone, MODE(fa.primary_domain) AS top_domain
    FROM fa JOIN gold.bridge_article_country b USING (article_id) JOIN gold.dim_country c USING (country_fips)
    WHERE c.lat IS NOT NULL AND {geo_where} GROUP BY ALL ORDER BY articles DESC""", extra=tuple(geo_params))
if geo.empty:
    st.caption("No country coordinates for these articles.")
else:
    biggest = geo.articles.max()
    geo["radius"] = [60000 + 600000 * math.sqrt(a / biggest) for a in geo.articles]   # area grows with count
    geo["color"] = [ui.domain_rgb(d) + [170] for d in geo.top_domain]
    geo["tone_txt"] = geo.tone.map(lambda t: "n/a" if pd.isna(t) else f"{t:+.2f}")
    layer = pdk.Layer("ScatterplotLayer", data=geo, id="countries", get_position=["lon", "lat"], get_radius="radius",
                      get_fill_color="color", get_line_color=[255, 255, 255], line_width_min_pixels=1, stroked=True,
                      pickable=True, auto_highlight=True)
    view = pdk.ViewState(latitude=float(geo.lat.head(15).mean()), longitude=float(geo.lon.head(15).mean()),
                         zoom=1.6 if not f.regions else 2.6)
    deck = pdk.Deck(layers=[layer], initial_view_state=view, map_provider="carto", map_style="light",
                    tooltip={"text": "{country_name}\n{articles} articles · tone {tone_txt}\nmost common domain: {top_domain}"})
    sel = st.pydeck_chart(deck, on_select="rerun", selection_mode="single-object", key=f"map-{epoch}", height=420)
    st.caption("Bubble size = articles mentioning the country; colour = its most common domain. Click a bubble to filter to it.")
    clicked = (sel.selection.get("objects", {}) or {}).get("countries", []) if sel else []
    if clicked and (clicked[0]["country_fips"],) != f.countries:
        filters.set_filter(countries=[clicked[0]["country_fips"]])

# ----------------------------------------------------------------------------- headlines
st.subheader("Latest headlines")
n = queries.articles(f, f"SELECT {metric('article_count')} AS n FROM fa").n[0]
a, b, c = st.columns([2, 1, 1])
layout = a.segmented_control("View", ["Cards", "Table"], default="Cards", key="hub_view")
page_size = 25 if layout != "Table" else 200
pages = max(1, math.ceil(n / page_size))
if st.session_state.get("hub_page", 1) > pages:           # fewer pages after a filter change: back to page 1
    st.session_state["hub_page"] = 1
page_no = b.number_input("Page", 1, pages, key="hub_page") if pages > 1 else 1
c.caption(f"{n:,} articles, newest first")
heads = queries.articles(f, """
    SELECT fa.published_at, fa.title, fa.url, fa.source_name, fa.primary_domain, fa.tone, c.country_name
    FROM fa LEFT JOIN gold.dim_country c ON c.country_fips = fa.primary_country_fips
    ORDER BY fa.published_at DESC, fa.article_id LIMIT ? OFFSET ?""", extra=(page_size, (int(page_no) - 1) * page_size))
if layout == "Table":
    ui.headline_table(heads)
else:
    with st.container(height=640):
        ui.headline_cards(heads)

# ----------------------------------------------------------------------------- who and where
st.subheader("Who is in the news")
s1, s2, s3 = st.columns(3)
with s1:
    st.caption("Top sources")
    top_sources = queries.articles(f, f"SELECT source_name AS source, {metric('article_count')} AS articles "
                                      "FROM fa GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT 15")
    bar_max = int(top_sources.articles.max()) if not top_sources.empty else 1
    st.dataframe(top_sources, hide_index=True, width="stretch",
                 column_config={"articles": st.column_config.ProgressColumn(format="%d", max_value=bar_max)})


def top_names(column: str) -> pd.DataFrame:
    """Split the ';'-separated GKG list column into one row per name, then count articles per name."""
    df = queries.articles(f, f"""SELECT trim(name) AS name, {metric('article_count')} AS articles
                                 FROM fa, unnest(string_split(fa.{column}, ';')) AS t(name)
                                 WHERE trim(name) <> '' GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT 15""")
    df["name"] = df["name"].str.title()
    return df


for col, column, label in [(s2, "persons", "Top people"), (s3, "organizations", "Top organisations")]:
    with col:
        st.caption(label + " · select a row to search for it")
        people = top_names(column)
        if people.empty:
            st.caption("none")
        else:
            picked = st.dataframe(people, hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row",
                                  key=f"{column}-{epoch}",
                                  column_config={"articles": st.column_config.ProgressColumn(format="%d",
                                                                                             max_value=int(people.articles.max()))})
            rows = picked.selection.rows if picked else []
            if rows:                                             # the keyword filter also matches persons/organizations
                filters.set_filter(keyword=people.name.iloc[rows[0]].lower())

st.subheader("Tone by domain")
if not mix.empty:
    tone_chart = (alt.Chart(mix).mark_bar(cornerRadiusEnd=4)
                  .encode(x=alt.X("tone:Q", title="Average tone (below 0 = negative)"), y=alt.Y("domain:N", sort="x", title=None),
                          color=ui.domain_color(legend=False),
                          tooltip=["domain", alt.Tooltip("tone:Q", format="+.2f"), alt.Tooltip("articles:Q", format=",")])
                  .properties(height=240))
    st.altair_chart(tone_chart + alt.Chart(pd.DataFrame({"x": [0]})).mark_rule(color="#c2c2c2").encode(x="x:Q"))
    st.caption(f"Formula: `{metric('article_tone')}` per domain. Conflict news is usually the most negative.")
