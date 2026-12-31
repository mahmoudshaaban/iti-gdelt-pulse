"""Download GDELT files (events + gkg) for any 15-minute slot, for the whole world.

Used twice:
  - by the maintainer, to build the committed sample:   python run.py sample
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
from pathlib import Path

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


def download(ts: dt.datetime, feed: str, out_dir: Path, pause_s: float = 1.0, keep_one_in: int = 1) -> Path | None:
    """Fetch one file into out_dir/<feed>/. Returns its path, or None if GDELT has no file for that slot (404)."""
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
    text = thin_lines(text, feed, keep_one_in)            # 1 = keep everything (online mode)

    folder = out_dir / feed
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / url.rsplit("/", 1)[1]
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
