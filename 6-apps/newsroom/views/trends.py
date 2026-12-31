"""Trends: which topics the world talks about more, or less, over the last week, month or six months.

What you see, top to bottom:
  1. one plain sentence that says what changed most ("Energy is the fastest-rising topic this month")
  2. three tiles: the biggest topic, the fastest riser, the fastest faller
  3. a bubble chart of topics: right = a bigger part of the news, up = growing, bubble size = articles
  4. a heat map: one row per topic, one cell per day (or week), a stronger colour = a bigger share
  5. the biggest movers as buttons that open the news feed on that topic

Data: gold.fct_topic_daily (4-pipelines/duckdb/40_trends.sql) has, for every day, each topic's SHARE of all sampled
articles. We compare shares, not counts, because GDELT is sampled: a day with more files is not a busier news day.

The lesson (analytics engineering): six months of daily counts are stored small (one row per day and topic) and the
share is computed once in gold, so every chart on this page is a simple read plus a little pandas.
"""
from __future__ import annotations

import datetime as dt
import html

import altair as alt
import pandas as pd
import streamlit as st

import filters
import i18n
import queries
import ui
from i18n import date, name, t

PERIODS = {"7d": 7, "30d": 30, "6m": 182}   # period key -> number of days; the label comes from trends.periods.<key>
MIN_ARTICLES = 20                            # a topic with fewer articles is too small to call a "mover" (noise)
GRID = "rgba(128,128,128,0.6)"               # a grey that is visible on light and dark backgrounds


# ----------------------------------------------------------------------------- small helpers
def topic_name(domain: str, subtopic: str) -> str:
    """The translated name of a topic: a subtopic if there is one, else its domain."""
    return name("domain", domain) if subtopic == "All" else name("subtopic", subtopic)


def color_scale() -> alt.Scale:
    """Domain colours keyed by the TRANSLATED domain names, so the legend speaks the reader's language."""
    return alt.Scale(domain=[name("domain", d) for d in ui.DOMAIN_COLORS], range=list(ui.DOMAIN_COLORS.values()))


def compare_days(days: int, available: int) -> int:
    """How many days we can compare with the same number of days before.

    The full period when history allows it; otherwise half of what we have (so a fresh install with one week of
    data still shows "last 3 days vs the 3 days before" instead of an empty chart).
    """
    return days if available >= 2 * days else max(available // 2, 1)


def share_table(rows: pd.DataFrame) -> pd.DataFrame:
    """One row per topic: articles and share of all news over the rows given (share = sum of topic / sum of all)."""
    out = rows.groupby(["domain", "subtopic"]).agg(articles=("articles", "sum"), total=("day_articles", "sum")).reset_index()
    out["share"] = out.articles / out.total
    return out


# ----------------------------------------------------------------------------- header, filters and period
st.title(t("trends.title"))
ui.lesson(t("trends.lesson.concept"), t("trends.lesson.text"))
f = filters.bar(window=False, search=False, region=False, subtopics=False)
# Labels are looked up now, not inside a lambda: Streamlit may call format_func later, outside this page run.
period_names = {p: t(f"trends.periods.{p}") for p in PERIODS}
period = st.segmented_control(t("trends.period_label"), list(PERIODS), default="30d", key="trend_period",
                              format_func=period_names.get) or "30d"   # None = the chosen tab clicked again
days = PERIODS[period]

lo, hi = queries.trend_bounds()
available = (hi - lo).days + 1                       # days of history in the warehouse
start = max(hi - dt.timedelta(days=days - 1), lo)    # first day shown in the heat map
k = compare_days(days, available)                    # days in each half of the comparison
cmp_start, base_start = hi - dt.timedelta(days=k - 1), hi - dt.timedelta(days=2 * k - 1)

level, params = queries.topic_level(f)               # all domains, or the subtopics of the chosen domain
data = queries.run(f"""
    SELECT t.day, t.domain, t.subtopic, t.articles, t.day_articles
    FROM gold.fct_topic_daily t WHERE {level} AND t.day BETWEEN ? AND ?""", [*params, min(start, base_start), hi])
if data.empty:
    st.info(t("trends.no_data"))
    st.stop()
data["day"] = pd.to_datetime(data["day"])

# ----------------------------------------------------------------------------- the numbers behind every chart
now = share_table(data[data.day >= pd.Timestamp(cmp_start)])
before = share_table(data[(data.day >= pd.Timestamp(base_start)) & (data.day < pd.Timestamp(cmp_start))])
summary = now.merge(before[["domain", "subtopic", "share"]].rename(columns={"share": "prev_share"}),
                    on=["domain", "subtopic"], how="left")
summary["change"] = (summary.share / summary.prev_share - 1) * 100      # % change of the SHARE, not of the count
summary["topic"] = [topic_name(d, s) for d, s in zip(summary.domain, summary.subtopic, strict=True)]   # display only
summary["domain_name"] = summary.domain.map(lambda d: name("domain", d))
summary = summary.sort_values("share", ascending=False)
movers = summary.dropna(subset=["change"])
movers = movers[movers.articles >= MIN_ARTICLES]

# "this week" / "this month" / "over six months"; with short history the honest "in the last 3 days"
when = t(f"trends.when.{period}") if k == days else t("trends.when.recent", k=k)
if k < days:                                          # short history: say honestly what we compare
    st.caption(t("trends.short_history", n=available, k=k))
st.caption(t("trends.range", start=date(start, "full"), end=date(hi, "full"), k=k))

# ----------------------------------------------------------------------------- 1. the "so what" in one sentence
leader = summary.iloc[0]
riser = movers[movers.change > 0].nlargest(1, "change")
faller = movers[movers.change < 0].nsmallest(1, "change")
if not riser.empty:
    r = riser.iloc[0]
    headline = t("trends.headline.rising", topic=r.topic, when=when, change=f"{r.change:+.0f}%")
    accent = ui.DOMAIN_COLORS.get(r.domain, ui.NEUTRAL)
else:
    headline = t("trends.headline.leader", topic=leader.topic, when=when, share=f"{leader.share:.0%}")
    accent = ui.DOMAIN_COLORS.get(leader.domain, ui.NEUTRAL)
detail = ""
if not faller.empty:
    detail = t("trends.headline.cooling", topic=faller.iloc[0].topic, change=f"{faller.iloc[0].change:+.0f}%")
# Inherit the text colour and use a coloured edge on the reading side (inline-start), so it works in light, dark and RTL.
st.markdown(f"""<div style="border-inline-start:6px solid {accent}; padding:.6rem 1rem; margin:.4rem 0 1rem;
background:rgba(128,128,128,.08); border-radius:6px; color:inherit">
<div style="font-size:1.35rem; font-weight:600; line-height:1.35">{html.escape(headline)}</div>
<div style="opacity:.75; margin-top:.2rem">{html.escape(detail)}</div></div>""", unsafe_allow_html=True)

# ----------------------------------------------------------------------------- 2. three tiles
c1, c2, c3 = st.columns(3, border=True)
c1.metric(t("trends.tiles.biggest"), leader.topic, t("trends.tiles.of_news", share=f"{leader.share:.1%}"), delta_color="off")
if not riser.empty:
    c2.metric(t("trends.tiles.riser"), riser.iloc[0].topic, i18n.bidi(f"{riser.iloc[0].change:+.0f}%"))
else:
    c2.metric(t("trends.tiles.riser"), "–")
if not faller.empty:
    c3.metric(t("trends.tiles.faller"), faller.iloc[0].topic, i18n.bidi(f"{faller.iloc[0].change:+.0f}%"))
else:
    c3.metric(t("trends.tiles.faller"), "–")

# ----------------------------------------------------------------------------- 3. bubble chart: where each topic stands
st.subheader(t("trends.bubbles.title"))
st.caption(t("trends.bubbles.how"))
points = summary.dropna(subset=["change"]).copy()
if points.empty:
    st.info(t("trends.bubbles.no_compare"))
else:
    tip = [alt.Tooltip("topic:N", title=t("trends.axis.topic")),
           alt.Tooltip("domain_name:N", title=t("trends.axis.category")),
           alt.Tooltip("share:Q", title=t("trends.axis.share_now"), format=".1%"),
           alt.Tooltip("prev_share:Q", title=t("trends.axis.share_before"), format=".1%"),
           alt.Tooltip("change:Q", title=t("trends.axis.change"), format="+.0f"),
           alt.Tooltip("articles:Q", title=t("trends.axis.articles"), format=",")]
    base = alt.Chart(points).encode(
        x=alt.X("share:Q", title=t("trends.axis.share_now"), axis=alt.Axis(format="%"), scale=alt.Scale(zero=False, padding=30)),
        y=alt.Y("change:Q", title=t("trends.axis.change"), scale=alt.Scale(padding=30)))
    bubbles = base.mark_circle(opacity=0.75, stroke=GRID, strokeWidth=1).encode(
        size=alt.Size("articles:Q", title=t("trends.axis.size"), scale=alt.Scale(range=[80, 2400]),
                      legend=alt.Legend(orient="bottom", format="~s")),
        color=alt.Color("domain_name:N", title=t("trends.axis.colour"), scale=color_scale(), legend=alt.Legend(orient="bottom")),
        tooltip=tip)
    # Labels in the domain colour: readable on both themes (Altair text would otherwise be one fixed colour).
    labels = base.mark_text(dy=-16, fontSize=11, fontWeight="bold").encode(
        text="topic:N", color=alt.Color("domain_name:N", scale=color_scale(), legend=None))
    zero = alt.Chart(pd.DataFrame({"y": [0]})).mark_rule(color=GRID, strokeDash=[4, 4]).encode(y="y:Q")
    # Four plain-language corner notes, so a reader knows what "top right" means without reading the axes.
    x_lo, x_hi = points.share.min(), points.share.max()
    y_lo, y_hi = min(points.change.min(), -1), max(points.change.max(), 1)
    corners = pd.DataFrame({
        "x": [x_lo, x_hi, x_lo, x_hi], "y": [y_hi, y_hi, y_lo, y_lo],
        "side": ["left", "right", "left", "right"],
        "text": [t("trends.corners.small_up"), t("trends.corners.big_up"), t("trends.corners.small_down"),
                 t("trends.corners.big_down")]})
    notes = [alt.Chart(corners[corners.side == a]).mark_text(align=a, baseline="middle", fontSize=11, opacity=0.55,
                                                                fontStyle="italic", color=GRID)
             .encode(x="x:Q", y="y:Q", text="text:N") for a in ("left", "right")]
    st.altair_chart((zero + notes[0] + notes[1] + bubbles + labels).properties(height=440), width="stretch")

# ----------------------------------------------------------------------------- 4. heat map: topic x day (or week)
st.subheader(t("trends.heat.title"))
grain = "week" if days > 31 else "day"
shown = data[data.day >= pd.Timestamp(start)].copy()
if grain == "week":
    shown["day"] = shown.day.dt.to_period("W-SUN").dt.start_time        # Monday of each week
heat = shown.groupby(["domain", "subtopic", "day"]).agg(articles=("articles", "sum"), total=("day_articles", "sum")).reset_index()
heat["share"] = heat.articles / heat.total
heat["topic"] = [topic_name(d, s) for d, s in zip(heat.domain, heat.subtopic, strict=True)]
# The x axis is text we format ourselves (i18n.date), so month and weekday names follow the chosen language.
heat["when"] = heat.day.map(lambda d: date(d, "full" if grain == "week" else "day"))
day_order = [date(d, "full" if grain == "week" else "day") for d in sorted(heat.day.unique())]
chart = (alt.Chart(heat).mark_rect(cornerRadius=2)
         .encode(x=alt.X("when:O", sort=day_order, title=None, axis=alt.Axis(labelAngle=-45)),
                 y=alt.Y("topic:N", sort=summary.topic.tolist(), title=None),
                 # No colour scheme given: Streamlit's theme supplies a sequential ramp that suits light AND dark.
                 color=alt.Color("share:Q", title=t("trends.axis.share"), legend=alt.Legend(format="%")),
                 tooltip=[alt.Tooltip("topic:N", title=t("trends.axis.topic")),
                          alt.Tooltip("when:O", title=t(f"trends.axis.{grain}")),
                          alt.Tooltip("share:Q", title=t("trends.axis.share"), format=".1%"),
                          alt.Tooltip("articles:Q", title=t("trends.axis.articles"), format=",")])
         .properties(height=max(240, 28 * heat.topic.nunique())))
st.altair_chart(chart, width="stretch")
st.caption(t(f"trends.heat.how_{grain}"))

# ----------------------------------------------------------------------------- 5. movers: click to read the stories
st.subheader(t("trends.movers.title"))
st.caption(t("trends.movers.how"))
up, down = st.columns(2)
groups = [(up, "up", movers[movers.change > 0].nlargest(5, "change")),
          (down, "down", movers[movers.change < 0].nsmallest(5, "change"))]
for col, kind, rows in groups:
    with col:
        st.markdown(f"**{t(f'trends.movers.{kind}')}**")
        if rows.empty:
            st.caption(t("trends.movers.none"))
        for i, r in enumerate(rows.itertuples()):
            label = t("trends.movers.button", topic=r.topic, change=f"{r.change:+.0f}%", share=f"{r.share:.1%}")
            if st.button(label, key=f"mv-{kind}-{i}", width="stretch", icon=":material/feed:", help=t("trends.movers.help")):
                filters.set_filter(page="views/feed.py", domain=r.domain, sub=r.subtopic)   # raw names: filters need them
