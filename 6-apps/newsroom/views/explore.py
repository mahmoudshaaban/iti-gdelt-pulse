"""Explore the news: drill down from categories to single stories, navigate by tags, and follow related stories.

Three linked views, all on the same filtered articles (the filter bar above, plus an optional tag):

  1. Treemap     category -> subcategory -> country -> story. Box size = articles, colour = average tone.
                 Hover a box for its count, share, tone and top headline. Click a box to drill down into it
                 (and open its details below); the breadcrumb above the chart drills back up.
  2. Tags        the people, organisations and GKG themes most present in the selection, as a bubble cloud
                 (size = articles, colour = kind) and as ranked chips with their trend (▲/▼). Clicking one sets the
                 tag filter: this page AND the Latest news feed then show only stories with that tag.
  3. Drill-through   the details of the clicked box or story: numbers, a 7-day sparkline, top stories (with links),
                 outlets. For a story: the related stories, i.e. the ones that share people, organisations or themes.

Data: gold.fct_articles (+ bridge_article_subtopic for the subcategory, dim_country for names) and silver.article_themes
for themes. Every query starts from filters.articles(), so the filter bar and the tag apply everywhere on the page.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import json
import math
from typing import Any

import pandas as pd
import streamlit as st

import charts
import filters
import graph
import i18n
import queries
import ui
from i18n import t

NS = "explore"
LEVELS = ["domain", "sub", "country", "story"]           # the drill-down path, top to bottom
FIRST, SECOND = 14, 6                                     # boxes per level: the level you look at, and the one inside it
TAG_COLORS = {"person": charts.PALETTE[1], "org": charts.PALETTE[3], "theme": charts.PALETTE[4]}


def tk(key: str, **values: Any) -> str:
    """Shortcut: tk("details.stories") reads explore.details.stories in the reader's language."""
    return t(f"{NS}.{key}", **values)


# ============================================================================= colour and names
def tone_hex(tone: float | None) -> str:
    """Continuous tone colour: red (negative) -> grey (neutral) -> green (positive), clamped at ±5."""
    if tone is None or pd.isna(tone):
        return charts.TONE["neutral"]
    x = max(-1.0, min(1.0, tone / 5))
    a, b = (charts.TONE["neutral"], charts.TONE["negative"]) if x < 0 else (charts.TONE["neutral"], charts.TONE["positive"])
    rgb = [round(int(a[i:i + 2], 16) * (1 - abs(x)) + int(b[i:i + 2], 16) * abs(x)) for i in (1, 3, 5)]
    return "#" + "".join(f"{c:02x}" for c in rgb)


def level_label(level: str, value: str, row: Any = None, short: bool = True) -> str:
    """What a reader sees for one box: a translated category / subcategory / country, or the headline of a story."""
    if level == "domain":
        return ui.domain_label(value)
    if level == "sub":
        return i18n.name("subtopic", value) if value else tk("no_sub")
    if level == "country":
        return ui.country_label(value, getattr(row, "country_name", "")) if value else tk("no_country")
    title = ui.clean_title(getattr(row, "title", ""), getattr(row, "url", ""))
    return title if len(title) <= 70 or not short else title[:68] + "…"


def trend_text(recent: int, before: int) -> str:
    """'▲ 35%' / '▼ 20%' / '▬' (steady, under 10%) / '▲ new': second half of the time window vs the first half."""
    if before < 5:                                       # (almost) absent in the first half: a % would be meaningless
        return "▲ " + tk("tags.new") if recent >= 5 else "▬"
    change = (recent - before) / before * 100
    return "▬" if abs(change) < 10 else f"{'▲' if change > 0 else '▼'} {abs(change):.0f}%"


# ============================================================================= data (aggregated in SQL, cached)
# One row per article with its place in the hierarchy. Every query on this page adds its own SELECT after it.
# The subcategory is the article's strongest subtopic within its primary category (most matching themes).
BASE = """
    , base AS (
        SELECT fa.article_id, fa.published_at, fa.title, fa.url, fa.source_name, fa.tone, fa.persons, fa.organizations,
               coalesce(fa.primary_domain, 'Unclassified') AS domain,
               coalesce((SELECT b.subtopic FROM gold.bridge_article_subtopic b
                         WHERE b.article_id = fa.article_id AND b.domain = fa.primary_domain
                         ORDER BY b.theme_hits DESC, b.subtopic LIMIT 1), '') AS sub,
               coalesce(fa.primary_country_fips, '') AS country,
               lower(trim(coalesce(fa.title, fa.url))) AS story
        FROM fa)
"""


def story_rows(f: filters.Filters) -> pd.DataFrame:
    """One row per (category, subcategory, country, story) with its articles, outlets, tone and newest headline."""
    return filters.articles(f, BASE + """
        SELECT b.domain, b.sub, b.country, any_value(c.country_name) AS country_name, b.story,
               COUNT(*) AS n, AVG(b.tone) AS tone, COUNT(DISTINCT b.source_name) AS outlets,
               arg_max(b.title, b.published_at) AS title, arg_max(b.url, b.published_at) AS url
        FROM base b LEFT JOIN gold.dim_country c ON c.country_fips = b.country
        GROUP BY b.domain, b.sub, b.country, b.story""")


def where_sel(sel: dict[str, str]) -> tuple[str, list[str]]:
    """SQL condition on `base` for a clicked box: the path values it fixes (only fixed column names reach the SQL)."""
    keys = [k for k in LEVELS if k in sel]
    return " AND ".join(f"b.{k} = ?" for k in keys) or "TRUE", [sel[k] for k in keys]


def tag_stats(f: filters.Filters, mid: dt.datetime) -> pd.DataFrame:
    """Top people, organisations and curated themes in the selection, with articles before and after `mid`."""
    return filters.articles(f, f"""
        , tags AS (
            SELECT 'person' AS kind, unnest(string_split(fa.persons, ';')) AS value, fa.article_id, fa.published_at, fa.tone
            FROM fa WHERE coalesce(fa.persons, '') <> ''
            UNION ALL
            SELECT 'org', unnest(string_split(fa.organizations, ';')), fa.article_id, fa.published_at, fa.tone
            FROM fa WHERE coalesce(fa.organizations, '') <> ''
            UNION ALL
            SELECT 'theme', t.theme, fa.article_id, fa.published_at, fa.tone
            FROM fa JOIN silver.article_themes t USING (article_id)
            WHERE t.theme IN ({filters.CURATED_THEMES})),
        counted AS (
            SELECT kind, value, COUNT(DISTINCT article_id) AS n, AVG(tone) AS tone,
                   COUNT(DISTINCT article_id) FILTER (WHERE published_at >= ?) AS recent,
                   COUNT(DISTINCT article_id) FILTER (WHERE published_at < ?) AS before
            FROM tags WHERE value <> '' GROUP BY kind, value)
        SELECT * FROM counted QUALIFY ROW_NUMBER() OVER (PARTITION BY kind ORDER BY n DESC, value) <= 12
        ORDER BY kind, n DESC""", extra=(mid, mid))


def daily(f: filters.Filters, sel: dict[str, str]) -> pd.DataFrame:
    """Articles per day for a box or story over the last 7 days of data (whatever the time window)."""
    latest = queries.latest_time()
    week = dataclasses.replace(f, since=latest - dt.timedelta(days=7) if latest else None)
    cond, params = where_sel(sel)
    return filters.articles(week, BASE + f"SELECT date_trunc('day', b.published_at) AS day, COUNT(*) AS n FROM base b "
                                         f"WHERE {cond} GROUP BY 1 ORDER BY 1", extra=tuple(params))


def top_stories(f: filters.Filters, sel: dict[str, str], limit: int = 8) -> pd.DataFrame:
    """The biggest stories of a box (most outlets first), in the columns ui.feed_cards() reads."""
    cond, params = where_sel(sel)
    return filters.articles(f, BASE + f"""
        , picked AS (SELECT b.*, COUNT(DISTINCT b.source_name) OVER (PARTITION BY b.story) AS outlets,
                            ROW_NUMBER() OVER (PARTITION BY b.story ORDER BY b.published_at DESC, b.article_id) AS rn
                     FROM base b WHERE {cond})
        SELECT p.article_id, p.published_at, p.title, p.url, p.source_name, p.domain AS primary_domain, p.tone, p.outlets,
               c.country_name, p.country AS country_fips, nullif(p.sub, '') AS subtopics
        FROM picked p LEFT JOIN gold.dim_country c ON c.country_fips = p.country
        WHERE p.rn = 1 ORDER BY p.outlets DESC, p.published_at DESC LIMIT ?""", extra=(*params, limit))


def outlets(f: filters.Filters, sel: dict[str, str]) -> pd.DataFrame:
    """The outlets that carry the box's stories most, with their article counts and tone."""
    cond, params = where_sel(sel)
    return filters.articles(f, BASE + f"SELECT b.source_name AS outlet, COUNT(*) AS n, AVG(b.tone) AS tone FROM base b "
                                      f"WHERE {cond} AND b.source_name IS NOT NULL GROUP BY 1 ORDER BY n DESC, 1 LIMIT 8",
                            extra=tuple(params))


def related(f: filters.Filters, story: str) -> pd.DataFrame:
    """Stories that share people, organisations or curated themes with `story`, best first.

    Score: a shared person or organisation counts 3, a shared theme 1 (a theme such as LEADER is shared by thousands
    of stories, a name by few, so a name says more about "the same story").
    """
    return filters.articles(f, BASE + f"""
        , mine AS (SELECT article_id, persons, organizations FROM base WHERE story = ?),
        my_tags AS (
            SELECT DISTINCT 'person' AS kind, unnest(string_split(persons, ';')) AS value FROM mine
            UNION SELECT DISTINCT 'org', unnest(string_split(organizations, ';')) FROM mine
            UNION SELECT DISTINCT 'theme', theme FROM silver.article_themes
                  WHERE article_id IN (SELECT article_id FROM mine) AND theme IN ({filters.CURATED_THEMES})),
        other_tags AS (
            SELECT b.story, 'person' AS kind, unnest(string_split(b.persons, ';')) AS value FROM base b WHERE b.story <> ?
            UNION SELECT b.story, 'org', unnest(string_split(b.organizations, ';')) FROM base b WHERE b.story <> ?
            UNION SELECT b.story, 'theme', t.theme FROM base b JOIN silver.article_themes t USING (article_id)
                  WHERE b.story <> ? AND t.theme IN (SELECT value FROM my_tags WHERE kind = 'theme')),
        shared AS (
            SELECT o.story, SUM(CASE WHEN o.kind = 'theme' THEN 1 ELSE 3 END) AS score,
                   list(o.kind || ':' || o.value ORDER BY o.kind <> 'theme' DESC, o.value) AS tags
            FROM other_tags o JOIN my_tags m ON m.kind = o.kind AND m.value = o.value
            WHERE o.value <> '' GROUP BY o.story)
        SELECT s.story, s.score, s.tags, COUNT(*) AS n, AVG(b.tone) AS tone, COUNT(DISTINCT b.source_name) AS outlets,
               arg_max(b.title, b.published_at) AS title, arg_max(b.url, b.published_at) AS url,
               arg_max(b.source_name, b.published_at) AS source_name
        FROM shared s JOIN base b USING (story)
        GROUP BY s.story, s.score, s.tags ORDER BY s.score DESC, n DESC, s.story LIMIT 8""",
        extra=(story, story, story, story))


# ============================================================================= state changes (callbacks)
def drill_to(path: list[str]) -> None:
    """Breadcrumb click: show the treemap from this level again (and its details below)."""
    st.session_state.ex_path = list(path)
    st.session_state.ex_sel = dict(zip(LEVELS, path, strict=False)) if path else None


def select_story(sel: dict[str, str]) -> None:
    """Open the details of one story (from the treemap or a related story)."""
    st.session_state.ex_sel = dict(sel)


def new_click(name: str, event: dict[str, Any] | None) -> dict[str, Any] | None:
    """The data of a NEW click on chart `name`, or None. A chart keeps returning its last click on every rerun."""
    if not event:
        return None
    stamp = json.dumps(event, sort_keys=True, default=str)
    if st.session_state.ex_last_click.get(name) == stamp:
        return None
    st.session_state.ex_last_click[name] = stamp
    return event.get("data") or {}


# ============================================================================= 1. the treemap
def node(level: str, value: str, frame: pd.DataFrame, path: list[str], total: int) -> dict[str, Any]:
    """One treemap box: size = articles, colour = average tone, a tooltip with the quick summary, ids for the click."""
    n = int(frame.n.sum())
    tone = (frame.n * frame.tone).sum() / frame.n[frame.tone.notna()].sum() if frame.tone.notna().any() else None
    top = frame.sort_values(["n", "outlets"], ascending=False).iloc[0]
    name = level_label(level, value, top)
    lines = [tk(f"levels.{level}"), tk("tip.articles", n=f"{n:,}", share=f"{n / total:.1%}"), ui.tone_word(tone)]
    if level == "story":
        lines.append(tk("tip.outlets", n=int(top.outlets)))
    else:
        lines.append(tk("tip.top", title=ui.clean_title(top.title, top.url)))
    # The band above a group's inner boxes is drawn in its border colour: the category's colour (ui.DOMAIN_COLORS),
    # so the reader sees at a glance which category a box belongs to, while the fill still shows the tone.
    domain = path[0] if path else value
    return {"name": name, "value": n, "kind": level, "path": [*path, value],
            "itemStyle": {"color": tone_hex(tone), "borderColor": ui.DOMAIN_COLORS.get(domain, ui.NEUTRAL)},
            "tooltip": graph.tip(name, lines)}


def more_node(frame: pd.DataFrame, count: int) -> dict[str, Any]:
    """The '+12 more' box: the rest of a level, so box sizes stay honest. Clicking it does nothing."""
    n = int(frame.n.sum())
    name = tk("more", n=count)
    return {"name": name, "value": n, "kind": "more", "itemStyle": {"color": "rgba(128,128,128,.35)"},
            "tooltip": graph.tip(name, [tk("tip.more", n=f"{n:,}")])}


def children(df: pd.DataFrame, path: list[str], total: int, depth: int) -> list[dict[str, Any]]:
    """The boxes one level below `path` (and, for depth 2, the boxes inside each of them)."""
    level = LEVELS[len(path)]
    sizes = df.groupby(level, sort=False).n.sum().sort_values(ascending=False)
    limit = FIRST if depth == 2 else SECOND
    out = []
    for value in sizes.index[:limit]:
        part = df[df[level] == value]
        item = node(level, value, part, path, total)
        if depth == 2 and len(path) + 1 < len(LEVELS):
            item["children"] = children(part, [*path, value], total, depth=1)
        out.append(item)
    if len(sizes) > limit and level != "story":          # stories: only the biggest (most are single articles)
        out.append(more_node(df[df[level].isin(sizes.index[limit:])], len(sizes) - limit))
    return out


def treemap(df: pd.DataFrame, path: list[str], total: int) -> dict[str, Any]:
    """The ECharts treemap option: two levels below the current path; our own breadcrumb handles drilling up."""
    data = children(df, path, total, depth=2)
    return charts.base(series=[{
        "type": "treemap", "data": data, "roam": False, "nodeClick": False, "breadcrumb": {"show": False},
        "top": 4, "left": 4, "right": 4, "bottom": 4, "leafDepth": 2,
        "label": {"show": True, "formatter": "{b}", "fontSize": 11, "overflow": "truncate", "color": "#fff"},
        "upperLabel": {"show": True, "height": 22, "color": "#fff", "fontWeight": "bold"},
        "levels": [{"itemStyle": {"borderWidth": 0, "gapWidth": 4, "borderColor": "transparent"},   # the (invisible) root:
                    "upperLabel": {"show": False}},                                     # no white band in dark mode
                   {"itemStyle": {"borderWidth": 3, "gapWidth": 1}},                    # groups: coloured band + frame
                   {"itemStyle": {"borderWidth": 0.5, "gapWidth": 0, "borderColor": "rgba(255,255,255,.6)"}}],
        "emphasis": {"itemStyle": {"borderColor": charts.ITI_RED, "borderWidth": 2}},
    }])


def breadcrumb(df: pd.DataFrame, path: list[str]) -> None:
    """'All categories › Economy › Prices & inflation': each part drills back up to that level."""
    with st.container(horizontal=True, gap="small", vertical_alignment="center"):
        st.button(tk("crumb_all"), on_click=drill_to, args=([],), key="ex_crumb_0", type="tertiary",
                  icon=":material/home:", disabled=not path)
        for i, value in enumerate(path):
            row = df[df[LEVELS[i]] == value].head(1)
            name = level_label(LEVELS[i], value, next(row.itertuples(), None))
            st.markdown("›")
            st.button(name, on_click=drill_to, args=(path[:i + 1],), key=f"ex_crumb_{i + 1}", type="tertiary",
                      disabled=i == len(path) - 1)


# ============================================================================= 2. tags
def tag_tip(r: Any, total: int) -> dict[str, str]:
    """Bubble tooltip: kind, articles and share, trend, tone, and (for a theme) where the semantic layer puts it."""
    lines = [tk(f"tags.kinds.{r.kind}"), tk("tip.articles", n=f"{int(r.n):,}", share=f"{r.n / total:.1%}"),
             tk("tags.trend", trend=trend_text(int(r.recent), int(r.before))), ui.tone_word(r.tone)]
    if r.kind == "theme" and ui.theme_topic(r.value):
        lines.append(ui.theme_topic(r.value))
    return graph.tip(ui.tag_label(r.kind, r.value), lines)


def bubbles(tags: pd.DataFrame, total: int) -> dict[str, Any]:
    """A bubble cloud: one bubble per tag, area = articles, colour = kind; the active tag gets a red ring."""
    biggest = float(tags.n.max())
    active = filters.tag()
    categories = [{"name": tk(f"tags.kinds.{k}"), "itemStyle": {"color": TAG_COLORS[k]}} for k in filters.TAG_KINDS]
    data = []
    for r in tags.itertuples():
        size = 14 + 52 * math.sqrt(r.n / biggest)
        ring = active == (r.kind, r.value)
        name = ui.tag_label(r.kind, r.value)
        fits = max(int(size / 6.5), 1)                   # about how many 10 px characters fit across the bubble
        short = name if len(name) <= fits else name[:max(fits - 1, 1)].rstrip() + "…"
        data.append({"id": filters.tag_key(r.kind, r.value), "name": name, "value": int(r.n),
                     "category": filters.TAG_KINDS.index(r.kind), "symbolSize": round(size, 1),
                     "label": {"show": size >= 40, "position": "inside", "fontSize": 10, "color": "#fff",
                               "formatter": short},
                     "itemStyle": {"borderColor": charts.ITI_RED if ring else "rgba(255,255,255,.7)",
                                   "borderWidth": 4 if ring else 1},
                     "tooltip": tag_tip(r, total)})
    return charts.base(
        legend=[{"data": [c["name"] for c in categories], "top": 0}],
        series=[{"type": "graph", "layout": "force", "roam": False, "draggable": True, "data": data, "links": [],
                 "categories": categories, "top": 40, "bottom": 10, "left": 30, "right": 30,
                 "force": {"repulsion": 105, "gravity": 0.33, "friction": 0.2}, "labelLayout": {"hideOverlap": True},
                 "emphasis": {"scale": 1.15}}])


def tag_panel(f: filters.Filters, total: int) -> None:
    """Right of the treemap: the bubble cloud and ranked chips; a click on either sets the tag filter."""
    latest, since = queries.latest_time(), f.since
    if not latest:
        return
    since = since or latest - dt.timedelta(days=7)
    tags = tag_stats(f, since + (latest - since) / 2)
    st.markdown(f"##### {tk('tags.title')}")
    if tags.empty:
        st.caption(tk("tags.none"))
        return
    epoch = st.session_state.get("_chart_epoch", 0)
    picked = new_click("bubbles", charts.show(bubbles(tags, total), key=f"ex_bubbles_{epoch}", height=330))
    if picked and picked.get("id"):
        filters.set_tag(picked["id"])
        st.rerun()
    tabs = st.tabs([tk(f"tags.kinds_plural.{k}") for k in filters.TAG_KINDS])
    for tab, kind in zip(tabs, filters.TAG_KINDS, strict=True):
        part = tags[tags.kind == kind]
        options = [filters.tag_key(kind, v) for v in part.value]
        labels = {filters.tag_key(kind, r.value): i18n.bidi(f"{ui.tag_label(kind, r.value)} · {int(r.n):,} "
                                                            f"{trend_text(int(r.recent), int(r.before))}")
                  for r in part.itertuples()}
        with tab:
            if not options:
                st.caption(tk("tags.none"))
                continue
            key = f"ex_chips_{kind}_{epoch}"
            st.pills(tk(f"tags.kinds_plural.{kind}"), options, key=key, format_func=labels.get,
                     label_visibility="collapsed", on_change=_chip_picked, args=(key,))
    st.caption(tk("tags.caption"))


def _chip_picked(key: str) -> None:
    """Callback of the ranked chips: apply the picked tag."""
    if st.session_state.get(key):
        filters.set_tag(st.session_state[key])


# ============================================================================= 3. the drill-through panel
def sparkline(f: filters.Filters, sel: dict[str, str], n: int) -> None:
    """The articles metric with a small 7-day area chart under it."""
    days = daily(f, sel)
    st.metric(tk("details.articles"), f"{n:,}", chart_data=days.n.astype(int).tolist() if len(days) > 1 else None,
              chart_type="area", help=tk("details.spark_help"), border=True)


def outlet_table(f: filters.Filters, sel: dict[str, str]) -> None:
    """Which outlets carry this box most (a progress bar per outlet)."""
    df = outlets(f, sel)
    if df.empty:
        return
    st.markdown(f"**{tk('details.outlets')}**")
    st.dataframe(pd.DataFrame({"outlet": df.outlet, "n": df.n, "tone": df.tone.round(1)}), hide_index=True, width="stretch",
                 column_config={"outlet": st.column_config.TextColumn(tk("details.outlet")),
                                "n": st.column_config.ProgressColumn(tk("details.articles"), format="%d",
                                                                     max_value=int(df.n.max())),
                                "tone": st.column_config.NumberColumn(tk("details.tone"), format="%+.1f")})


def related_graph(story_name: str, story_tone: float | None, rel: pd.DataFrame) -> dict[str, Any]:
    """A small graph: the story in the middle, the shared tags around it, the related stories at the edge."""
    kinds = ["story", *filters.TAG_KINDS]
    colors = {"story": charts.ITI_RED, **TAG_COLORS}
    categories = [{"name": tk(f"tags.kinds.{k}") if k != "story" else tk("levels.story"), "itemStyle": {"color": colors[k]}}
                  for k in kinds]
    nodes: dict[str, dict[str, Any]] = {"me": {
        "id": "me", "name": story_name, "symbolSize": 34, "category": 0, "itemStyle": {"color": tone_hex(story_tone),
                                                                                       "borderColor": charts.ITI_RED,
                                                                                       "borderWidth": 3},
        "label": {"show": True, "width": 160, "overflow": "truncate"}, "tooltip": graph.tip(story_name, [tk("rel.this")])}}
    links = []
    for r in rel.itertuples():
        sid = f"story:{r.story}"
        name = level_label("story", r.story, r)
        nodes[sid] = {"id": sid, "name": name, "symbolSize": round(12 + 3 * math.sqrt(r.score), 1), "category": 0,
                      "itemStyle": {"color": tone_hex(r.tone)}, "label": {"show": False},
                      "tooltip": graph.tip(name, [tk("rel.score", n=int(r.score)), ui.tone_word(r.tone),
                                                  tk("tip.outlets", n=int(r.outlets))]), "story": r.story}
        for tag in list(r.tags)[:6]:                       # a few shared tags per story keep the picture readable
            kind, value = tag.split(":", 1)
            if tag not in nodes:
                nodes[tag] = {"id": tag, "name": ui.tag_label(kind, value), "symbolSize": 10,
                              "category": kinds.index(kind), "label": {"show": True, "fontSize": 10},
                              "tooltip": graph.tip(ui.tag_label(kind, value), [tk(f"tags.kinds.{kind}"), tk("rel.tag_help")])}
                links.append({"source": "me", "target": tag})
            links.append({"source": tag, "target": sid})
    return graph.option(list(nodes.values()), links, categories, repulsion=120, edge_length=(30, 90))


def related_panel(f: filters.Filters, sel: dict[str, str], name: str, tone: float | None) -> None:
    """Story drill-through: the related stories, as a small graph and as cards that say what they share."""
    st.markdown(f"**{tk('rel.title')}**")
    rel = related(f, sel["story"])
    if rel.empty:
        st.caption(tk("rel.none"))
        return
    epoch = st.session_state.get("_chart_epoch", 0)
    picked = new_click("related", charts.show(related_graph(name, tone, rel), key=f"ex_rel_{epoch}",
                                              height=340))
    if picked and picked.get("story"):                     # a related story: open its details (drill through again)
        select_story({"story": picked["story"]})
        st.rerun()
    elif picked and picked.get("id", "").split(":", 1)[0] in filters.TAG_KINDS:
        filters.set_tag(picked["id"])
        st.rerun()
    for i, r in enumerate(rel.itertuples()):
        shares = ", ".join(ui.tag_label(*x.split(":", 1)) for x in list(r.tags)[:5])
        title = ui.clean_title(r.title, r.url)
        url = ui.safe_url(r.url)
        c1, c2 = st.columns([6, 1], vertical_alignment="center")
        c1.markdown(f"<div style='font-size:.95rem;font-weight:600'>{ui.news_link(title, url)}</div>"
                    f"<div style='font-size:.78rem;opacity:.7'><bdi>{i18n.bidi(tk('rel.shares', tags=shares))}</bdi>"
                    f" · {ui.tone_word(r.tone)}</div>", unsafe_allow_html=True)
        c2.button(tk("rel.open"), key=f"ex_rel_open_{i}_{epoch}", on_click=select_story, args=({"story": r.story},),
                  type="tertiary", icon=":material/arrow_outward:", help=tk("rel.open_help"))


def details(f: filters.Filters, sel: dict[str, str], df: pd.DataFrame, total: int) -> None:
    """Drill-through for the clicked box or story: numbers, 7-day sparkline, top stories, outlets, related stories."""
    part = df
    for k in LEVELS:
        if k in sel:
            part = part[part[k] == sel[k]]
    if part.empty:
        st.info(tk("details.gone"), icon=":material/search_off:")
        st.button(tk("details.close"), on_click=drill_to, args=([],), icon=":material/close:")
        return
    level = next(k for k in reversed(LEVELS) if k in sel)
    top = part.sort_values(["n", "outlets"], ascending=False).iloc[0]
    name = level_label(level, sel[level], top, short=False)
    n = int(part.n.sum())
    tone = (part.n * part.tone).sum() / part.n[part.tone.notna()].sum() if part.tone.notna().any() else None
    st.subheader(name, divider="red", anchor=False)
    st.caption(tk("details.kind", kind=tk(f"levels.{level}")))
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        sparkline(f, sel, n)
    c2.metric(tk("details.stories"), f"{len(part):,}", border=True)
    c3.metric(tk("details.share"), f"{n / total:.1%}", border=True, help=tk("details.share_help"))
    c4.metric(tk("details.tone"), "–" if tone is None else f"{tone:+.1f}", border=True, help=tk("details.tone_help"))
    left, right = st.columns([3, 2], gap="large")
    with left:
        st.markdown(f"**{tk('details.top')}**")
        stories = top_stories(f, sel)
        ui.feed_cards(stories, tags=filters.story_tags(tuple(stories.article_id)), on_tag=filters.set_tag, key="ex_top")
    with right:
        outlet_table(f, sel)
        if level != "story":
            st.caption(tk("details.drill_hint"))
    if level == "story":
        related_panel(f, sel, name, tone)


# ============================================================================= the page
st.session_state.setdefault("ex_path", [])               # the drill-down path, e.g. ["Economy", "Prices & inflation"]
st.session_state.setdefault("ex_sel", None)              # the box or story whose details are open
st.session_state.setdefault("ex_last_click", {})         # last click per chart (see new_click)

st.title(tk("title"))
ui.lesson(tk("lesson_concept"), tk("lesson"))
st.caption(tk("how_to"))
f = filters.bar()

df = story_rows(f)
if df.empty:
    ui.empty("articles")
    st.stop()
total = int(df.n.sum())

# Keep the drill path valid when the filters change (a category may have no articles any more).
path = list(st.session_state.ex_path)
while path and df[[LEVELS[i] for i in range(len(path))]].eq(path).all(axis=1).sum() == 0:
    path.pop()
st.session_state.ex_path = path
view = df[df[[LEVELS[i] for i in range(len(path))]].eq(path).all(axis=1)] if path else df

left, right = st.columns([5, 2], gap="medium")
with left:
    breadcrumb(df, path)
    epoch = st.session_state.get("_chart_epoch", 0)
    clicked = new_click("tree", charts.show(treemap(view, path, total), key=f"ex_tree_{epoch}_{len(path)}_{'|'.join(path)}",
                                            height=520))
    st.caption(tk("legend"))
with right:
    tag_panel(f, total)

if clicked and clicked.get("kind") in LEVELS:
    target = list(clicked.get("path") or [])
    if clicked["kind"] == "story":                       # a story: open its details (and related stories), stay here
        select_story(dict(zip(LEVELS, target, strict=False)))
    else:                                                # a group: drill into it and open its details
        drill_to(target)
    st.rerun()

sel = st.session_state.ex_sel
if sel:
    details(f, sel, df, total)
else:
    st.info(tk("hint"), icon=":material/touch_app:")
