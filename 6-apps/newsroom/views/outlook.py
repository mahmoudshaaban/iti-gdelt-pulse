"""Outlook: predictive analytics made simple. Which topics will probably get more, or less, attention next month?

What you see, top to bottom:
  1. "predictive analytics in three steps", for readers who never saw a forecast
  2. one plain sentence with the main expectation, then "rising" and "cooling" cards (each with a small chart:
     hover it for the actual, the forecast and the band), then a ranked "movers" bar: click a bar for its stories
  3. one topic up close: solid line = what happened, dashed line = the forecast, shaded band = the likely range
  4. every topic in a table, then "how to read this", "how it works" (the real code) and honest limits
  5. a small playground: the same method on three toy patterns, so you can see how it behaves

Data: gold.topic_outlook and gold.fct_topic_forecast, written by src/pulse/pipelines/forecast.py on every build from
gold.fct_topic_daily. When there is not enough history yet (8 weeks are needed), the page explains why and still
teaches the method with the playground, instead of showing an empty screen.

The lesson (predictive analytics): a transparent forecast on top of gold. Holt's damped trend is a dozen lines of
plain Python, shown on this page, so it can be checked, not trusted blindly.
"""
from __future__ import annotations

import datetime as dt
import html
import inspect
import json
import math

import altair as alt
import duckdb
import pandas as pd
import streamlit as st

import charts
import filters
import i18n
import queries
import ui
from i18n import date, name, t, tl
from pulse.pipelines import forecast as fc

GRID = "rgba(128,128,128,0.6)"     # a grey that is visible on light and dark backgrounds
TREND_BADGE = {"rising": "green", "steady": "gray", "cooling": "orange"}   # Streamlit badge colour per trend label


# ----------------------------------------------------------------------------- small helpers
def safe_run(sql: str, params: list | None = None) -> pd.DataFrame:
    """queries.run, but an old warehouse without the forecast tables gives an empty table instead of a crash."""
    try:
        return queries.run(sql, params or [])
    except duckdb.Error:
        return pd.DataFrame()


def topic_name(domain: str, subtopic: str) -> str:
    """The translated name of a topic: a subtopic if there is one, else its domain."""
    return name("domain", domain) if subtopic == "All" else name("subtopic", subtopic)


def trend_word(trend: str) -> str:
    """rising / steady / cooling in the reader's language."""
    return t(f"outlook.trend.{trend}")


def month_axis() -> alt.Axis:
    """A date axis with month names in the reader's language.

    Altair (Vega) would print English month names; labelExpr builds 'day + month' from our calendar list instead.
    """
    months = json.dumps(tl("common.calendar.months"), ensure_ascii=False)
    return alt.Axis(labelExpr=f"date(datum.value) + ' ' + {months}[month(datum.value)]", title=None, labelAngle=0)


def hover_table(series: pd.DataFrame) -> pd.DataFrame:
    """One row per week with the actual, the forecast and the band as ready text, for the hover tooltip.

    The text is formatted here ("4.2%" or "–") so a week without a forecast shows a dash, not "null".
    """
    def pct(v: object) -> str:
        return "–" if pd.isna(v) else f"{v:.1%}"

    actual = series[series.kind == "actual"].set_index("week_start").share
    ahead = series[series.kind == "forecast"].set_index("week_start")
    weeks = pd.DataFrame({"week_start": sorted(series.week_start.unique())})
    weeks["week"] = weeks.week_start.map(lambda d: date(d, "full"))
    weeks["actual_txt"] = weeks.week_start.map(lambda w: pct(actual.get(w)))
    weeks["forecast_txt"] = weeks.week_start.map(lambda w: pct(ahead.share.get(w)))
    weeks["band_txt"] = weeks.week_start.map(
        lambda w: f"{ahead.lower[w]:.1%} – {ahead.upper[w]:.1%}" if w in ahead.index else "–")
    return weeks


def forecast_chart(series: pd.DataFrame, color: str, height: int = 340, compact: bool = False) -> alt.LayerChart:
    """History (solid), forecast (dashed) and the likely range (shaded band) for one weekly series.

    `series` has columns week_start, share, lower, upper, kind ('actual' or 'forecast').
    Hover anywhere: a vertical line follows the mouse and one tooltip gives the week's actual, forecast and band.
    `compact` = a small version for the forecast cards (no axis titles, no "now" label).
    """
    series = series.copy()
    actual = series[series.kind == "actual"]
    ahead = series[series.kind == "forecast"]
    joined = pd.concat([actual.tail(1), ahead])      # start the dashed line at the last real week, so the lines touch
    x = alt.X("week_start:T", axis=None if compact else month_axis())
    y_title = None if compact else t("outlook.chart.y")
    y_axis = alt.Axis(format="%", tickCount=3) if compact else alt.Axis(format="%")
    band = alt.Chart(joined).mark_area(opacity=0.18, color=color).encode(
        x=x, y=alt.Y("lower:Q", title=y_title, axis=y_axis), y2="upper:Q")
    past = alt.Chart(actual).mark_line(point=not compact, color=color, strokeWidth=2.5).encode(x=x, y="share:Q")
    future = alt.Chart(joined).mark_line(strokeDash=[6, 4], point=not compact, color=color, strokeWidth=2.5).encode(
        x=x, y="share:Q")
    # The hover layer: an invisible rule per week; the nearest one to the mouse lights up and carries the tooltip.
    hover = alt.selection_point(nearest=True, on="pointerover", fields=["week_start"], empty=False, clear="pointerout")
    rule = alt.Chart(hover_table(series)).mark_rule(color=GRID, strokeWidth=8 if compact else 10).encode(
        x="week_start:T", opacity=alt.condition(hover, alt.value(0.35), alt.value(0)),
        tooltip=[alt.Tooltip("week:N", title=t("outlook.chart.week")),
                 alt.Tooltip("actual_txt:N", title=t("outlook.chart.actual")),
                 alt.Tooltip("forecast_txt:N", title=t("outlook.chart.forecast")),
                 alt.Tooltip("band_txt:N", title=t("outlook.chart.band"))]).add_params(hover)
    # A dotted "now" line where history ends and the forecast begins; grey works on both themes.
    now = alt.Chart(actual.tail(1)).mark_rule(color=GRID, strokeDash=[2, 3]).encode(x="week_start:T")
    layers = [band, now, past, future, rule]
    if not compact:
        layers.insert(2, alt.Chart(actual.tail(1)).mark_text(dx=4, color=GRID, align="left", baseline="top").encode(
            x="week_start:T", y=alt.value(4), text=alt.value(t("outlook.chart.now"))))   # y in pixels: top of the plot
    return alt.layer(*layers).properties(height=height)


def movers_options(rows: pd.DataFrame) -> dict:
    """ECharts ranked bar: expected change of share per subcategory, green = rising, orange = cooling. Bars are clickable."""
    rows = rows.sort_values("change_pct")                    # ECharts draws the first category at the bottom
    data = [{"value": round(float(r.change_pct), 1), "domain": r.domain, "subtopic": r.subtopic, "topic": r.topic,
             "itemStyle": {"color": charts.TONE["positive"] if r.change_pct > 0 else "#E08A00",
                           "borderRadius": [0, 4, 4, 0] if r.change_pct > 0 else [4, 0, 0, 4]},
             "tooltip": {"formatter": tip_html(r.topic, [(t("outlook.table.category"), r.category),
                                                    (t("outlook.table.recent"), f"{r.recent_share:.1%}"),
                                                    (t("outlook.table.next"), f"{r.next_share:.1%}"),
                                                    (t("outlook.table.change"), f"{r.change_pct:+.1f}%"),
                                                    (t("outlook.table.trend"), r.trend_label)],
                                          t("outlook.movers.click"))}}
            for r in rows.itertuples()]
    return charts.base(
        grid={"left": 8, "right": 24, "top": 8, "bottom": 24, "containLabel": True},
        xAxis={"type": "value", "axisLabel": {"formatter": "{value}%"},
               "splitLine": {"lineStyle": {"color": "rgba(128,128,128,.2)"}}},
        yAxis={"type": "category", "data": [r.topic for r in rows.itertuples()], "axisTick": {"show": False}},
        series=[{"type": "bar", "data": data, "barMaxWidth": 18,
                 "label": {"show": True, "position": "right", "formatter": "{c}%", "fontSize": 11,
                           "color": charts.base()["textStyle"]["color"], "textBorderWidth": 0}}])   # crisp in dark mode


def tip_html(title: str, rows: list[tuple[str, str]], hint: str = "") -> str:
    """Tooltip HTML built in Python: a bold title, 'label: value' lines and an optional hint. Data is escaped."""
    lines = [f"<b>{html.escape(title)}</b>"] + [f"{html.escape(k)}: <b>{html.escape(v)}</b>" for k, v in rows]
    if hint:
        lines.append(f"<span style='opacity:.7'>{html.escape(hint)}</span>")
    return "<br/>".join(lines)


def how_it_works() -> None:
    """The method in plain words, the real code, and its limits (shown with and without history)."""
    with st.expander(t("outlook.read.title"), icon=":material/visibility:"):
        st.markdown("\n".join(f"- {item}" for item in tl("outlook.read.items")))
    with st.expander(t("outlook.method.title"), icon=":material/functions:"):
        st.markdown(t("outlook.method.text", alpha=fc.ALPHA, beta=fc.BETA, phi=fc.PHI, weeks=fc.MIN_WEEKS))
        st.code(inspect.getsource(fc.holt), language="python")   # the exact code the pipeline runs, not a copy
        st.caption(t("outlook.method.source"))
    with st.expander(t("outlook.limits.title"), icon=":material/warning:"):
        st.markdown("\n".join(f"- {item}" for item in tl("outlook.limits.items")))


def toy_series(pattern: str, end: dt.date) -> pd.DataFrame:
    """Twelve made-up weekly shares with a clear shape, then the real Holt forecast on top (for the playground)."""
    weeks = 12
    if pattern == "growing":
        values = [0.05 + 0.004 * i + 0.003 * math.sin(i * 1.3) for i in range(weeks)]
    elif pattern == "spike":
        values = [0.06 + 0.002 * math.sin(i) + (0.06 if i == 9 else 0.03 if i == 10 else 0.0) for i in range(weeks)]
    else:  # "fading"
        values = [0.12 - 0.005 * i + 0.003 * math.sin(i * 1.7) for i in range(weeks)]
    ahead, sigma = fc.holt(values)
    first = end - dt.timedelta(weeks=weeks - 1)
    rows = [(first + dt.timedelta(weeks=i), v, v, v, "actual") for i, v in enumerate(values)]
    for h, v in enumerate(ahead, start=1):          # the same band formula as forecast.write()
        band = 1.96 * sigma * math.sqrt(h)
        rows.append((end + dt.timedelta(weeks=h), max(v, 0.0), max(v - band, 0.0), v + band, "forecast"))
    out = pd.DataFrame(rows, columns=["week_start", "share", "lower", "upper", "kind"])
    out["week_start"] = pd.to_datetime(out.week_start)
    return out


def playground() -> None:
    """The real method on three toy patterns: see how the dashed line follows a trend, forgets a spike, fades a fall."""
    st.subheader(t("outlook.play.title"))
    st.caption(t("outlook.play.how"))
    names = {p: t(f"outlook.play.patterns.{p}") for p in ("growing", "spike", "fading")}   # looked up now, not later
    pattern = st.segmented_control(t("outlook.play.pattern"), list(names), default="growing",
                                   key="outlook_toy", format_func=names.get) or "growing"
    st.altair_chart(forecast_chart(toy_series(pattern, dt.date.today()), "#C3272E"), width="stretch")
    st.caption(t(f"outlook.play.notes.{pattern}"))


def intro() -> None:
    """Predictive analytics in three steps, for a reader who has never seen a forecast."""
    st.markdown(f"#### {t('outlook.intro.title')}")
    cols = st.columns(3, border=True)
    for col, (icon, step) in zip(cols, [(":material/history:", "count"), (":material/insights:", "pattern"),
                                        (":material/trending_up:", "project")], strict=True):
        col.markdown(f"{icon} **{t(f'outlook.intro.{step}.title')}**")
        col.caption(t(f"outlook.intro.{step}.text"))


# ----------------------------------------------------------------------------- header and filters
st.title(t("outlook.title"))
ui.lesson(t("outlook.lesson.concept"), t("outlook.lesson.text"))
intro()
f = filters.daily_bar(window=False, search=False, region=False, subtopics=False)
# Subcategories always: the 7 big categories move slowly (they are averages), the stories are one level down.
# "All" = every subcategory of every category; a chosen category = its own subcategories.
level = "o.domain = ? AND o.subtopic <> 'All'" if f.domains else "o.subtopic <> 'All'"
params = [f.domains[0]] if f.domains else []
outlook = safe_run(f"""
    SELECT o.domain, o.subtopic, o.weeks, o.recent_share, o.next_share, o.change_pct, o.trend
    FROM gold.topic_outlook o WHERE {level} ORDER BY o.change_pct DESC""", params)

# ----------------------------------------------------------------------------- not enough history: explain, then teach
if outlook.empty:
    weeks = safe_run("SELECT COUNT(DISTINCT date_trunc('week', day)) AS n FROM gold.fct_topic_daily")
    have = int(weeks.n[0]) if not weeks.empty and pd.notna(weeks.n[0]) else 0
    st.info(t("outlook.empty.title"), icon=":material/hourglass_top:")
    st.progress(min(have / fc.MIN_WEEKS, 1.0), text=t("outlook.empty.progress", have=have, need=fc.MIN_WEEKS))
    st.markdown(t("outlook.empty.why", need=fc.MIN_WEEKS))
    st.caption(t("outlook.empty.fix"))
    playground()
    how_it_works()
    st.stop()

# ----------------------------------------------------------------------------- display columns (raw values stay for logic)
outlook["topic"] = [topic_name(d, s) for d, s in zip(outlook.domain, outlook.subtopic, strict=True)]
outlook["category"] = outlook.domain.map(lambda d: name("domain", d))
outlook["trend_label"] = outlook.trend.map(trend_word)

# ----------------------------------------------------------------------------- 1. the main expectation in one sentence
top = outlook.iloc[0]                                   # sorted by expected change, biggest first
low = outlook.iloc[-1]
if top.trend == "rising":
    headline = t("outlook.headline.rising", topic=top.topic, now=f"{top.recent_share:.1%}", next=f"{top.next_share:.1%}",
                 change=f"{top.change_pct:+.0f}%", weeks=fc.HORIZON_WEEKS)
else:
    headline = t("outlook.headline.calm", weeks=fc.HORIZON_WEEKS)
detail = t("outlook.headline.cooling", topic=low.topic, change=f"{low.change_pct:+.0f}%") if low.trend == "cooling" else ""
accent = ui.DOMAIN_COLORS.get(top.domain, ui.NEUTRAL)
# Inherit the text colour; the coloured edge sits on the reading side (inline-start), so light, dark and RTL all work.
st.markdown(f"""<div style="border-inline-start:6px solid {accent}; padding:.6rem 1rem; margin:.4rem 0 1rem;
background:rgba(128,128,128,.08); border-radius:6px; color:inherit">
<div style="font-size:1.3rem; font-weight:600; line-height:1.35">{html.escape(headline)}</div>
<div style="opacity:.75; margin-top:.2rem">{html.escape(detail)}</div></div>""", unsafe_allow_html=True)

# ----------------------------------------------------------------------------- 2. rising and cooling cards
st.caption(t("outlook.read.caption"), help=t("outlook.read.title"))   # how to read every chart below, in one line
# Every weekly series this page draws, in one query (the cards and the close-up all read from it).
all_series = safe_run(f"""SELECT o.domain, o.subtopic, o.week_start, o.share, o.lower, o.upper, o.kind
                          FROM gold.fct_topic_forecast o WHERE {level} ORDER BY o.week_start""", params)
if not all_series.empty:
    all_series["week_start"] = pd.to_datetime(all_series.week_start)


def series_of(domain: str, subtopic: str) -> pd.DataFrame:
    """The weekly actual + forecast rows of one subcategory (from the single query above)."""
    if all_series.empty:
        return all_series
    return all_series[(all_series.domain == domain) & (all_series.subtopic == subtopic)]


for kind, rows in [("rising", outlook[outlook.trend == "rising"].head(4)),
                   ("cooling", outlook[outlook.trend == "cooling"].sort_values("change_pct").head(4))]:
    st.subheader(t(f"outlook.cards.{kind}"))
    if rows.empty:
        st.caption(t(f"outlook.cards.none_{kind}"))
        continue
    cols = st.columns(4)   # always four slots, so cards keep one width; only filled slots get a border
    for slot, r in zip(cols, rows.itertuples(), strict=False):
        col = slot.container(border=True)
        col.metric(r.topic, f"{r.next_share:.1%}", i18n.bidi(f"{r.change_pct:+.0f}%"), **ui.delta_style(r.change_pct),
                   help=t("outlook.cards.help", category=r.category, now=f"{r.recent_share:.1%}", next=f"{r.next_share:.1%}"))
        mini = series_of(r.domain, r.subtopic)
        if not mini.empty:   # a small chart per card: hover it for the actual, the forecast and the band
            col.altair_chart(forecast_chart(mini, ui.DOMAIN_COLORS.get(r.domain, ui.NEUTRAL), height=110, compact=True),
                             width="stretch")
        col.caption(t("outlook.cards.now_next", now=f"{r.recent_share:.1%}", next=f"{r.next_share:.1%}"))

# ----------------------------------------------------------------------------- 2b. movers: ranked bar, click to drill through
st.subheader(t("outlook.movers.title"))
st.caption(t("outlook.movers.how"))
ranked = pd.concat([outlook.nlargest(8, "change_pct"), outlook.nsmallest(8, "change_pct")])   # 8 up + 8 down at most
ranked = ranked.drop_duplicates(["domain", "subtopic"])
clicked = charts.show(movers_options(ranked), key=f"outlook-movers-{'-'.join(f.domains)}",
                      height=max(260, 26 * len(ranked) + 40))
bar = clicked.get("data") if clicked else None
if isinstance(bar, dict) and bar.get("subtopic"):
    key = f"{bar['domain']}|{bar['subtopic']}"
    if st.session_state.get("_outlook_last_click") != key:     # a click is remembered: apply it once, not on every rerun
        st.session_state["_outlook_last_click"] = key
        st.session_state["outlook_topic"] = key                # the close-up below follows the clicked bar
    with st.container(border=True):
        st.markdown(f"#### {bar['topic']}")
        stories = queries.feed(queries.Filters(domains=(bar["domain"],), subtopics=(bar["subtopic"],)), 5, order="outlets")
        st.markdown(f"**{t('outlook.movers.stories')}**")
        if stories.empty:
            st.caption(t("outlook.movers.no_stories"))
        else:
            ui.feed_cards(stories)
        if st.button(t("outlook.closer.read", topic=bar["topic"]), icon=":material/feed:", key="movers-feed"):
            filters.set_filter(page="views/feed.py", domain=bar["domain"], sub=bar["subtopic"])
else:
    st.caption(t("outlook.movers.hint"))

# ----------------------------------------------------------------------------- 3. one topic up close
st.subheader(t("outlook.closer.title"))
# Options are raw "domain|subtopic" keys (stable when the language changes); the reader sees the translated name.
labels = {f"{d}|{s}": name_ for d, s, name_ in zip(outlook.domain, outlook.subtopic, outlook.topic, strict=True)}
if st.session_state.get("outlook_topic") not in labels:   # e.g. sent from Trends, but not forecast under this filter
    st.session_state.pop("outlook_topic", None)
choice = st.selectbox(t("outlook.closer.pick"), list(labels), key="outlook_topic", format_func=labels.get)
domain, subtopic = choice.split("|", 1)
picked = labels[choice]
row = outlook[(outlook.domain == domain) & (outlook.subtopic == subtopic)].iloc[0]
series = series_of(domain, subtopic)
if not series.empty:
    st.altair_chart(forecast_chart(series, ui.DOMAIN_COLORS.get(domain, ui.NEUTRAL)), width="stretch")
st.markdown(t("outlook.closer.legend"))
st.markdown(f":{TREND_BADGE.get(row.trend, 'gray')}-badge[{row.trend_label}] "
            + t("outlook.closer.summary", weeks=row.weeks, now=f"{row.recent_share:.1%}", next=f"{row.next_share:.1%}",
                change=f"{row.change_pct:+.1f}%"))
if st.button(t("outlook.closer.read", topic=picked), icon=":material/feed:"):
    filters.set_filter(page="views/feed.py", domain=domain, sub=subtopic)   # raw names: the filters need them

# ----------------------------------------------------------------------------- 4. every topic, then the method
st.subheader(t("outlook.table.title"))
st.dataframe(outlook[["topic", "category", "recent_share", "next_share", "change_pct", "trend_label", "weeks"]],
             hide_index=True, width="stretch", column_config={
                 "topic": st.column_config.TextColumn(t("outlook.table.topic")),
                 "category": st.column_config.TextColumn(t("outlook.table.category")),
                 "recent_share": st.column_config.NumberColumn(t("outlook.table.recent"), format="percent"),
                 "next_share": st.column_config.NumberColumn(t("outlook.table.next"), format="percent"),
                 "change_pct": st.column_config.NumberColumn(t("outlook.table.change"), format="%+.1f"),
                 "trend_label": st.column_config.TextColumn(t("outlook.table.trend")),
                 "weeks": st.column_config.NumberColumn(t("outlook.table.weeks")),
             })
how_it_works()
playground()
