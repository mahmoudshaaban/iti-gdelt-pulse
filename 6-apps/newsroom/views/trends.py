"""Trends: which topics the world talks about more, or less, over the last week, month or six months.

What you see, top to bottom:
  1. one plain sentence that says what changed most ("Energy is the fastest-rising topic this month")
  2. three tiles: the biggest topic, the fastest riser, the fastest faller
  3. a bubble chart of topics: right = a bigger part of the news, up = growing, bubble size = articles
  4. a heat map: one row per subcategory, one cell per day (or week), a stronger colour = a bigger share;
     hover a cell for the numbers, click it to drill through to that subcategory's stories in that week
  5. a calendar of daily article volume (click a day for the categories that led it)
  6. the biggest movers as buttons that open the news feed on that topic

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

import charts
import filters
import i18n
import queries
import ui
from i18n import date, name, t, tl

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


# ----------------------------------------------------------------------------- interactive charts (ECharts, see charts.py)
HEAT_TOPICS = 16                              # rows in the heat map: the biggest subcategories, so it stays readable


def tip_html(title: str, rows: list[tuple[str, str]], hint: str = "") -> str:
    """Tooltip HTML built in Python: a bold title, 'label: value' lines and an optional hint. Data is escaped."""
    lines = [f"<b>{html.escape(title)}</b>"] + [f"{html.escape(k)}: <b>{html.escape(v)}</b>" for k, v in rows]
    if hint:
        lines.append(f"<span style='opacity:.7'>{html.escape(hint)}</span>")
    return "<br/>".join(lines)


def heat_cells(domain: str | None, first: dt.date, last: dt.date, grain: str) -> pd.DataFrame:
    """Share of the news per subcategory and day (or week), for the biggest subcategories. Aggregated in SQL.

    `domain` = only its subcategories; None = the biggest subcategories of every category.
    """
    where, params = ("AND t.domain = ?", [domain]) if domain else ("", [])
    bucket = "date_trunc('week', t.day)" if grain == "week" else "t.day"      # fixed SQL text, never user input
    cells = queries.run(f"""
        WITH rows AS (
            SELECT {bucket} AS bucket, t.domain, t.subtopic, SUM(t.articles) AS articles, SUM(t.day_articles) AS total
            FROM gold.fct_topic_daily t
            WHERE t.subtopic <> 'All' AND t.domain <> 'All' {where} AND t.day BETWEEN ? AND ?
            GROUP BY ALL),
        top AS (SELECT domain, subtopic, SUM(articles) AS n FROM rows GROUP BY ALL ORDER BY n DESC LIMIT {HEAT_TOPICS})
        SELECT r.*, top.n FROM rows r JOIN top USING (domain, subtopic) ORDER BY top.n, r.bucket""",
        [*params, first, last])
    if cells.empty:
        return cells
    cells["bucket"] = pd.to_datetime(cells.bucket)
    cells["share"] = cells.articles / cells.total
    cells["topic"] = [name("subtopic", s) for s in cells.subtopic]
    return cells


def heat_options(cells: pd.DataFrame, grain: str) -> dict:
    """ECharts heat map: one row per subcategory, one column per day or week, colour = share. Every cell is clickable."""
    buckets = sorted(cells.bucket.unique())
    topics = list(dict.fromkeys(cells.topic))                 # smallest first: ECharts draws the first row at the bottom
    step = dt.timedelta(days=6 if grain == "week" else 0)     # a week cell covers Monday to Sunday
    data = []
    for r in cells.itertuples():
        when = date(r.bucket, "full" if grain == "week" else "day")
        data.append({
            "value": [buckets.index(r.bucket), topics.index(r.topic), round(r.share * 100, 2)],
            # what the click sends back to Python (see drill_panel)
            "domain": r.domain, "subtopic": r.subtopic, "topic": r.topic, "share": float(r.share),
            "articles": int(r.articles), "start": r.bucket.date().isoformat(), "end": (r.bucket + step).date().isoformat(),
            "tooltip": {"formatter": tip_html(r.topic, [(t(f"trends.axis.{grain}"), when),
                                                   (t("trends.axis.share"), f"{r.share:.1%}"),
                                                   (t("trends.axis.articles"), f"{int(r.articles):,}")],
                                         t("trends.drill.click"))},
        })
    top = float(cells.share.max() * 100)
    return charts.base(
        grid={"left": 8, "right": 16, "top": 10, "bottom": 70, "containLabel": True},
        xAxis={"type": "category", "data": [date(b, "day") for b in buckets], "axisLabel": {"rotate": 45},
               "splitArea": {"show": False}},
        yAxis={"type": "category", "data": topics, "splitArea": {"show": False}},
        visualMap={"min": 0, "max": round(top, 1), "calculable": True, "orient": "horizontal", "left": "center",
                   "bottom": 0, "itemHeight": 160, "formatter": "{value}%", "precision": 1,
                   "inRange": {"color": ["rgba(195,39,46,0.06)", charts.ITI_RED]}},
        series=[{"type": "heatmap", "data": data, "itemStyle": {"borderColor": "rgba(128,128,128,.25)", "borderWidth": 1},
                 "emphasis": {"itemStyle": {"borderColor": "#000", "borderWidth": 2}}}])


def drill_panel(cell: dict, grain: str) -> None:
    """Drill-through from one heat-map cell: that subcategory in that day or week, its top stories, and where to go next."""
    domain, subtopic = cell["domain"], cell["subtopic"]
    first, last = dt.date.fromisoformat(cell["start"]), dt.date.fromisoformat(cell["end"])
    when = date(first, "full") if first == last else t("trends.drill.week", start=date(first, "full"), end=date(last, "full"))
    with st.container(border=True):
        st.markdown(f"#### {cell['topic']} · {when}")
        k1, k2, k3 = st.columns(3)
        k1.metric(t("trends.axis.share"), f"{cell['share']:.1%}")
        k2.metric(t("trends.axis.articles"), f"{cell['articles']:,}")
        k3.metric(t("trends.axis.category"), name("domain", domain))
        stories = queries.feed(queries.Filters(domains=(domain,), subtopics=(subtopic,), start=first, end=last), 6,
                               order="outlets")
        st.markdown(f"**{t('trends.drill.stories')}**")
        if stories.empty:
            st.caption(t("trends.drill.no_stories"))
        else:
            ui.feed_cards(stories)
        b1, b2 = st.columns(2)
        if b1.button(t("trends.drill.feed"), icon=":material/feed:", key="drill-feed", width="stretch"):
            filters.set_filter(page="views/feed.py", domain=domain, sub=subtopic)
        if b2.button(t("trends.drill.outlook"), icon=":material/trending_up:", key="drill-outlook", width="stretch"):
            st.session_state["outlook_topic"] = f"{domain}|{subtopic}"     # Outlook opens on this subcategory
            st.switch_page("views/outlook.py")


def calendar_options(volume: pd.DataFrame, first: dt.date, last: dt.date) -> dict:
    """ECharts calendar heat map: one square per day, a darker blue = more articles sampled that day."""
    text = charts.base()["textStyle"]["color"]
    days = tl("common.calendar.days")                          # Monday first in our locales
    data = [{"value": [pd.Timestamp(r.day).date().isoformat(), int(r.articles)], "day": pd.Timestamp(r.day).date().isoformat(),
             "tooltip": {"formatter": tip_html(date(r.day, "long"), [(t("trends.axis.articles"), f"{int(r.articles):,}")],
                                          t("trends.calendar.click"))}}
            for r in volume.itertuples()]
    return charts.base(
        visualMap={"min": int(volume.articles.min()), "max": int(volume.articles.max()), "orient": "horizontal",
                   "left": "center", "top": 0, "itemHeight": 160, "calculable": True,
                   "inRange": {"color": ["rgba(47,111,222,0.10)", charts.PALETTE[1]]}},
        calendar={"range": [first.isoformat(), last.isoformat()], "top": 95, "left": 40, "right": 16, "cellSize": ["auto", 16],
                  "dayLabel": {"firstDay": 1, "nameMap": [days[6], *days[:6]], "color": text},   # ECharts wants Sunday first
                  "monthLabel": {"nameMap": tl("common.calendar.months"), "color": text},
                  "yearLabel": {"show": False},
                  "itemStyle": {"color": "transparent", "borderColor": "rgba(128,128,128,.25)"},
                  "splitLine": {"lineStyle": {"color": "rgba(128,128,128,.6)"}}},
        series=[{"type": "heatmap", "coordinateSystem": "calendar", "data": data}])


def day_panel(day: str) -> None:
    """Drill-through from one calendar day: how much news there was, and which categories led it."""
    rows = queries.run("""SELECT domain, articles, day_articles FROM gold.fct_topic_daily
                          WHERE day = ? AND domain <> 'All' AND subtopic = 'All' ORDER BY articles DESC LIMIT 4""",
                       [dt.date.fromisoformat(day)])
    if rows.empty:
        return
    comma = "، " if i18n.is_rtl() else ", "                  # the Arabic comma in Arabic
    leaders = comma.join(f"{name('domain', r.domain)} {r.articles / r.day_articles:.0%}" for r in rows.itertuples())
    st.info(t("trends.calendar.day", day=date(day, "long"), n=f"{int(rows.day_articles.iloc[0]):,}", leaders=leaders),
            icon=":material/calendar_month:")


# ----------------------------------------------------------------------------- header, filters and period
st.title(t("trends.title"))
ui.lesson(t("trends.lesson.concept"), t("trends.lesson.text"))
f = filters.daily_bar(window=False, search=False, region=False, subtopics=False)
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
    c2.metric(t("trends.tiles.riser"), riser.iloc[0].topic, i18n.bidi(f"{riser.iloc[0].change:+.0f}%"),
              **ui.delta_style(riser.iloc[0].change))
else:
    c2.metric(t("trends.tiles.riser"), "–")
if not faller.empty:
    c3.metric(t("trends.tiles.faller"), faller.iloc[0].topic, i18n.bidi(f"{faller.iloc[0].change:+.0f}%"),
              **ui.delta_style(faller.iloc[0].change))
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
                      legend=alt.Legend(orient="bottom", format="~s", symbolFillColor=GRID, symbolStrokeColor=GRID)),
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

# ----------------------------------------------------------------------------- 4. heat map: subcategory x day (or week)
st.subheader(t("trends.heat.title"))
grain = "week" if days > 31 else "day"                # 26 weekly columns read better than 182 daily ones
st.caption(t(f"trends.heat.how_{grain}"))
cells = heat_cells(f.domains[0] if f.domains else None, start, hi, grain)
cell = None
if cells.empty:
    st.caption(t("trends.no_data"))
else:
    # A new key per period and category: an old click never drills into a cell that is no longer on screen.
    clicked = charts.show(heat_options(cells, grain), key=f"trend-heat-{period}-{'-'.join(f.domains)}",
                          height=max(300, 30 * cells.topic.nunique() + 110))
    cell = clicked.get("data") if clicked else None

# ----------------------------------------------------------------------------- 4b. drill-through: the stories behind a cell
if isinstance(cell, dict) and cell.get("subtopic"):
    drill_panel(cell, grain)
else:
    st.caption(t("trends.drill.hint"))

# ----------------------------------------------------------------------------- 5. calendar: how much news per day
st.subheader(t("trends.calendar.title"))
st.caption(t("trends.calendar.how"))
volume = queries.run("SELECT day, MAX(day_articles) AS articles FROM gold.fct_topic_daily GROUP BY 1 ORDER BY 1")
day_click = charts.show(calendar_options(volume, lo, hi), key="trend-calendar", height=255)
if day_click and isinstance(day_click.get("data"), dict) and day_click["data"].get("day"):
    day_panel(day_click["data"]["day"])

# ----------------------------------------------------------------------------- 6. movers: click to read the stories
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
