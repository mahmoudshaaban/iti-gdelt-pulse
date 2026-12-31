"""World map: where the news is, and where it is growing. Click a bubble (or pick a country) to open its panel.

Bubbles read gold.fct_country_daily (an article counts for every country it mentions), so the map can look back
six months. Size = the country's share of all news in the period; colour = its change against the period before
(red = more attention, blue = less, grey = about the same). The category tabs above filter the map.

Hover a bubble for a quick card: articles, share and change, tone, top category and the top headline. Under the map,
a treemap of regions and their countries drills down on click (and back up with its breadcrumb); a country box opens
the country panel, like a bubble does.

The country panel answers three questions in order: how big is it (share, change, articles), what is it in the news
for (a sunburst: categories inside, subcategories outside; a slice drills through to the feed), and what are the
latest stories (cards that open the original articles).
"""
from __future__ import annotations

import datetime as dt
import html
import math

import altair as alt
import pandas as pd
import pydeck as pdk
import streamlit as st

import charts
import filters
import i18n
import prefs
import queries
import ui
from i18n import t

PERIODS = {"7d": 7, "30d": 30, "6m": 182}                   # period -> days; labels in world_map.periods.<key>
TREEMAP_COUNTRIES = 12                                      # countries per region in the treemap (the busiest)

st.title(t("world_map.title"))
ui.lesson(t("world_map.lesson_concept"), t("world_map.lesson"))
f = filters.daily_bar(window=False, search=False, subtopics=False)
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


def country_details(domain: str, first: dt.date, last: dt.date) -> pd.DataFrame:
    """Per country: average tone, top category and the top headline (the title most outlets ran). One SQL query.

    Tone and headline come from the stored articles (an article counts for every country it mentions); the top
    category comes from the daily counts, so it is there for the whole period.
    """
    return queries.run("""
        WITH a AS (
            SELECT b.country_fips, f.title, f.tone, f.source_name
            FROM gold.bridge_article_country b JOIN gold.fct_articles f USING (article_id)
            WHERE f.published_date BETWEEN ? AND ? AND {edition}
              AND (? = 'All' OR f.article_id IN (SELECT article_id FROM gold.bridge_article_domain WHERE domain = ?))),
        heads AS (SELECT country_fips, any_value(title) AS title, COUNT(DISTINCT source_name) AS outlets
                  FROM a WHERE title IS NOT NULL GROUP BY country_fips, lower(trim(title))),
        cats AS (SELECT country_fips, domain, SUM(articles) AS n FROM gold.fct_country_daily
                 WHERE domain <> 'All' AND day BETWEEN ? AND ? GROUP BY ALL)
        SELECT c.country_fips,
               (SELECT AVG(tone) FROM a WHERE a.country_fips = c.country_fips) AS tone,
               (SELECT arg_max(title, outlets) FROM heads h WHERE h.country_fips = c.country_fips) AS headline,
               (SELECT arg_max(domain, n) FROM cats k WHERE k.country_fips = c.country_fips) AS top_domain
        FROM gold.dim_country c""".format(edition=queries.edition_where("f")), [first, last, domain, domain, first, last])


geo = geo.merge(country_details(domain, start, hi), on="country_fips", how="left")


def change_rgb(change: float) -> list[int]:
    """Red = growing attention, blue = shrinking, grey = about the same or unknown. Stronger change = less transparent."""
    if pd.isna(change) or abs(change) < 10:
        return [158, 158, 158, 170]
    strength = min(abs(change), 100) / 100
    return ([220, 60, 61] if change > 0 else [37, 125, 224]) + [int(110 + 120 * strength)]


def map_tip(r: object) -> str:
    """The hover card of one bubble: country, articles, share and change, tone, top category, top headline."""
    rows = [t("world_map.tip.numbers", n=f"{int(r.articles):,}", share=f"{r.share:.1%}", change=change_text(r.change)),
            t("world_map.tip.tone", tone=ui.tone_word(r.tone))]
    if isinstance(r.top_domain, str):
        rows.append(t("world_map.tip.top_category", category=ui.domain_label(r.top_domain)))
    lines = [f"<b>{html.escape(r.label)}</b>"] + [html.escape(x) for x in rows]
    if isinstance(r.headline, str):
        lines.append(f"<i>{html.escape(ui.clean_title(r.headline))}</i>")
    lines.append(f"<span style='opacity:.7'>{html.escape(t('world_map.tip.click'))}</span>")
    return "<br/>".join(lines)


def change_text(change: float) -> str:
    """'+35%' or 'new' (no coverage in the period before, so there is nothing to compare with)."""
    return t("world_map.new") if pd.isna(change) else i18n.bidi(f"{change:+.0f}%")


def treemap_options(geo: pd.DataFrame) -> dict:
    """ECharts treemap: regions, then their countries (box size = articles, colour = tone). Click a region to drill
    down (the breadcrumb under the chart drills back up); click a country to open its panel."""
    regions = []
    for region, rows in geo.groupby("region", sort=False):
        children = [{"name": r.label, "value": int(r.articles), "fips": r.country_fips,
                     "itemStyle": {"color": charts.tone_color(None if pd.isna(r.tone) else r.tone)},
                     "tooltip": {"formatter": map_tip(r)}}
                    for r in rows.head(TREEMAP_COUNTRIES).itertuples()]
        total = int(rows.articles.sum())
        regions.append({"name": i18n.name("region", region), "value": total, "children": children,
                        "tooltip": {"formatter": f"<b>{html.escape(i18n.name('region', region))}</b><br/>"
                                    + html.escape(t("world_map.treemap.region_tip", n=f"{total:,}", k=len(rows)))}})
    return charts.base(series=[{
        "type": "treemap", "data": regions, "leafDepth": 1, "roam": False, "left": 0, "right": 0, "top": 6, "bottom": 34,
        "breadcrumb": {"show": True, "bottom": 4},
        "label": {"show": True, "formatter": "{b}", "overflow": "truncate"},
        "upperLabel": {"show": True, "height": 22},
        "levels": [{"itemStyle": {"borderColor": "rgba(128,128,128,.5)", "borderWidth": 2, "gapWidth": 2},
                    "upperLabel": {"show": False}},                    # no empty grey band for the root
                   {"itemStyle": {"borderColor": "rgba(255,255,255,.6)", "borderWidth": 1, "gapWidth": 1}}],
    }])


def sunburst_options(fips: str, first: dt.date, last: dt.date) -> dict | None:
    """ECharts sunburst of one country's coverage: categories inside, their subcategories outside. Click to zoom in."""
    mix = queries.run("""
        SELECT s.domain, s.subtopic, COUNT(DISTINCT s.article_id) AS articles
        FROM gold.bridge_article_country b
        JOIN gold.fct_articles f USING (article_id)
        JOIN gold.bridge_article_subtopic s USING (article_id)
        WHERE b.country_fips = ? AND f.published_date BETWEEN ? AND ? AND s.domain = f.primary_domain AND {edition}
        GROUP BY ALL ORDER BY articles DESC""".format(edition=queries.edition_where("f")), [fips, first, last])
    if mix.empty:
        return None
    data = []
    for domain, rows in mix.groupby("domain", sort=False):
        color = ui.DOMAIN_COLORS.get(domain, ui.NEUTRAL)
        data.append({"name": ui.domain_label(domain), "itemStyle": {"color": color}, "domain": domain,
                     "children": [{"name": i18n.name("subtopic", r.subtopic), "value": int(r.articles), "domain": domain,
                                   "subtopic": r.subtopic, "itemStyle": {"color": color, "opacity": 0.7}}
                                  for r in rows.head(6).itertuples()]})
    return charts.base(
        tooltip={**charts.base()["tooltip"], "formatter": "{b}: {c}"},
        series=[{"type": "sunburst", "data": data, "radius": [20, "95%"], "sort": None,
                 "label": {"rotate": "radial", "fontSize": 10, "minAngle": 12},
                 "levels": [{}, {"r0": 20, "r": "55%", "label": {"rotate": "tangential"}}, {"r0": "55%", "r": "95%"}]}])


geo["color"] = [change_rgb(c) for c in geo.change]
geo["share_txt"] = geo.share.map(lambda s: f"{s:.1%}")
geo["change_txt"] = geo.change.map(change_text)
geo["tip"] = [map_tip(r) for r in geo.itertuples()]
layer = pdk.Layer("ScatterplotLayer", data=geo, id="countries", get_position=["lon", "lat"], get_radius="radius",
                  get_fill_color="color", get_line_color=[255, 255, 255], line_width_min_pixels=1, stroked=True,
                  pickable=True, auto_highlight=True)
view = pdk.ViewState(latitude=22, longitude=12, zoom=1.2)
if f.regions:                                               # zoom into the chosen region
    view = pdk.ViewState(latitude=float(geo.lat.head(10).mean()), longitude=float(geo.lon.head(10).mean()), zoom=2.4)
# The tooltip is one HTML column built here per country (escaped), so pydeck only has to fill {tip}.
tooltip = {"html": "{tip}", "style": {"maxWidth": "340px", "whiteSpace": "normal", "fontSize": "12px",
                                      **({"direction": "rtl", "textAlign": "right"} if i18n.is_rtl() else {})}}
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

# ----------------------------------------------------------------------------- regions -> countries treemap (drills)
st.subheader(t("world_map.treemap.title"))
st.caption(t("world_map.treemap.how"))
box = charts.show(treemap_options(geo), key=f"world-treemap-{epoch}", height=380)
box_data = box.get("data") if box else None
if isinstance(box_data, dict) and box_data.get("fips") and box_data["fips"] != (f.countries[0] if f.countries else ""):
    filters.set_filter(country=box_data["fips"])               # a country box opens its panel below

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
        st.markdown(f"**{t('world_map.mix')}**")
        options = sunburst_options(fips, start, hi)
        if options is None:
            st.caption(t("world_map.no_stories"))
        else:
            st.caption(t("world_map.mix_how"))
            part = charts.show(options, key=f"world-sun-{fips}-{epoch}", height=300)
            leaf = part.get("data") if part else None
            if isinstance(leaf, dict) and leaf.get("subtopic"):       # drill through: that subcategory's news here
                label = t("world_map.open_sub", sub=i18n.name("subtopic", leaf["subtopic"]), name=name)
                if st.button(label, icon=":material/feed:", key="world-sun-feed"):
                    filters.set_filter(page="views/feed.py", country=fips, domain=leaf["domain"], sub=leaf["subtopic"])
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
