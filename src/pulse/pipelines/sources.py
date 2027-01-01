"""Domain sources next to GDELT: engineering blogs (RSS/Atom), Hacker News, arXiv, Hugging Face Daily Papers and the
GDELT DOC 2.0 search API. All free, none needs a key. The list lives in 3-semantics/sources.yaml.

    python run.py sources              fetch every kind for the window in sources.yaml -> data/sample_sources/<kind>/<feed>.json
    python run.py sources --days 7     the last 7 days instead
    python run.py sources hn           one kind only

Fetch is a BATCH step on the laptop, never called by the app: polite (one request at a time, a pause after each, a
timeout, a clear User-Agent without personal data), and one failing source never stops the others (a failed fetch keeps
the previous file). Each feed or query becomes one small JSON file: the bronze copy, already reduced to the fields we
may store (title, link, time, outlet, author, tags, a short publisher summary). Like the slimmed GKG files, nothing
else is kept: never the article text. The build loads the files (ingest.ingest_sources) into bronze.source_items.

Five parsers, one item shape (ITEM_FIELDS). They are pure functions on the raw payload, so tests feed them small
fixture files (tests/fixtures/sources/) and never touch the network.
"""
from __future__ import annotations

import datetime as dt
import email.utils
import gzip
import html
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET  # noqa: S405 - feeds are parsed with expat >= 2.4 (entity-expansion limits)
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache, partial
from pathlib import Path
from typing import Any

import yaml

from pulse.core.config import SOURCES_DIR, SOURCES_FILE

KINDS = ("rss", "hn", "arxiv", "hf_papers", "gdelt_doc")     # fetched here; gdelt_gkg rows come from the GDELT zip files
ALL_SOURCES = ("gdelt_gkg", *KINDS)                           # the values of the `source` column
ITEM_FIELDS = ("url", "title", "published", "outlet", "author", "tags", "summary", "score", "comments",
               "discussion_url", "language")
TITLE_MAX = 300
MAX_BYTES = 20_000_000                                        # a feed larger than this is not a feed


class Throttled(Exception):
    """The API asked us to slow down (GDELT DOC answers HTTP 200 with a plain-text message, not JSON)."""


# ----------------------------------------------------------------------------- the config
@lru_cache(maxsize=1)
def load() -> dict[str, Any]:
    with SOURCES_FILE.open(encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def kind(name: str) -> dict[str, Any]:
    return dict(load()["kinds"][name])


def summary_max() -> int:
    return int(load().get("summary_max", 300))


def kind_rows() -> list[tuple[str, str, str, int, str | None, bool]]:
    """ref.sources: (source, label, focus, priority, domain, optional), one row per kind including gdelt_gkg."""
    return [(name, str(k["label"]), str(k["focus"]), int(k["priority"]), k.get("domain"), bool(k.get("optional", False)))
            for name, k in load()["kinds"].items()]


def subtopic_rows() -> list[tuple[str, str, str | None]]:
    """ref.source_subtopics: ('rule', subtopic, regex) rows, then ('default', subtopic, NULL)."""
    sub = load()["subtopics"]
    return [*(("rule", str(r["subtopic"]), str(r["pattern"])) for r in sub["rules"]), ("default", str(sub["default"]), None)]


def window(days: int | None = None, now: dt.datetime | None = None) -> tuple[dt.datetime, dt.datetime]:
    """[start, end) in UTC: the fixed sample window from sources.yaml, or the last `days` days up to now."""
    if days:
        end = (now or dt.datetime.now(dt.UTC).replace(tzinfo=None)).replace(microsecond=0)
        return end - dt.timedelta(days=days), end
    w = load()["window"]
    return (dt.datetime.combine(_as_date(w["start"]), dt.time()), dt.datetime.combine(_as_date(w["end"]), dt.time()))


def _as_date(value: Any) -> dt.date:
    return value if isinstance(value, dt.date) else dt.date.fromisoformat(str(value))


# ----------------------------------------------------------------------------- cleaning (shared by every parser)
_SCRIPT = re.compile(r"<(script|style)\b[^>]*>.*?</\1\s*>", re.IGNORECASE | re.DOTALL)
_TAG = re.compile(r"<[^>]*>")
_SPACE = re.compile(r"\s+")
_TRACKING = re.compile(r"^(utm_|mc_|fbclid$|gclid$|ref_src$)")
_ARXIV_ID = re.compile(r"^\d{4}\.\d{4,5}$")
_VERSION = re.compile(r"v\d+$")


def strip_html(text: Any) -> str:
    """Plain text from a feed field: no tags, no scripts, entities decoded, one space between words.

    Done twice because many feeds escape their HTML (&lt;p&gt;): the first pass decodes it into tags, the second removes them.
    """
    if not isinstance(text, str):
        return ""
    for _ in range(2):
        text = html.unescape(_TAG.sub(" ", _SCRIPT.sub(" ", text)))
    return _SPACE.sub(" ", text).strip()


def shorten(text: str, limit: int) -> str:
    """At most `limit` characters, cut at a word boundary, with an ellipsis when something was cut."""
    if len(text) <= limit:
        return text
    cut = text[:limit - 1]
    if " " in cut[limit // 2:]:
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip(" ,;:.-") + "…"


def canonical_url(url: Any) -> str:
    """The URL used to de-duplicate across sources: http(s) only, lower-case host, no #fragment, no utm_ trackers.

    Anything else (javascript:, mailto:, a relative path) gives '' and the item is dropped.
    """
    if not isinstance(url, str):
        return ""
    parts = urllib.parse.urlsplit(url.strip())
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return ""
    query = [(k, v) for k, v in urllib.parse.parse_qsl(parts.query, keep_blank_values=True) if not _TRACKING.match(k.lower())]
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc.lower(), parts.path or "/", urllib.parse.urlencode(query), ""))


def host(url: str) -> str:
    """'www.databricks.com' -> 'databricks.com': the outlet, written like GDELT's V2SourceCommonName."""
    return urllib.parse.urlsplit(url).netloc.lower().removeprefix("www.")


def to_utc(value: Any) -> str:
    """'YYYY-MM-DD HH:MM:SS' in UTC from RFC 822 (RSS), ISO 8601 (Atom, APIs) or GDELT's 20261230T120000Z; '' if unknown."""
    if not isinstance(value, str) or not value.strip():
        return ""
    text = value.strip()
    stamp: dt.datetime | None = None
    for parse in (lambda s: dt.datetime.strptime(s, "%Y%m%dT%H%M%SZ").replace(tzinfo=dt.UTC),
                  lambda s: dt.datetime.fromisoformat(s.replace("Z", "+00:00")),
                  email.utils.parsedate_to_datetime):
        try:
            stamp = parse(text)
            break
        except (ValueError, TypeError, IndexError):
            continue
    if stamp is None:
        return ""
    if stamp.tzinfo is not None:
        stamp = stamp.astimezone(dt.UTC).replace(tzinfo=None)
    return f"{stamp:%Y-%m-%d %H:%M:%S}"


def make_item(url: Any, title: Any, published: Any, outlet: str = "", author: Any = "", tags: Any = (),
              summary: Any = "", score: Any = None, comments: Any = None, discussion_url: Any = "",
              language: str = "en") -> dict[str, Any] | None:
    """One item in the shape every source shares, or None when it has no usable link, title or time."""
    link, text, when = canonical_url(url), shorten(strip_html(title), TITLE_MAX), to_utc(published)
    if not (link and text and when):
        return None
    labels: list[str] = []
    for tag in tags or ():
        clean = shorten(strip_html(tag), 60)
        if clean and clean not in labels:
            labels.append(clean)
    return {"url": link, "title": text, "published": when, "outlet": outlet or host(link),
            "author": shorten(strip_html(author), 120), "tags": labels[:8],
            "summary": shorten(strip_html(summary), summary_max()),
            "score": _int(score), "comments": _int(comments), "discussion_url": canonical_url(discussion_url),
            "language": language}


def _int(value: Any) -> int | None:
    try:
        return int(value) if value is not None and value != "" else None
    except (TypeError, ValueError):
        return None


# ----------------------------------------------------------------------------- parsers: raw payload -> items
def _local(tag: str) -> str:
    """'{http://www.w3.org/2005/Atom}entry' -> 'entry' (namespaces differ between feeds; the local name does not)."""
    return tag.rsplit("}", 1)[-1]


def _child_text(el: ET.Element, *names: str) -> str:
    for name in names:
        for child in el:
            if _local(child.tag) == name and (child.text or "").strip():
                return child.text or ""
    return ""


def parse_rss(data: bytes, feed: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """RSS 2.0, RSS 1.0 (RDF) and Atom, with the standard library only.

    Kept: title, link, pubDate / published / updated / dc:date, dc:creator or author name, categories, and the SHORT
    description (RSS <description>, Atom <summary>). Never <content:encoded> or Atom <content>: that is the article text.
    """
    root = ET.fromstring(data)  # noqa: S314 - see the import note
    items: list[dict[str, Any]] = []
    atom = _local(root.tag) == "feed"
    for el in root.iter():
        if _local(el.tag) not in ("item", "entry"):
            continue
        if atom or _local(el.tag) == "entry":
            link = next((c.get("href", "") for c in el if _local(c.tag) == "link" and c.get("rel", "alternate") == "alternate"),
                        "")
            authors = [_child_text(c, "name") for c in el if _local(c.tag) == "author"]
            tags = [c.get("term", "") for c in el if _local(c.tag) == "category"]
            summary = _child_text(el, "summary")
            published = _child_text(el, "published", "updated")
        else:
            link = _child_text(el, "link") or next((c.text or "" for c in el if _local(c.tag) == "guid"
                                                    and c.get("isPermaLink", "true") == "true"), "")
            authors = [_child_text(el, "creator", "author")]
            tags = [c.text or "" for c in el if _local(c.tag) in ("category", "subject")]
            summary = _child_text(el, "description")
            published = _child_text(el, "pubDate", "date", "published", "updated")
        made = make_item(link, _child_text(el, "title"), published, author=", ".join(a for a in authors if a),
                         tags=tags, summary=summary)
        if made:
            items.append(made)
    return items


def parse_hn(data: bytes, query: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Algolia HN Search JSON. The link is the story's URL (an Ask HN post has none: its HN page is the link).

    Kept: title, points (score), comments, the HN discussion page. Not kept: the poster's user name and the post text.
    """
    floor = int((query or {}).get("min_points", 0))
    qid = str((query or {}).get("id", ""))
    items: list[dict[str, Any]] = []
    for hit in json.loads(data).get("hits", []):
        points = _int(hit.get("points")) or 0
        if points < floor or not hit.get("objectID"):
            continue
        discussion = f"https://news.ycombinator.com/item?id={hit['objectID']}"
        url = hit.get("url") or discussion
        made = make_item(url, hit.get("title"), hit.get("created_at"), tags=[t for t in ("hn", qid) if t], score=points,
                         comments=hit.get("num_comments"), discussion_url=discussion)
        if made:
            items.append(made)
    return items


def arxiv_url(entry_id: str) -> str:
    """'http://arxiv.org/abs/2612.49013v1' -> 'https://arxiv.org/abs/2612.49013' (no version: one paper, one URL)."""
    paper = entry_id.rstrip("/").rsplit("/abs/", 1)[-1]
    return "https://arxiv.org/abs/" + _VERSION.sub("", paper)


def _authors(names: list[str], keep: int = 3) -> str:
    names = [n for n in names if n]
    return ", ".join(names[:keep]) + (" et al." if len(names) > keep else "")


def parse_arxiv(data: bytes, query: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """arXiv API Atom. Metadata is CC0: title, authors, categories, a snippet of the abstract. Never the PDF."""
    root = ET.fromstring(data)  # noqa: S314 - see the import note
    items: list[dict[str, Any]] = []
    for el in root:
        if _local(el.tag) != "entry":
            continue
        entry_id = _child_text(el, "id")
        if "/abs/" not in entry_id:                       # the API returns an error as an entry without /abs/
            continue
        made = make_item(arxiv_url(entry_id), _child_text(el, "title"), _child_text(el, "published"), outlet="arxiv.org",
                         author=_authors([_child_text(a, "name") for a in el if _local(a.tag) == "author"]),
                         tags=[c.get("term", "") for c in el if _local(c.tag) == "category"],
                         summary=_child_text(el, "summary"))
        if made:
            items.append(made)
    return items


def parse_hf_papers(data: bytes, day: str = "", min_upvotes: int = 0) -> list[dict[str, Any]]:
    """Hugging Face Daily Papers JSON (unofficial endpoint, no documented parameters beyond date and limit).

    The link is the arXiv abstract page, so a paper that arXiv also returned is ONE article (de-duplicated by URL);
    the HF page is the discussion link. Kept: upvotes, comments, ai_keywords as tags, the arXiv abstract snippet.
    Not kept: `ai_summary` (machine-written by HF, not the authors' text).
    """
    items: list[dict[str, Any]] = []
    for entry in json.loads(data):
        paper = entry.get("paper") or {}
        pid, upvotes = str(paper.get("id", "")), _int(paper.get("upvotes")) or 0
        if not pid or upvotes < min_upvotes:
            continue
        page = f"https://huggingface.co/papers/{pid}"
        made = make_item(f"https://arxiv.org/abs/{pid}" if _ARXIV_ID.match(pid) else page,
                         paper.get("title") or entry.get("title"),
                         paper.get("submittedOnDailyAt") or (f"{day}T00:00:00Z" if day else entry.get("publishedAt")),
                         outlet="huggingface.co", author=_authors([a.get("name", "") for a in paper.get("authors") or []]),
                         tags=paper.get("ai_keywords") or [], summary=paper.get("summary") or entry.get("summary"),
                         score=upvotes, comments=entry.get("numComments"), discussion_url=page)
        if made:
            items.append(made)
    return items


def parse_gdelt_doc(data: bytes, query: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """GDELT DOC 2.0 ArtList JSON: url, title, seendate, domain, language, sourcecountry. No summary, no themes.

    When throttled GDELT answers HTTP 200 with a plain-text sentence, not JSON: that becomes Throttled (retry later).
    """
    text = data.decode("utf-8", errors="replace").strip()
    if not text.startswith("{"):
        if "limit" in text.lower() or "too many" in text.lower():
            raise Throttled(text[:160])
        raise ValueError(f"not JSON: {text[:120]!r}")
    qid = str((query or {}).get("id", ""))
    items: list[dict[str, Any]] = []
    for art in json.loads(text, strict=False).get("articles", []):        # strict=False: GDELT sends raw control chars
        lang = str(art.get("language", "")).lower()
        made = make_item(art.get("url"), art.get("title"), art.get("seendate"), outlet=art.get("domain", ""),
                         tags=[t for t in ("gdelt_doc", qid) if t], language={"english": "en"}.get(lang, lang))
        if made:
            items.append(made)
    return items


# ----------------------------------------------------------------------------- the fetch plan: one request per feed or query
@dataclass
class Request:
    kind: str
    feed: str                   # file name without .json: the feed id, query id or day
    name: str                   # what readers see on the card badge (RSS: "Databricks blog")
    url: str
    parse: Callable[[bytes], list[dict[str, Any]]]
    pause_s: float
    retry_waits_s: tuple[float, ...] = field(default_factory=tuple)


def plan(kinds: tuple[str, ...], start: dt.datetime, end: dt.datetime) -> list[Request]:
    """Every request to make, in order. URLs are built from sources.yaml only (no user input)."""
    cfg, out = load(), []
    default_pause = float(cfg.get("pause_s", 1.5))
    q = urllib.parse.urlencode
    for name in kinds:
        k = kind(name)
        pause = float(k.get("pause_s", default_pause))
        label = str(k["label"])
        if name == "rss":
            out += [Request(name, f["id"], f["name"], f["url"], partial(parse_rss, feed=f), pause) for f in k["feeds"]]
        elif name == "hn":
            for item in k["queries"]:
                filters = f"created_at_i>={int(start.replace(tzinfo=dt.UTC).timestamp())}," \
                          f"created_at_i<{int(end.replace(tzinfo=dt.UTC).timestamp())},points>={int(item['min_points'])}"
                url = k["endpoint"] + "?" + q({"query": item["query"], "tags": "story", "numericFilters": filters,
                                               "restrictSearchableAttributes": "title", "typoTolerance": "false",
                                               "queryType": "prefixNone", "hitsPerPage": k["hits_per_page"]})
                out.append(Request(name, item["id"], label, url, partial(parse_hn, query=item), pause))
        elif name == "arxiv":
            span = f"submittedDate:[{start:%Y%m%d%H%M} TO {end - dt.timedelta(minutes=1):%Y%m%d%H%M}]"
            for item in k["queries"]:
                url = k["endpoint"] + "?" + q({"search_query": f"({item['query']}) AND {span}", "start": 0,
                                               "max_results": k["max_results"], "sortBy": "submittedDate",
                                               "sortOrder": "descending"})
                out.append(Request(name, item["id"], label, url, partial(parse_arxiv, query=item), pause))
        elif name == "hf_papers":
            day = start.date()
            while day < end.date() or (day == end.date() and end.time() != dt.time()):
                url = k["endpoint"] + "?" + q({"date": f"{day:%Y-%m-%d}", "limit": k["limit"]})
                out.append(Request(name, f"{day:%Y-%m-%d}", label, url,
                                   partial(parse_hf_papers, day=f"{day:%Y-%m-%d}", min_upvotes=int(k["min_upvotes"])), pause))
                day += dt.timedelta(days=1)
        elif name == "gdelt_doc":
            for item in k["queries"]:
                url = k["endpoint"] + "?" + q({"query": item["query"], "mode": "ArtList", "format": "json",
                                               "maxrecords": k["max_records"], "sort": "DateDesc",
                                               "startdatetime": f"{start:%Y%m%d%H%M%S}", "enddatetime": f"{end:%Y%m%d%H%M%S}"})
                out.append(Request(name, item["id"], label, url, partial(parse_gdelt_doc, query=item), pause,
                                   tuple(float(w) for w in k.get("retry_waits_s", ()))))
        else:
            raise ValueError(f"unknown source kind {name!r}; choose from {KINDS}")
    return out


# ----------------------------------------------------------------------------- fetching and writing bronze files
def http_get(url: str, timeout: float) -> bytes:
    """One polite GET: our User-Agent, a timeout, a size cap. HTTP errors raise (the caller turns them into a status)."""
    req = urllib.request.Request(url, headers={"User-Agent": str(load()["user_agent"]), "Accept": "*/*",
                                               "Accept-Encoding": "gzip"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - URLs come from sources.yaml (https)
            data = bytes(resp.read(MAX_BYTES))
    except urllib.error.HTTPError as err:
        if err.code in (429, 503):                          # "too many requests": wait and retry (fetch())
            raise Throttled(f"HTTP {err.code}") from err
        raise
    # Some servers compress even when not asked (deepmind.google): the gzip magic bytes say so.
    return gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data


def in_window(items: list[dict[str, Any]], start: dt.datetime, end: dt.datetime) -> list[dict[str, Any]]:
    """Items published in [start, end), one per URL, newest first (a stable order: same input, same file)."""
    lo, hi = f"{start:%Y-%m-%d %H:%M:%S}", f"{end:%Y-%m-%d %H:%M:%S}"
    seen: dict[str, dict[str, Any]] = {}
    for item in items:
        if lo <= item["published"] < hi and item["url"] not in seen:
            seen[item["url"]] = item
    return sorted(seen.values(), key=lambda i: (i["published"], i["url"]), reverse=True)


def fetch(req: Request, get: Callable[[str, float], bytes], sleep: Callable[[float], None],
          timeout: float) -> list[dict[str, Any]]:
    """One request with the pause after it; on Throttled, wait and try again (retry_waits_s), then give up."""
    last: Exception | None = None
    for wait in (0.0, *req.retry_waits_s):
        if wait:
            sleep(wait)
        try:
            return req.parse(get(req.url, timeout))
        except Throttled as err:
            last = err
        finally:
            sleep(req.pause_s)
    raise last or RuntimeError("no attempt made")


def write_file(path: Path, req: Request, start: dt.datetime, end: dt.datetime, items: list[dict[str, Any]],
               status: str = "ok", error: str = "") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = {"kind": req.kind, "feed": req.feed, "name": req.name, "request": req.url,
           "fetched_at": f"{dt.datetime.now(dt.UTC):%Y-%m-%dT%H:%M:%SZ}",
           "window": [f"{start:%Y-%m-%d %H:%M:%S}", f"{end:%Y-%m-%d %H:%M:%S}"], "status": status, "error": error,
           "items": items}
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def run(kinds: tuple[str, ...] = KINDS, days: int | None = None, out_dir: Path = SOURCES_DIR,
        get: Callable[[str, float], bytes] = http_get, sleep: Callable[[float], None] = time.sleep,
        log: Callable[[str], None] = print) -> dict[str, dict[str, int]]:
    """Fetch every request of `kinds`, one at a time, and write one bronze file per request. Never raises for a source.

    A failed request keeps the previous file when there is one (so the committed sample never loses data to a bad
    network day); without one it writes an empty file with status "error", which the build's ledger reports.
    """
    start, end = window(days)
    timeout = float(load().get("timeout_s", 30))
    report: dict[str, dict[str, int]] = {}
    for req in plan(kinds, start, end):
        stats = report.setdefault(req.kind, {"requests": 0, "ok": 0, "failed": 0, "items": 0})
        stats["requests"] += 1
        path = out_dir / req.kind / f"{req.feed}.json"
        try:
            items = in_window(fetch(req, get, sleep, timeout), start, end)
        except (OSError, ValueError, KeyError, TypeError, AttributeError, ET.ParseError, Throttled) as err:
            # OSError covers URLError, HTTPError and timeouts; ValueError covers bad JSON
            stats["failed"] += 1
            reason = f"{type(err).__name__}: {err}"[:300]
            if path.exists():
                log(f"  {req.kind}/{req.feed}: FAILED ({reason}); kept the previous file")
            else:
                write_file(path, req, start, end, [], status="error", error=reason)
                log(f"  {req.kind}/{req.feed}: FAILED ({reason})")
            continue
        write_file(path, req, start, end, items)
        stats["ok"] += 1
        stats["items"] += len(items)
        log(f"  {req.kind}/{req.feed}: {len(items)} items")
    return report
