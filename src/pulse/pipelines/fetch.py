"""Download GDELT files (events + gkg) for any 15-minute slot, for the whole world.

Used three times:
  - by the maintainer, to build the committed sample:   python run.py sample
  - by the maintainer, for an edition's own sample:     python run.py sample-focus   (ai_data: on-topic GKG rows only)
  - by students, to pull the latest files:              python run.py build --online 4

The events file is kept byte-for-byte. The gkg file is "slimmed": heavy columns we never use
(GCAM word counts, image lists...) are emptied, so a file shrinks from ~14 MB to ~1 MB.
All 27 columns stay, so the shape is the real one.
"""
from __future__ import annotations

import datetime as dt
import io
import re
import time
import urllib.error
import urllib.request
import zipfile
import zlib
from collections.abc import Callable
from pathlib import Path

from pulse.core import editions
from pulse.core.gdelt import FEEDS, GKG_COLUMNS, GKG_KEEP, file_url

KEEP_IDX = {i for i, c in enumerate(GKG_COLUMNS) if c in GKG_KEEP}
TITLE = re.compile(r"<PAGE_TITLE>.*?</PAGE_TITLE>")


def slim_gkg_line(line: str) -> str:
    """Empty the columns we do not use; from the extras XML keep only the page title; tone keeps its first value."""
    cols = line.split("\t")
    if len(cols) != len(GKG_COLUMNS):
        return line                                       # unexpected shape: keep it as-is, the checks will flag it
    out = [c if i in KEEP_IDX else "" for i, c in enumerate(cols)]
    out[GKG_COLUMNS.index("V15Tone")] = cols[GKG_COLUMNS.index("V15Tone")].split(",")[0]
    title = TITLE.search(cols[GKG_COLUMNS.index("V2ExtrasXML")])
    out[GKG_COLUMNS.index("V2ExtrasXML")] = title.group(0) if title else ""
    return "\t".join(out)


def thin_lines(text: str, feed: str, keep_one_in: int) -> str:
    """Keep a fixed 1-in-N of the rows, the same share for every country, so the sample stays truly global.

    Only used for the committed sample, to keep the repo small.
    "Fixed" = decided by a checksum of the row id, so the same input always gives the same sample.
    `feed` is kept in the signature so callers read the same for both feeds.
    """
    if keep_one_in <= 1:
        return text
    kept = [line for line in text.splitlines() if zlib.crc32(line.split("\t")[0].encode()) % keep_one_in == 0]
    return "\n".join(kept) + "\n"


def focus_line(line: str) -> bool:
    """True for a GKG row about AI, data or related tech: a web article (collection 1) that the focus rules match.

    The same rule as gold.fct_articles.in_focus (editions.matches on the page title, the URL and the themes).
    """
    cols = line.split("\t")
    if len(cols) != len(GKG_COLUMNS) or cols[GKG_COLUMNS.index("V2SourceCollectionIdentifier")] != "1":
        return False
    title = TITLE.search(cols[GKG_COLUMNS.index("V2ExtrasXML")])
    text = title.group(0)[len("<PAGE_TITLE>"):-len("</PAGE_TITLE>")] if title else ""
    return editions.matches(text, cols[GKG_COLUMNS.index("V2DocumentIdentifier")], cols[GKG_COLUMNS.index("V1Themes")])


def download(ts: dt.datetime, feed: str, out_dir: Path, pause_s: float = 1.0, keep_one_in: int = 1,
             keep: Callable[[str], bool] | None = None, tag: str = "") -> Path | None:
    """Fetch one file into out_dir/<feed>/. Returns its path, or None if GDELT has no file for that slot (404).

    keep: optional row filter (e.g. focus_line), applied before writing, so only those rows are stored.
    tag:  added to the file name (20261224010000.focus.gkg.csv.zip), so it never collides with the world sample's file
          of the same slot; silver reads it as the row's origin.
    """
    url = file_url(ts, feed)
    try:
        with urllib.request.urlopen(url, timeout=60) as resp:  # noqa: S310 - fixed https host
            raw = resp.read()
    except urllib.error.HTTPError as err:
        if err.code == 404:
            return None
        raise
    finally:
        time.sleep(pause_s)                               # be polite: one request at a time

    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        inner = zf.namelist()[0]
        text = zf.read(inner).decode("utf-8", errors="replace")
    if feed == "gkg":
        text = "\n".join(slim_gkg_line(line) for line in text.splitlines()) + "\n"
    if keep is not None:
        text = "".join(line + "\n" for line in text.splitlines() if keep(line))
    text = thin_lines(text, feed, keep_one_in)            # 1 = keep everything (online mode)

    folder = out_dir / feed
    folder.mkdir(parents=True, exist_ok=True)
    name = url.rsplit("/", 1)[1]
    if tag:
        stamp, rest = name.split(".", 1)
        name, inner = f"{stamp}.{tag}.{rest}", f"{stamp}.{tag}.{inner.split('.', 1)[1]}"
    out = folder / name
    info = zipfile.ZipInfo(inner, date_time=(ts.year, ts.month, ts.day, ts.hour, ts.minute, 0))
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(info, text)                           # fixed timestamp: same input, same bytes
    return out


def download_slot(ts: dt.datetime, out_dir: Path, keep_one_in: int = 1) -> list[Path]:
    """Both feeds for one 15-minute slot."""
    return [p for feed in FEEDS if (p := download(ts, feed, out_dir, keep_one_in=keep_one_in))]


def build_sample(start: dt.datetime, days: int, step_hours: int, out_dir: Path, keep_one_in: int = 4) -> list[Path]:
    """The committed sample: both feeds, one slot every `step_hours` for `days` days, 1-in-N of the rows everywhere."""
    written = []
    for i in range(int(days * 24 / step_hours)):
        got = download_slot(start + dt.timedelta(hours=step_hours * i), out_dir, keep_one_in)
        written += got
        print("  " + ", ".join(p.name for p in got))
    return written


def build_focus_sample(start: dt.datetime, days: int, out_dir: Path, step_minutes: int = 60) -> list[Path]:
    """An edition's own sample: GKG only, one 15-minute slot every `step_minutes`, only rows that match the focus rules.

    The world sample keeps 1 row in 2 of 4 slots a day: about 3% of it is about AI and data, a few hundred articles.
    Filtering at download time keeps every on-topic row of 24 slots a day and still commits only a few MB.
    Polite: one download at a time, with the 1-second pause of download(); files already present are skipped,
    so an interrupted run can be resumed.
    """
    written = []
    for i in range(int(days * 24 * 60 / step_minutes)):
        ts = start + dt.timedelta(minutes=step_minutes * i)
        if (out_dir / "gkg" / f"{ts:%Y%m%d%H%M%S}.focus.gkg.csv.zip").exists():
            continue
        got = download(ts, "gkg", out_dir, keep=focus_line, tag="focus")
        if got:
            written.append(got)
        print(f"  {ts:%Y-%m-%d %H:%M}: {got.name if got else 'not published'}", flush=True)
    return written
