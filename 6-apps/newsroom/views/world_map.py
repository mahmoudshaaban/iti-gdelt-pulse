"""World map: where the news is, and where it is growing. Click a bubble (or pick a country) to open its panel.

Bubbles read gold.fct_country_daily (an article counts for every country it mentions), so the map can look back
six months. Size = the country's share of all news in the period; colour = its change against the period before
(red = more attention, blue = less, grey = about the same). The category tabs above filter the map.

The country panel answers three questions in order: how big is it (share, change, articles), what is it in the news
for (categories), and what are the latest stories (cards that open the original articles).
"""
from __future__ import annotations

import datetime as dt
import math

import altair as alt
import pandas as pd
import pydeck as pdk
import streamlit as st

import filters
import i18n
import prefs
import queries
import ui
from i18n import t

PERIODS = {"7d": 7, "30d": 30, "6m": 182}                   # period -> days; labels in world_map.periods.<key>

st.title(t("world_map.title"))
ui.lesson(t("world_map.lesson_concept"), t("world_map.lesson"))
f = filters.bar(window=False, search=False, subtopics=False)
period_labels = {p: t(f"world_map.periods.{p}") for p in PERIODS}   # built during the run (see filters.bar)
period = st.segmented_control(t("world_map.period"), list(PERIODS), default="7d", key="map_period",
                              format_func=period_labels.get, label_visibility="collapsed") or "7d"
days = PERIODS[period]
lo, hi = queries.trend_bounds()
start = max(hi - dt.timedelta(days=days - 1), lo)
prev_start = start - dt.timedelta(days=days)
domain = f.domains[0] if f.domains else "All"
geo_where, geo_params = queries.scope_country_clause(queries.Filters(regions=f.regions))   # all countries stay on the map
epoch = st.session_state.get("_chart_epoch", 0)

geo = queries.run(f"""
    WITH d AS (SELECT * FROM gold.fct_country_daily WHERE domain = ?),
         totals AS (SELECT day, MAX(day_articles) AS day_articles FROM gold.fct_country_daily GROUP BY day),
         now_tot AS (SELECT SUM(day_articles) AS t FROM totals WHERE day BETWEEN ? AND ?),
         prev_tot AS (SELECT SUM(day_articles) AS t FROM totals WHERE day BETWEEN ? AND ?)
    SELECT c.country_fips, c.country_name, c.region, c.lat, c.lon,
           SUM(d.articles) FILTER (WHERE d.day >= ?) AS articles,
           SUM(d.articles) FILTER (WHERE d.day >= ?) * 1.0 / (SELECT t FROM now_tot) AS share,
           SUM(d.articles) FILTER (WHERE d.day < ?) * 1.0 / NULLIF((SELECT t FROM prev_tot), 0) AS prev_share
    FROM d JOIN gold.dim_country c USING (country_fips)
    WHERE d.day BETWEEN ? AND ? AND c.lat IS NOT NULL AND {geo_where}
    GROUP BY ALL HAVING articles > 0 ORDER BY articles DESC""",
    [domain, start, hi, prev_start, start - dt.timedelta(days=1), start, start, start, prev_start, hi, *geo_params])
if geo.empty:
    ui.empty("countries")
    st.stop()

geo["change"] = (geo.share / geo.prev_share - 1) * 100
biggest = geo.share.max()
geo["radius"] = [70000 + 900000 * math.sqrt(s / biggest) for s in geo.share]   # area, not radius, grows with the share
geo["label"] = [ui.country_label(c, n) for c, n in zip(geo.country_fips, geo.country_name, strict=True)]


def change_rgb(change: float) -> list[int]:
    """Red = growing attention, blue = shrinking, grey = about the same or unknown. Stronger change = less transparent."""
    if pd.isna(change) or abs(change) < 10:
        return [158, 158, 158, 170]
    strength = min(abs(change), 100) / 100
    return ([220, 60, 61] if change > 0 else [37, 125, 224]) + [int(110 + 120 * strength)]


def change_text(change: float) -> str:
    """'+35%' or 'new' (no coverage in the period before, so there is nothing to compare with)."""
    return t("world_map.new") if pd.isna(change) else i18n.bidi(f"{change:+.0f}%")


geo["color"] = [change_rgb(c) for c in geo.change]
geo["share_txt"] = geo.share.map(lambda s: f"{s:.1%}")
geo["change_txt"] = geo.change.map(change_text)
layer = pdk.Layer("ScatterplotLayer", data=geo, id="countries", get_position=["lon", "lat"], get_radius="radius",
                  get_fill_color="color", get_line_color=[255, 255, 255], line_width_min_pixels=1, stroked=True,
                  pickable=True, auto_highlight=True)
view = pdk.ViewState(latitude=22, longitude=12, zoom=1.2)
if f.regions:                                               # zoom into the chosen region
    view = pdk.ViewState(latitude=float(geo.lat.head(10).mean()), longitude=float(geo.lon.head(10).mean()), zoom=2.4)
# pydeck fills {label}, {share_txt} ... per bubble; t() only translates the words around those column names.
tooltip = {"text": t("world_map.tooltip", country="{label}", share="{share_txt}", change="{change_txt}", n="{articles}")}
deck = pdk.Deck(layers=[layer], initial_view_state=view, map_provider="carto", map_style=prefs.map_style(), tooltip=tooltip)
sel = st.pydeck_chart(deck, on_select="rerun", selection_mode="single-object", key=f"world-{epoch}", height=480)
st.caption(t("world_map.caption", start=i18n.date(start, "full"), end=i18n.date(hi, "full")))

clicked = (sel.selection.get("objects", {}) or {}).get("countries", []) if sel else []
if clicked and clicked[0]["country_fips"] != (f.countries[0] if f.countries else ""):
    filters.set_filter(country=clicked[0]["country_fips"])

# A picker next to the map: not everyone can (or wants to) hit a small bubble, for example on a phone.
labels = dict(zip(geo.country_fips, geo.label, strict=True))
pick = st.selectbox(t("world_map.pick"), list(labels), index=None, format_func=labels.get, key=f"map-pick-{epoch}",
                    placeholder=t("world_map.pick_placeholder"))
if pick and pick != (f.countries[0] if f.countries else ""):
    filters.set_filter(country=pick)

# ----------------------------------------------------------------------------- the chosen country (or the top ones)
if f.countries:
    fips = f.countries[0]
    name = filters.country_names().get(fips, fips)
    st.subheader(name)
    row = geo[geo.country_fips == fips]                     # the country's numbers from the map query (may be empty)
    if not row.empty:
        r = row.iloc[0]
        k1, k2, k3 = st.columns(3, border=True)
        k1.metric(t("world_map.kpi.share"), f"{r.share:.1%}", help=t("world_map.kpi.share_help"))
        k2.metric(t("world_map.kpi.change"), change_text(r.change), help=t("world_map.kpi.change_help"))
        k3.metric(t("world_map.kpi.articles"), f"{int(r.articles):,}")
    left, right = st.columns([3, 2], gap="large")
    with left:
        st.markdown(f"**{t('world_map.latest')}**")
        recent = queries.Filters(countries=(fips,), domains=f.domains, since=filters.from_state().since)
        stories = queries.feed(recent, 12)
        if stories.empty:
            st.caption(t("world_map.no_stories"))
        ui.feed_cards(stories)
        if st.button(t("world_map.open_feed", name=name), icon=":material/feed:"):
            filters.set_filter(page="views/feed.py", country=fips)
    with right:
        mix = queries.run("SELECT domain, SUM(articles) AS articles FROM gold.fct_country_daily "
                          "WHERE country_fips = ? AND domain <> 'All' AND day BETWEEN ? AND ? GROUP BY 1 ORDER BY 2 DESC",
                          [fips, start, hi])
        if not mix.empty:
            st.markdown(f"**{t('world_map.mix')}**")
            mix["label"] = [ui.domain_label(d) for d in mix.domain]          # translated bar labels; colour by the English key
            st.altair_chart(alt.Chart(mix).mark_bar(cornerRadiusEnd=4)
                            .encode(x=alt.X("articles:Q", title=None), y=alt.Y("label:N", sort="-x", title=None),
                                    color=ui.domain_color(legend=False),
                                    tooltip=[alt.Tooltip("label:N", title=t("ui.domain")),
                                             alt.Tooltip("articles:Q", title=t("world_map.kpi.articles"), format=",")])
                            .properties(height=200), width="stretch")
        st.markdown(f"**{t('world_map.share_line', name=name)}**")
        line = queries.run("SELECT day, share FROM gold.fct_country_daily WHERE country_fips = ? AND domain = ? "
                           "AND day >= ? ORDER BY day", [fips, domain, hi - dt.timedelta(days=181)])
        if not line.empty:
            line["week"] = pd.to_datetime(line.day).dt.to_period("W-SUN").dt.start_time   # weekly average: calmer line
            weekly = line.groupby("week").share.mean().reset_index()
            weekly["when"] = [i18n.date(w, "day") for w in weekly.week]                   # tooltip date in the reader's language
            st.altair_chart(alt.Chart(weekly).mark_area(line=True, opacity=0.25, color=ui.ITI_RED)
                            .encode(x=alt.X("week:T", title=None, axis=ui.time_axis("month")),
                                    y=alt.Y("share:Q", title=None, axis=alt.Axis(format="%")),
                                    tooltip=[alt.Tooltip("when:N", title=t("world_map.week")),
                                             alt.Tooltip("share:Q", title=t("world_map.kpi.share"), format=".2%")])
                            .properties(height=200), width="stretch")
else:
    st.subheader(t("world_map.top_title"))
    top = geo.head(15)
    st.dataframe(pd.DataFrame({"country": top.label, "region": [i18n.name("region", r) for r in top.region],
                               "share": top.share, "change": top.change}), hide_index=True, width="stretch",
                 column_config={"country": st.column_config.TextColumn(t("world_map.col.country")),
                                "region": st.column_config.TextColumn(t("world_map.col.region")),
                                "share": st.column_config.ProgressColumn(t("world_map.col.share"), format="percent",
                                                                         max_value=float(biggest)),
                                "change": st.column_config.NumberColumn(t("world_map.col.change"), format="%+.0f")})
    st.caption(t("world_map.top_caption"))
