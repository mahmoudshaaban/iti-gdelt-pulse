"""Outlook: which topics will get MORE or LESS of the news in the next weeks? An explainable forecast.

Input : gold.fct_topic_daily (six months of daily shares per domain and subtopic, see 4-pipelines/duckdb/40_trends.sql)
Output: gold.fct_topic_forecast  weekly share per topic: the actual weeks, then 4 forecast weeks with a band
        gold.topic_outlook       one row per topic: recent share, expected share, change, rising / steady / cooling

Method: Holt's damped trend (exponential smoothing), written out below in a dozen lines so students can follow it.
  level  = what the share is now, smoothed      (ALPHA: how fast it follows new weeks)
  trend  = how fast it is changing, smoothed    (BETA:  how fast the slope adapts)
  damped = the slope fades out week by week     (PHI:   no topic grows forever)
  band   = +-1.96 x the typical one-week error, wider for later weeks (a rough 95% range)

What it is NOT: a prediction of real-world events. It forecasts NEWS ATTENTION from news coverage,
on sampled data (4 GDELT slots a day). Treat "rising" as "worth watching", and read the articles.
"""
from __future__ import annotations

import datetime as dt
import math
from typing import Any

ALPHA, BETA, PHI = 0.5, 0.2, 0.9
HORIZON_WEEKS = 4
MIN_WEEKS = 8                  # fewer weeks of history: no forecast for that topic
MIN_DAYS_IN_LAST_WEEK = 3      # a newest week with fewer days is dropped: a partial week would bias the slope
RISING, COOLING = 0.10, -0.10  # +-10% expected change against the last 4 weeks = rising / cooling


def holt(series: list[float], horizon: int = HORIZON_WEEKS) -> tuple[list[float], float]:
    """Damped Holt forecast. Returns (forecast for the next `horizon` steps, std of the one-step errors)."""
    level, trend = series[0], series[1] - series[0]
    errors = []
    for y in series[1:]:
        predicted = level + PHI * trend          # what we expected this week, before seeing it
        errors.append(y - predicted)
        new_level = ALPHA * y + (1 - ALPHA) * predicted
        trend = BETA * (new_level - level) + (1 - BETA) * PHI * trend
        level = new_level
    out, damp = [], 0.0
    for h in range(1, horizon + 1):
        damp += PHI ** h                         # 0.9 + 0.81 + 0.73 ...: the slope counts less each week
        out.append(level + damp * trend)
    sigma = math.sqrt(sum(e * e for e in errors) / len(errors)) if errors else 0.0
    return out, sigma


def weekly_shares(con: Any) -> dict[tuple[str, str], list[tuple[dt.date, float]]]:
    """Share per topic per week (weeks start on Monday): sum(topic articles) / sum(all articles) of that week."""
    rows = con.execute("""
        SELECT domain, subtopic, date_trunc('week', day)::DATE AS week_start,
               SUM(articles) * 1.0 / SUM(day_articles) AS share, COUNT(DISTINCT day) AS days
        FROM gold.fct_topic_daily
        WHERE NOT (domain = 'All' AND subtopic = 'All')
        GROUP BY ALL ORDER BY domain, subtopic, week_start""").fetchall()
    newest = max((r[2] for r in rows), default=None)
    series: dict[tuple[str, str], list[tuple[dt.date, float]]] = {}
    for domain, subtopic, week, share, days in rows:
        if week == newest and days < MIN_DAYS_IN_LAST_WEEK:
            continue
        series.setdefault((domain, subtopic), []).append((week, float(share)))
    return series


def label(change: float) -> str:
    return "rising" if change >= RISING else "cooling" if change <= COOLING else "steady"


def write(con: Any) -> None:
    """Create gold.fct_topic_forecast and gold.topic_outlook (empty when there is not enough history)."""
    con.execute("""CREATE OR REPLACE TABLE gold.fct_topic_forecast (domain VARCHAR, subtopic VARCHAR, week_start DATE,
                   share DOUBLE, lower DOUBLE, upper DOUBLE, kind VARCHAR)""")
    con.execute("""CREATE OR REPLACE TABLE gold.topic_outlook (domain VARCHAR, subtopic VARCHAR, weeks INTEGER,
                   recent_share DOUBLE, next_share DOUBLE, change_pct DOUBLE, trend VARCHAR, method VARCHAR)""")
    week_rows, outlook_rows = [], []
    for (domain, subtopic), points in weekly_shares(con).items():
        if len(points) < MIN_WEEKS:
            continue
        values = [share for _, share in points]
        forecast, sigma = holt(values)
        last_week = points[-1][0]
        week_rows += [(domain, subtopic, week, share, share, share, "actual") for week, share in points]
        for h, f in enumerate(forecast, start=1):
            band = 1.96 * sigma * math.sqrt(h)
            week_rows.append((domain, subtopic, last_week + dt.timedelta(weeks=h),
                              min(max(f, 0.0), 1.0), max(f - band, 0.0), min(f + band, 1.0), "forecast"))
        recent = sum(values[-4:]) / len(values[-4:])
        expected = min(max(sum(forecast) / len(forecast), 0.0), 1.0)
        change = (expected - recent) / recent if recent > 0 else 0.0
        outlook_rows.append((domain, subtopic, len(points), recent, expected, round(change * 100, 1), label(change),
                             f"Holt damped trend (alpha={ALPHA}, beta={BETA}, phi={PHI})"))
    if week_rows:
        con.executemany("INSERT INTO gold.fct_topic_forecast VALUES (?, ?, ?, ?, ?, ?, ?)", week_rows)
    if outlook_rows:
        con.executemany("INSERT INTO gold.topic_outlook VALUES (?, ?, ?, ?, ?, ?, ?, ?)", outlook_rows)
