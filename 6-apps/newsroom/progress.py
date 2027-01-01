"""Learning progress across the whole Academy: one checkbox per part the learner reads, one percentage for the roadmap.

How the progress is computed (read top to bottom):

1. THE CATALOGUE (all_items). Everything a learner can tick is one Item, read from the ENGLISH locale files, so the
   catalogue is the same in every language:
       concept  s:<page>.<section>                   one Academy section (learning.concept)              weight 3
       link     l:<page>.<section>.<level>.<n>       one "learn more" resource (course, repo, article)   weight 1
       lab      x:<page>.<n>                         one exercise or lab                                 weight 2
       stage    r:<stage>                            one of the nine roadmap stages                      weight 3
       chapter  b:<book>.<chapter>                   one chapter of the two books (books.yaml)           weight 2
   Why weights? Reading a whole concept or doing a lab is more work than opening one link, so it counts more.

2. THE PERCENTAGE (share). Sum of the weights of the ticked items / sum of the weights of all items, times 100.
   The same formula works for one page, one skill area, one stage or the whole Academy: only the item list changes.

3. WHERE THE TICKS LIVE (done). A set of item ids in st.session_state["progress"], mirrored in the URL as ONE short
   parameter, ?p=..., so a reload or a shared link keeps the progress. Nothing is sent to a server.
   The parameter is a bitmask: bit i is 1 when the i-th item of order() is ticked, written as bytes, then base64url.
   350 items fit in about 60 characters.

4. A STABLE BIT ORDER (order). If bit positions moved every time an author adds a section, old links would tick the
   wrong items. So the order is frozen in progress_ids.txt (one id per line). New items that are not in the file yet
   are appended at the end, sorted. To pin them, run `python progress.py` (it appends them to the file). Ids that
   disappear keep their line, so the items after them keep their bit.
"""
from __future__ import annotations

import base64
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import streamlit as st

import i18n
from i18n import t

HERE = Path(__file__).resolve().parent
ORDER_FILE = HERE / "progress_ids.txt"

WEIGHTS = {"concept": 3, "stage": 3, "lab": 2, "chapter": 2, "link": 1}
KINDS = ("concept", "link", "lab", "stage", "chapter")
LEVELS = ("beginner", "intermediate", "advanced")

# The Academy pages that hold items, in menu order (the heat strip on the roadmap follows this order).
PAGES = ("academy_start", "academy_roadmap", "academy_demos", "academy_foundations", "academy_ontology",
         "academy_contracts", "academy_agents", "academy_harness", "academy_specs", "academy_quiz")
# Skill area of each page, and of each roadmap stage and book (the radar on the roadmap page).
AREAS = ("overview", "data_engineering", "semantics", "contracts", "ai_engineering", "agents", "safety", "specs",
         "practice")
PAGE_AREA = {"academy_start": "overview", "academy_foundations": "data_engineering", "academy_ontology": "semantics",
             "academy_contracts": "contracts", "academy_agents": "agents", "academy_harness": "safety",
             "academy_specs": "specs", "academy_quiz": "practice", "academy_roadmap": "overview",
             "academy_demos": "practice"}
STAGE_AREA = {"foundations": "data_engineering", "pipelines": "data_engineering", "trust": "contracts",
              "meaning": "semantics", "platform": "data_engineering", "ai_analytics": "ai_engineering",
              "agents": "agents", "operate": "safety", "specs": "specs"}
BOOK_AREA = {"aieng": "ai_engineering", "fode": "data_engineering"}

KEY, SEEN_KEY = "progress", "_progress_milestones"      # session keys: the ticked ids, the milestones celebrated
MILESTONES = (25, 50, 75, 100)


@dataclass(frozen=True)
class Item:
    """One thing a learner can tick. `section` is the anchor on its page ('' when there is none)."""
    id: str
    kind: str
    page: str
    section: str
    area: str

    @property
    def weight(self) -> int:
        return WEIGHTS[self.kind]


# ----------------------------------------------------------------------------- 1. the catalogue
def english(namespace: str) -> dict[str, Any]:
    """A locale file in English (the catalogue never depends on the reader's language)."""
    return i18n._namespace(i18n.DEFAULT, namespace)   # noqa: SLF001 - the cached, mtime-aware loader of i18n


def _page_items(page: str) -> list[Item]:
    """The sections, links and exercises of one Academy page."""
    data, area, items = english(page), PAGE_AREA.get(page, "overview"), []
    for sid, section in (data.get("sections") or {}).items():
        items.append(Item(f"s:{page}.{sid}", "concept", page, sid, area))
        for level in LEVELS:
            for n, link in enumerate((section.get(level) or {}).get("links") or []):
                if str(link.get("url", "")).startswith("https://"):      # the same rule as learning._links
                    items.append(Item(f"l:{page}.{sid}.{level}.{n}", "link", page, sid, area))
    exercises = data.get("exercises")
    if isinstance(exercises, dict):                                       # exercises: {title, items: [...]}
        for n, _ in enumerate(exercises.get("items") or []):
            items.append(Item(f"x:{page}.{n}", "lab", page, "exercises", area))
    if isinstance(data.get("exercise"), dict):                            # one interactive exercise (specs page)
        items.append(Item(f"x:{page}.0", "lab", page, "exercise", area))
    return items


@lru_cache(maxsize=8)
def _catalogue(stamp: tuple[float, ...]) -> tuple[Item, ...]:
    """The catalogue for one state of the locale files (stamp = their modification times), sorted by id."""
    items = [item for page in PAGES for item in _page_items(page)]
    items += [Item(f"r:{sid}", "stage", "academy_roadmap", "selfcheck", STAGE_AREA.get(sid, "overview"))
              for sid in english("academy_roadmap").get("stages") or {}]
    for book, data in (english("books").get("books") or {}).items():
        items += [Item(f"b:{book}.{ch}", "chapter", "academy_roadmap", "books", BOOK_AREA.get(book, "overview"))
                  for ch in data.get("chapters") or {}]
    return tuple(sorted(items, key=lambda item: item.id))


def all_items() -> list[Item]:
    """Every item of the Academy, sorted by id: stable for the same locale files."""
    stamp = tuple((i18n.LOCALES / "en" / f"{ns}.yaml").stat().st_mtime
                  for ns in (*PAGES, "books") if (i18n.LOCALES / "en" / f"{ns}.yaml").exists())
    return list(_catalogue(stamp))


def by_id() -> dict[str, Item]:
    return {item.id: item for item in all_items()}


# ----------------------------------------------------------------------------- 4. a stable bit order
def frozen_ids() -> list[str]:
    """The pinned order from progress_ids.txt (blank lines and # comments skipped)."""
    if not ORDER_FILE.exists():
        return []
    lines = ORDER_FILE.read_text(encoding="utf-8").splitlines()
    return [line.strip() for line in lines if line.strip() and not line.startswith("#")]


def order() -> list[str]:
    """Bit order: the pinned ids first (removed ones keep their slot), then new ids, sorted."""
    pinned = frozen_ids()
    known = set(pinned)
    return pinned + [item.id for item in all_items() if item.id not in known]


def encode(ids: set[str]) -> str:
    """Ticked ids -> a short URL-safe text: a bitmask over order(), little-endian bytes, base64url without '='."""
    position = {item_id: i for i, item_id in enumerate(order())}
    mask = 0
    for item_id in ids:
        if item_id in position:
            mask |= 1 << position[item_id]
    raw = mask.to_bytes((mask.bit_length() + 7) // 8, "little")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def decode(text: str) -> set[str]:
    """The reverse of encode(). A damaged parameter gives an empty set, never an error."""
    try:
        raw = base64.b64decode(text + "=" * (-len(text) % 4), altchars=b"-_", validate=True)   # strict: A-Z a-z 0-9 - _
        mask = int.from_bytes(raw, "little")
    except (ValueError, TypeError):
        return set()
    current = by_id()
    return {item_id for i, item_id in enumerate(order()) if mask >> i & 1 and item_id in current}


# ----------------------------------------------------------------------------- 3. the ticks of this reader
def done() -> set[str]:
    """The ticked item ids. First call of a session: read them from ?p= (a reload or a shared link)."""
    if KEY not in st.session_state:
        st.session_state[KEY] = decode(str(st.query_params.get("p", "")))
        st.session_state[SEEN_KEY] = set(_reached(percent()))          # no fireworks for what was already done
    return st.session_state[KEY]


def sync_url() -> None:
    """Write the ticks back into the URL (Streamlit empties the URL on a page change, like lang and level)."""
    code = encode(done())
    if code:
        st.query_params["p"] = code
    elif "p" in st.query_params:
        del st.query_params["p"]


def url_param() -> dict[str, str]:
    """{'p': ...} for links to other pages, or {} when nothing is ticked."""
    code = encode(done())
    return {"p": code} if code else {}


def set_done(item_id: str, value: bool) -> None:
    """Tick or untick one item."""
    ticked = done()
    if value:
        ticked.add(item_id)
    else:
        ticked.discard(item_id)
    sync_url()


def reset() -> None:
    """Forget every tick and every milestone (the roadmap's reset button)."""
    st.session_state[KEY] = set()
    st.session_state[SEEN_KEY] = set()
    sync_url()


def _on_tick(widget_key: str, item_id: str) -> None:
    set_done(item_id, bool(st.session_state.get(widget_key)))


def checkbox(item_id: str, label: str, where: str = "", label_visibility: Literal["visible", "collapsed"] = "visible",
             help: str | None = None) -> None:
    """A checkbox bound to one item. `where` keeps keys unique when the same item has a box in two places."""
    key = f"_pg_{where}{item_id}"
    st.session_state[key] = item_id in done()          # every box of this item shows the same state
    st.checkbox(label, key=key, on_change=_on_tick, args=(key, item_id), label_visibility=label_visibility,
                help=help)


# ----------------------------------------------------------------------------- 2. the percentage
def share(items: list[Item]) -> float:
    """Weighted share (0-100) of these items that is ticked."""
    total = sum(item.weight for item in items)
    ticked = done()
    return 100 * sum(item.weight for item in items if item.id in ticked) / total if total else 0.0


def percent() -> int:
    """The whole roadmap, rounded down (100% only when everything is ticked)."""
    return int(share(all_items()))


def page_items(page: str) -> list[Item]:
    return [item for item in all_items() if item.page == page]


def section_items(page: str, section: str) -> list[Item]:
    """A section's concept and its links (what makes a section 'complete')."""
    return [item for item in all_items() if item.page == page and item.section == section
            and item.kind in ("concept", "link")]


def counts(items: list[Item]) -> tuple[int, int]:
    """(ticked, total) items, unweighted, for 'x / y items'."""
    ticked = done()
    return sum(item.id in ticked for item in items), len(items)


def link_id(page: str, section: str, level: str, n: int) -> str:
    return f"l:{page}.{section}.{level}.{n}"


def label(item: Item) -> str:
    """The item's title in the reader's language."""
    kind, rest = item.kind, item.id[2:]
    if kind == "concept":
        return t(f"{item.page}.sections.{item.section}.title")
    if kind == "link":
        _, level, n = rest.rsplit(".", 2)
        links = (i18n.tl_dict(f"{item.page}.sections.{item.section}").get(level) or {}).get("links") or []
        return str(links[int(n)].get("title", "")) if int(n) < len(links) else item.id
    if kind == "lab":
        n = int(rest.rsplit(".", 1)[1])
        entries = i18n.tl(f"{item.page}.exercises.items")
        if n < len(entries):
            return str(entries[n].get("title", item.id))
        return t(f"{item.page}.exercise.title")
    if kind == "stage":
        return t(f"academy_roadmap.stages.{rest}.title")
    book, chapter = rest.split(".", 1)
    return t(f"books.books.{book}.chapters.{chapter}.title")


# ----------------------------------------------------------------------------- indicators
def text_style() -> dict[str, Any]:
    """Theme text colour and a real font list for ECharts. A canvas cannot draw the CSS value "inherit" (the
    default in charts.base), so it falls back to 10 px text and ignores every fontSize; a named font list works."""
    import prefs

    return {"color": "#E6E6E6" if prefs.is_dark() else "#262730", "fontFamily": prefs.FONT_STACK}


def gauge(value: float, title: str = "", big: bool = False) -> dict[str, Any]:
    """An ECharts ring gauge: the ring fills from red (ITI) to green as the share grows."""
    import charts  # imported here: the ECharts component loads only inside a running app, not in tests or freeze()
    track = "rgba(138,143,152,0.22)"
    text = text_style()["color"]                                # ECharts' default grey is unreadable in dark mode
    width = 22 if big else 12
    return charts.base(textStyle=text_style(), series=[{
        "type": "gauge", "startAngle": 220, "endAngle": -40, "min": 0, "max": 100, "radius": "92%",
        "progress": {"show": True, "width": width, "roundCap": True, "itemStyle": {"color": {
            "type": "linear", "x": 0, "y": 0, "x2": 1, "y2": 0,
            "colorStops": [{"offset": 0, "color": charts.ITI_RED}, {"offset": 0.5, "color": "#E08A00"},
                           {"offset": 1, "color": charts.TONE["positive"]}]}}},
        "axisLine": {"roundCap": True, "lineStyle": {"width": width, "color": [[1, track]]}},
        "axisTick": {"show": False}, "splitLine": {"show": False}, "axisLabel": {"show": False},
        "pointer": {"show": False}, "anchor": {"show": False},
        "title": {"show": bool(title), "offsetCenter": [0, "38%"], "fontSize": 14 if big else 11, "color": text},
        "detail": {"valueAnimation": True, "offsetCenter": [0, "-4%"], "fontSize": 44 if big else 24,
                   "fontWeight": "bold", "formatter": "{value}%", "color": text},
        "data": [{"value": round(value), "name": title}],
    }])


def sidebar() -> None:
    """The overall gauge and 'x / y items' in the sidebar of every Academy page (under the level picker)."""
    import charts  # see gauge()

    items = all_items()
    ticked, total = counts(items)
    with st.sidebar:
        st.markdown(f"**{t('learning.progress.sidebar_title')}**")
        charts.show(gauge(share(items)), key="_pg_side_gauge", height=150, clickable=False)
        st.caption(t("learning.progress.items", n=ticked, total=total))
    celebrate()


def page_bar(page: str) -> None:
    """A slim bar at the top of an Academy page: how much of THIS page is ticked."""
    items = page_items(page)
    if not items:
        return
    ticked, total = counts(items)
    st.progress(min(share(items) / 100, 1.0), text=t("learning.progress.this_page", pct=round(share(items)), n=ticked,
                                                     total=total))


def _reached(pct: float) -> list[int]:
    return [m for m in MILESTONES if pct >= m]


def celebrate() -> None:
    """A toast at 25, 50 and 75%, balloons at 100%: once each per session."""
    done()                                               # make sure the session is initialised
    seen: set[int] = st.session_state.setdefault(SEEN_KEY, set())
    for milestone in _reached(percent()):
        if milestone in seen:
            continue
        seen.add(milestone)
        st.toast(t(f"learning.progress.milestone_{milestone}"), icon=":material/celebration:")
        if milestone == 100:
            st.balloons()


# ----------------------------------------------------------------------------- pin the bit order
def freeze() -> int:
    """Append the ids that are not pinned yet to progress_ids.txt. Returns how many were added."""
    pinned = frozen_ids()
    new = order()[len(pinned):]
    if new or not ORDER_FILE.exists():
        header = "" if ORDER_FILE.exists() else ("# Bit order of the ?p= progress parameter (progress.py). Append only:\n"
                                                 "# never reorder or delete lines, or old progress links tick the wrong items.\n")
        with ORDER_FILE.open("a", encoding="utf-8") as fh:
            fh.write(header + "".join(f"{item_id}\n" for item_id in new))
    return len(new)


if __name__ == "__main__":                               # python progress.py  ->  pin new items at the end
    print(f"{freeze()} new item(s) pinned in {ORDER_FILE.name}")
