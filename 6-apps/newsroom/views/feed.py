"""Feed: the latest world news, browsed like a news reader (RSS-style). The landing page.

The browsing flow a first-time visitor should see without help:
  1. pick a category tab (Politics, Economy ...)       2. narrow it with a subcategory chip
  3. scan the cards (headline, source, time, topic)    4. click a headline: the original article opens in a new tab

Reading-list best practices used here:
  newest first, grouped by day          one story once (same headline from 5 outlets = 1 card, "+4 outlets")
  the headline is the link              source, time ago, country and topic on one quiet line under it
  a "top story" above the list          the headline most outlets are running: importance you can explain (a count)
  "Load more" instead of page numbers   a side bar with the category pulse, trending topics and a small map

Tags: each card has chips for its first person, organisation and main GKG theme. A click filters this feed and the
Explore page by that tag (filters.py keeps it in session_state and in the URL); the chip above the list removes it.

Data: every card reads gold.fct_articles; the topic chips come from gold.bridge_article_subtopic
(3-semantics/domains.yaml); the pulse and trending panels read the small daily table gold.fct_topic_daily.
"""
from __future__ import annotations

import html
import math

import pandas as pd
import pydeck as pdk
import streamlit as st

import filters
import i18n
import prefs
import queries
import ui
from i18n import t

PAGE = 30                                                   # cards per "Load more"

st.title(t(queries.edition().text_key("feed_title")))   # "Latest AI & data news" or "Latest world news"
ui.lesson(t("feed.lesson_concept"), t("feed.lesson"))
st.caption(t("feed.how_to"))                                # the 4-step browsing flow, in one short line
latest = queries.latest_time()
f = filters.bar()
epoch = st.session_state.get("_chart_epoch", 0)             # changes after a click, so charts forget old selections

total = filters.story_count(f)                              # the tag filter (a clicked chip) applies too
if total == 0:
    ui.empty("articles")
    st.stop()

key = (f, filters.tag(), "feed")                                           # a new filter choice starts again at the first page
if st.session_state.get("feed_key") != key:
    st.session_state.update(feed_key=key, feed_shown=PAGE)
shown = st.session_state["feed_shown"]

left, right = st.columns([5, 2], gap="large")

# ============================================================================ left: the reading list
with left:
    if latest:
        st.caption(t("feed.count", n=f"{total:,}", when=i18n.date(latest, "time")))
    # The top story: the headline most outlets carry in the current selection. Only worth showing when it is
    # really shared (3+ outlets); otherwise every story is "top" and the box would just repeat the first card.
    top = filters.feed(f, 1, order="outlets")
    if not top.empty and int(top.outlets[0]) >= 3:
        ui.hero_card(next(top.itertuples()))
    # Each card gets small chips (person, organisation, theme): a click filters the feed (and Explore) by that tag.
    page = filters.feed(f, shown)
    ui.feed_cards(page, latest, tags=filters.story_tags(tuple(page.article_id)), on_tag=filters.set_tag, key="feed")
    left_over = total - shown
    if left_over > 0 and st.button(t("feed.load_more", n=min(PAGE, left_over), left=f"{left_over:,}"),
                                   width="stretch", icon=":material/expand_more:"):
        st.session_state["feed_shown"] = shown + PAGE
        st.rerun()

# ============================================================================ right: pulse, trending, where
with right:
    # ------------------------------------------------------------------ pulse: each category, newest day vs the day before
    st.markdown(f"##### {t('feed.pulse.title')}")
    pulse = queries.category_pulse()
    if pulse.empty:
        st.caption(t("feed.pulse.none"))
    else:
        rows = []
        for r in pulse.itertuples():
            change = (r.today / r.before - 1) * 100 if r.before else None      # no day before: no arrow
            if change is None or abs(change) < 3:                              # under 3%: call it steady
                arrow = "&#9644;"                                              # a flat bar
            else:                                                              # up or down triangle, one LTR unit in Arabic
                arrow = i18n.bidi(("▲ " if change > 0 else "▼ ") + f"{abs(change):.0f}%")
            color = ui.DOMAIN_COLORS.get(r.domain, ui.NEUTRAL)
            # One row per category: coloured dot + name on one side, count and arrow on the other (flex works in RTL too).
            rows.append(f"<div style='display:flex;justify-content:space-between;gap:.5rem;padding:.15rem 0;"
                        f"border-bottom:1px solid {ui.QUIET_LINE}'>"
                        f"<span><span style='color:{color}'>&#9679;</span> {html.escape(ui.domain_label(r.domain))}</span>"
                        f"<span style='white-space:nowrap'>{i18n.bidi(f'{int(r.today):,}')} "
                        f"<span style='opacity:.65'>{arrow}</span></span></div>")
        st.markdown(f"<div style='font-size:.85rem'>{''.join(rows)}</div>", unsafe_allow_html=True)
        st.caption(t("feed.pulse.caption", day=i18n.date(pulse.day[0], "day")))

    # ------------------------------------------------------------------ trending: share in the last 2 days vs the week before
    st.markdown(f"##### {t('feed.trending.title')}")
    locked = queries.trend_domain()                     # the AI & data edition: only Technology's subcategories
    hot = queries.run("""
        WITH t AS (SELECT * FROM gold.fct_topic_daily WHERE subtopic <> 'All' AND domain <> 'All' AND (? IS NULL OR domain = ?)),
             hi AS (SELECT MAX(day) AS d FROM t)
        SELECT t.domain, t.subtopic,
               SUM(t.articles) FILTER (WHERE t.day > hi.d - 2) * 1.0
                 / NULLIF(SUM(t.day_articles) FILTER (WHERE t.day > hi.d - 2), 0) AS now_share,
               SUM(t.articles) FILTER (WHERE t.day <= hi.d - 2 AND t.day > hi.d - 9) * 1.0
                 / NULLIF(SUM(t.day_articles) FILTER (WHERE t.day <= hi.d - 2 AND t.day > hi.d - 9), 0) AS before_share,
               SUM(t.articles) FILTER (WHERE t.day > hi.d - 2) AS articles
        FROM t, hi GROUP BY ALL
        HAVING articles >= 20 AND before_share > 0
        ORDER BY now_share / before_share DESC LIMIT 6""", [locked, locked])
    if hot.empty:
        st.caption(t("feed.trending.none"))
    for i, r in enumerate(hot.itertuples()):
        lift = (r.now_share / r.before_share - 1) * 100
        # Button text: the subtopic and how much more (or less) of the news it gets. Click = read those stories.
        label = i18n.bidi(f"{i18n.name('subtopic', r.subtopic)}  {'▲' if lift >= 0 else '▼'} {abs(lift):.0f}%")
        tip = t("feed.trending.help", domain=ui.domain_label(r.domain), now=f"{r.now_share:.1%}", before=f"{r.before_share:.1%}")
        if st.button(label, key=f"hot-{i}-{epoch}", width="stretch", help=tip, icon=":material/trending_up:"):
            filters.set_filter(domain=r.domain, sub=r.subtopic)
    if not hot.empty:
        st.caption(t("feed.trending.caption"))

    # ------------------------------------------------------------------ where these stories are
    st.markdown(f"##### {t('feed.where.title')}")
    geo = filters.articles(f, """
        SELECT c.country_fips, c.country_name, c.lat, c.lon, COUNT(DISTINCT fa.article_id) AS articles,
               MODE(fa.primary_domain) AS top_domain
        FROM fa JOIN gold.bridge_article_country b USING (article_id) JOIN gold.dim_country c USING (country_fips)
        WHERE c.lat IS NOT NULL GROUP BY ALL ORDER BY articles DESC LIMIT 60""")
    if geo.empty:
        st.caption(t("feed.where.none"))
    else:
        biggest = geo.articles.max()
        geo["label"] = [ui.country_label(c, n) for c, n in zip(geo.country_fips, geo.country_name, strict=True)]
        geo["radius"] = [80000 + 700000 * math.sqrt(a / biggest) for a in geo.articles]   # area grows with the count
        geo["color"] = [ui.domain_rgb(d) + [170] for d in geo.top_domain]                 # colour = its main topic
        layer = pdk.Layer("ScatterplotLayer", data=geo, id="where", get_position=["lon", "lat"], get_radius="radius",
                          get_fill_color="color", pickable=True, auto_highlight=True, stroked=True,
                          get_line_color=[255, 255, 255], line_width_min_pixels=1)
        # pydeck fills {label} and {articles} itself, per bubble; we only translate the words around them.
        tooltip = {"text": t("feed.where.tooltip", country="{label}", n="{articles}")}
        deck = pdk.Deck(layers=[layer], initial_view_state=pdk.ViewState(latitude=20, longitude=10, zoom=0.4),
                        map_provider="carto", map_style=prefs.map_style(), tooltip=tooltip)
        sel = st.pydeck_chart(deck, on_select="rerun", selection_mode="single-object", key=f"feed-map-{epoch}", height=240)
        clicked = (sel.selection.get("objects", {}) or {}).get("where", []) if sel else []
        if clicked and (clicked[0]["country_fips"],) != f.countries:
            filters.set_filter(country=clicked[0]["country_fips"])
        top8 = geo.head(8)
        st.dataframe(pd.DataFrame({"country": top8.label, "articles": top8.articles}), hide_index=True, width="stretch",
                     column_config={"country": st.column_config.TextColumn(t("feed.where.country")),
                                    "articles": st.column_config.ProgressColumn(t("feed.where.articles"), format="%d",
                                                                                max_value=int(biggest))})
        st.caption(t("feed.where.caption"))
