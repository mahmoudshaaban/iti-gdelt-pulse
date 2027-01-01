"""Six months of history, made small: daily topic and country counts for the Trends and Outlook pages.

    python run.py history            (maintainers only: downloads ~500 MB from GDELT once, writes ~1 MB of CSV)

Why not commit six months of raw files? Even one slot a day is 180 GKG files, about 500 MB. The trend pages only need counts:
"on 2026-09-14, 812 of 5,402 sampled articles were about Economy / Prices & inflation". So we:

  1. download 1 GDELT slot per day (12:00 UTC; the sample has 4, shares make them comparable)
     into data/history/raw/ (git-ignored, resumable: a file already there is not downloaded again)
  2. run them through THE SAME pipeline as the demo (ingest -> silver -> gold), one week at a time,
     in a throw-away DuckDB file, so history is classified by the same domains.yaml rules
  3. keep only the daily counts the pipeline wrote (silver.topic_daily_live, silver.country_daily_live)
     in data/history/topic_daily.csv and data/history/country_daily.csv.gz (committed)

The build loads those files into silver.*_history and gold.fct_topic_daily joins history and live data.
Trends use SHARES (topic articles / all articles that day), so a day with more files is not "busier".
The raw files are "slimmed" on download (unused columns emptied, see fetch.py), so data/history/raw/ stays near 200 MB.

If you change the domain rules in 3-semantics/domains.yaml, run this again: history keeps the rules it was made with.
"""
from __future__ import annotations

import csv
import datetime as dt
import gzip
import http.client
import io
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import duckdb

from pulse.core.config import HISTORY_DIR, HISTORY_RAW
from pulse.pipelines.fetch import download

SLOT_HOURS = (12,)            # 1 slot a day (12:00 UTC): a weekly share then rests on 7 slots, about 10,000 articles
WORKERS = 3                   # parallel downloads; GDELT serves files from a CDN, 3 at a time is still polite
TOPIC_FILE = HISTORY_DIR / "topic_daily.csv"
COUNTRY_FILE = HISTORY_DIR / "country_daily.csv.gz"
TOPIC_COLUMNS = ["day", "domain", "subtopic", "articles"]
COUNTRY_COLUMNS = ["day", "country_fips", "domain", "articles"]


def days_between(first: dt.date, last: dt.date) -> list[dt.date]:
    return [first + dt.timedelta(days=i) for i in range((last - first).days + 1)]


def _one(ts: dt.datetime, raw_dir: Path, tries: int = 3) -> Path | None:
    """One slot, reused if already on disk. Network errors are retried, then the slot is skipped (shares still work)."""
    target = raw_dir / "gkg" / f"{ts:%Y%m%d%H%M%S}.gkg.csv.zip"
    if target.exists():
        return target
    for attempt in range(tries):
        try:
            return download(ts, "gkg", raw_dir, pause_s=0.3)
        except (OSError, http.client.HTTPException):    # timeouts, resets, a file cut off halfway: wait, try again
            time.sleep(5 * (attempt + 1))
    print(f"  skipped {ts:%Y-%m-%d %H:%M} after {tries} tries")
    return None


def download_days(days: list[dt.date], raw_dir: Path = HISTORY_RAW) -> list[Path]:
    """GKG files (the article feed) for SLOT_HOURS of every day. Already-downloaded files are reused."""
    slots = [dt.datetime(d.year, d.month, d.day, h) for d in days for h in SLOT_HOURS]
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        paths = list(pool.map(lambda ts: _one(ts, raw_dir), slots))
    got = [p for p in paths if p]
    print(f"  {len(got)} of {len(slots)} slots downloaded")
    return got


def aggregate_week(files: list[Path]) -> tuple[list[tuple], list[tuple]]:
    """Build a throw-away warehouse from one week of files and return its daily counts."""
    from pulse.pipelines.build import build  # local import: build imports this module's file paths

    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "history.duckdb"
        build(db_path=db, files=files, with_history=False, sources_dir=db.parent / "no-sources")  # GDELT only
        con = duckdb.connect(str(db), read_only=True)
        try:
            topics = con.execute(f"SELECT {', '.join(TOPIC_COLUMNS)} FROM silver.topic_daily_live ORDER BY ALL").fetchall()
            countries = con.execute(f"SELECT {', '.join(COUNTRY_COLUMNS)} FROM silver.country_daily_live ORDER BY ALL").fetchall()
        finally:
            con.close()
    return topics, countries


def make_history(first: dt.date, last: dt.date) -> dict[str, int]:
    """Download, aggregate week by week, and write the two committed CSV files."""
    days = days_between(first, last)
    files = download_days(days)
    topics: list[tuple] = []
    countries: list[tuple] = []
    for i in range(0, len(days), 7):
        week = {f"{d:%Y%m%d}" for d in days[i:i + 7]}
        batch = [p for p in files if p.name[:8] in week]
        if not batch:
            continue
        t, c = aggregate_week(batch)
        topics += t
        countries += c
        print(f"  week of {days[i]}: {len(batch)} files, {len(t)} topic rows")
    HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    with TOPIC_FILE.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(TOPIC_COLUMNS)
        w.writerows(topics)
    with gzip.GzipFile(COUNTRY_FILE, "wb", mtime=0) as raw, io.TextIOWrapper(raw, encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)                                # mtime=0: the same counts always give the same bytes
        w.writerow(COUNTRY_COLUMNS)
        w.writerows(countries)
    return {"days": len(days), "files": len(files), "topic_rows": len(topics), "country_rows": len(countries)}
