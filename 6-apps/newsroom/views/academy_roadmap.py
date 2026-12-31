"""Academy roadmap: the "agentic data engineer" path in nine stages, from foundations to specs and teams.

How the page is built (read it top to bottom, like the page itself):
  header -> "My level" picker -> objectives -> the rule ("move up only when you can explain the rung below")
  -> THE PATH      an ECharts graph: one node per stage, size = weeks of self-study, colour = level,
                   faded when it is not a stage for the reader's level; hover = what to learn + the task in this repo
  -> STAGE PANEL   click a node (or a chip) to open it: must-know / good-to-know / watch, the task with its file,
                   the Academy lessons that teach it, and two or three checked links
  -> SELF-CHECK    one box per stage ("I can explain this to someone else"), a progress bar, the rule enforced
  -> SKILLS RADAR  nine skills that fill in as stages are ticked
  -> BOOKS        "Two books, one demo": every chapter of AI Engineering and Fundamentals of Data Engineering, its
                   skills, where the Academy shows them, a checkbox and a progress bar per book
  -> LABS         every exercise of the Academy as a checklist, grouped by page
  -> WHAT'S NEW    dated 2024-2026 landmarks on a time strip; click one to open the stage it belongs to
  -> takeaways

MY PROGRESS (just under the rule): the whole Academy's learning progress, computed by progress.py from the
checkboxes on every page: a big gauge, rings per kind of item, a radar per skill area, a heat strip of the pages
(click a cell to open the page), the next best steps for your level, a reset and a "copy my progress link".

All words live in locales/<en|ar|de>/academy_roadmap.yaml; this file holds the structure (weeks, levels, skills,
file paths, which lesson teaches what). Nothing here reads the warehouse or calls a model: the page is instant.
Sources: lecture/notes/research-2026-12.md (section "Agentic data engineer roadmap") and the research notes behind it.
"""
from __future__ import annotations

import html
import json
from typing import Any

import streamlit as st

import academy
import charts
import i18n
import learning
import prefs
import progress
from i18n import t, tl, tl_dict

NS = "academy_roadmap"

# ----------------------------------------------------------------------------- the nine stages
# weeks: self-study weeks (the node size); "specs" is ongoing, drawn as 3. level: who should focus on it now.
# skills: how much each stage grows each skill (any scale: the radar divides by the column total).
# files: the repository files of the "prove it" task. lessons: (Academy page, section id) that teach the stage.
STAGES: list[dict[str, Any]] = [
    {"id": "foundations", "weeks": 5, "level": "beginner", "files": ["run.py", "4-pipelines/duckdb/30_gold.sql"],
     "skills": {"sql": 6, "modelling": 1, "platform": 1},
     "lessons": [("academy_foundations", "what_is_de"), ("academy_start", "how_we_built_it")]},
    {"id": "pipelines", "weeks": 3, "level": "beginner",
     "files": ["src/pulse/pipelines/ingest.py", "4-pipelines/duckdb/20_silver.sql"],
     "skills": {"sql": 2, "modelling": 2, "platform": 2, "operations": 1},
     "lessons": [("academy_foundations", "sources_ingestion"), ("academy_foundations", "medallion"),
                 ("academy_foundations", "orchestration")]},
    {"id": "trust", "weeks": 2, "level": "beginner", "files": ["2-contracts/silver.events.yaml", "src/pulse/ops/chaos.py"],
     "skills": {"contracts": 7, "operations": 1},
     "lessons": [("academy_contracts", "what_is_contract"), ("academy_contracts", "checks"),
                 ("academy_foundations", "quality")]},
    {"id": "meaning", "weeks": 2, "level": "intermediate", "files": ["3-semantics/ontology.yaml"],
     "skills": {"modelling": 5, "semantics": 7},
     "lessons": [("academy_foundations", "modelling"), ("academy_ontology", "semantic_layer"),
                 ("academy_ontology", "metrics")]},
    {"id": "platform", "weeks": 3, "level": "intermediate",
     "files": ["databricks.yml", "7-platforms/databricks/genie/instructions.md"],
     "skills": {"platform": 7, "semantics": 1, "contracts": 1},
     "lessons": [("academy_foundations", "platforms"), ("academy_ontology", "grounding_agents")]},
    {"id": "ai_analytics", "weeks": 2, "level": "intermediate",
     "files": ["7-platforms/databricks/genie/example_queries.sql", "3-semantics/ontology.yaml"],
     "skills": {"ai": 8, "semantics": 2, "sql": 2},
     "lessons": [("academy_ontology", "grounding_agents"), ("academy_ontology", "knowledge_graph"),
                 ("academy_agents", "safety_evals")]},
    {"id": "agents", "weeks": 3, "level": "advanced", "files": ["src/pulse/agents/team.py", "5-agents/evals/cases.yaml"],
     "skills": {"agents": 8, "ai": 2},
     "lessons": [("academy_agents", "what_is_agent"), ("academy_agents", "tools_and_risk"),
                 ("academy_harness", "checkpoints")]},
    {"id": "operate", "weeks": 2, "level": "advanced", "files": ["8-ops/runbooks", "src/pulse/ops/chaos.py"],
     "skills": {"operations": 8, "agents": 2, "contracts": 2},
     "lessons": [("academy_agents", "agents_in_demo"), ("academy_harness", "approval_fatigue"),
                 ("academy_harness", "lab")]},
    {"id": "specs", "weeks": 3, "level": "advanced", "files": ["1-specs", "5-agents/evals/cases.yaml"],
     "skills": {"specs": 10, "agents": 1},
     "lessons": [("academy_specs", "spec_driven"), ("academy_specs", "spec_kit"), ("academy_agents", "coding_agents")]},
]
BY_ID = {stage["id"]: stage for stage in STAGES}
SKILLS = ["sql", "modelling", "contracts", "semantics", "platform", "ai", "agents", "operations", "specs"]

# Level colours as hex for the charts; the same green / orange / red as learning.LEVEL_COLORS (the badges).
LEVEL_HEX = {"beginner": charts.TONE["positive"], "intermediate": "#E08A00", "advanced": charts.ITI_RED}
# Rank of an item or a trend: the same colour in the chart and in the badge.
RANKS = ("must", "good", "watch")
RANK_BADGE = {"must": "blue", "good": "gray", "watch": "violet"}
RANK_HEX = {"must": "#2F6FDE", "good": "#6B7A8F", "watch": "#7B4BC4"}

# What's new: dated landmarks from the research notes (date, id in the locale file, rank, the stage it belongs to).
TRENDS = [
    ("2024-12-19", "effective_agents", "must", "agents"),
    ("2025-06-16", "trifecta", "must", "operate"),
    ("2025-09-29", "context_engineering", "must", "agents"),
    ("2025-10-31", "rule_of_two", "must", "operate"),
    ("2025-12-09", "owasp_agentic", "good", "operate"),
    ("2025-12-09", "aaif", "good", "specs"),
    ("2026-01-09", "agent_evals", "must", "ai_analytics"),
    ("2026-01-15", "osi", "watch", "meaning"),
    ("2026-02-11", "harness_engineering", "must", "operate"),
    ("2026-03-11", "genie_code", "watch", "platform"),
    ("2026-03-20", "a2a", "good", "agents"),
    ("2026-04-13", "ducklake", "good", "pipelines"),
    ("2026-06-16", "genie_one", "good", "platform"),
    ("2026-07-28", "mcp_spec", "good", "agents"),
    ("2026-08-21", "spec_kit", "must", "specs"),
    ("2026-10-22", "agent_skills", "good", "specs"),
    ("2026-11-11", "always_on", "watch", "platform"),
    ("2026-12-09", "bird", "must", "ai_analytics"),
]

# Session keys. Plain keys (not widget keys) survive a visit to another page; widget keys start with "_".
# The ticks themselves live in progress.py (one store for the whole Academy, kept in the URL as ?p=).
STAGE_KEY, SEEN_LEVEL_KEY = "roadmap_stage", "_rm_level_seen"


def k(key: str, **values: Any) -> str:
    """Short form of t() for this page: k("path.title") == t("academy_roadmap.path.title")."""
    return t(f"{NS}.{key}", **values)


def stage_text(stage_id: str) -> dict[str, Any]:
    """The translated texts of one stage (title, short, weeks, learn, prove, must/good/watch, links)."""
    return tl_dict(f"{NS}.stages.{stage_id}")


def stage_name(stage_id: str) -> str:
    """'3 · Meaning': stage number and title, used on chips, buttons and in the chart."""
    return f"{[s['id'] for s in STAGES].index(stage_id)} · {stage_text(stage_id).get('title', stage_id)}"


def focus_stages(level: str) -> list[str]:
    """The stages the reader should work on now, at the level they picked."""
    return [s["id"] for s in STAGES if s["level"] == level]


# ----------------------------------------------------------------------------- reader state
def done() -> set[str]:
    """The stages the reader ticked as "I can explain this to someone else" (items r:<stage> in progress.py)."""
    return {item_id[2:] for item_id in progress.done() if item_id.startswith("r:")}


def stage_items(stage_id: str) -> list[progress.Item]:
    """What fills a stage: its own "I can explain this" box, plus the sections (and their links) that teach it."""
    items = [item for item in progress.all_items() if item.id == f"r:{stage_id}"]
    for page, section in BY_ID[stage_id]["lessons"]:
        items += progress.section_items(page, section)
    return items


def stage_fill(stage_id: str) -> int:
    """How full a stage is, 0-100 (weighted, see progress.share)."""
    return round(progress.share(stage_items(stage_id)))


def set_stage(stage_id: str) -> None:
    """Open a stage in the panel (callback for chips, buttons and chart clicks)."""
    st.session_state[STAGE_KEY] = stage_id


def current_stage(level: str) -> str:
    """The open stage. A new level choice jumps to the first stage of that level, so the choice shows at once."""
    if st.session_state.get(SEEN_LEVEL_KEY) != level or st.session_state.get(STAGE_KEY) not in BY_ID:
        st.session_state[SEEN_LEVEL_KEY] = level
        st.session_state[STAGE_KEY] = focus_stages(level)[0]
    return str(st.session_state[STAGE_KEY])


def new_click(clicked: dict[str, Any] | None, memory_key: str) -> str | None:
    """The clicked item's name, but only for a NEW click: a chart repeats its last click on every rerun."""
    if not clicked:
        return None
    signature = json.dumps(clicked, sort_keys=True, default=str)
    if st.session_state.get(memory_key) == signature:
        return None
    st.session_state[memory_key] = signature
    data = clicked.get("data") if isinstance(clicked.get("data"), dict) else {}
    return str(data.get("stage") or clicked.get("name") or "") or None


def tick_box(stage_id: str, where: str, label: str) -> None:
    """One "I can explain this" box. The same stage has a box in the panel and in the grid; both show the same state."""
    progress.checkbox(f"r:{stage_id}", label, where=f"rm_{where}_")


# ----------------------------------------------------------------------------- the path (graph)
def tooltip(stage: dict[str, Any], text: dict[str, Any]) -> str:
    """Hover card of a stage: title, level, weeks, what to learn and the "prove it" task (HTML, escaped)."""
    e = html.escape
    lines = [f"<b>{e(stage_name(stage['id']))}</b>",
             f"{e(learning.level_label(stage['level']))} · {e(str(text.get('weeks', '')))}",
             f"<b>{e(k('path.tip_learn'))}</b> {e(str(text.get('learn', '')))}",
             f"<b>{e(k('path.tip_prove'))}</b> {e(str(text.get('prove', '')))}"]
    lines.append(e(k("dashboard.stage_fill", pct=stage_fill(stage["id"]))))
    if stage["id"] in done():
        lines.append(f"✓ {e(k('path.tip_done'))}")
    return "<br/>".join(lines)


def path_chart(level: str, open_stage: str) -> dict[str, Any]:
    """ECharts graph of the nine stages on a winding road, left to right (right to left in Arabic)."""
    focus, ticked = set(focus_stages(level)), done()
    text_colour = "#E6E6E6" if prefs.is_dark() else "#262730"
    direction = -1 if i18n.is_rtl() else 1
    nodes, links = [], []
    for i, stage in enumerate(STAGES):
        text = stage_text(stage["id"])
        is_open = stage["id"] == open_stage
        label = (("✓ " if stage["id"] in ticked else "") + f"{i} · {text.get('title', '')}\n{text.get('weeks', '')}"
                 + f" · {stage_fill(stage['id'])}%")
        nodes.append({
            "name": stage["id"], "value": [direction * i, [0, 1, 0, -1][i % 4]],
            "symbolSize": 26 + 11 * stage["weeks"],
            "itemStyle": {"color": LEVEL_HEX[stage["level"]], "opacity": 1 if stage["id"] in focus else 0.3,
                          "borderColor": text_colour if is_open else "rgba(0,0,0,0)", "borderWidth": 4 if is_open else 0,
                          "shadowBlur": 14 if stage["id"] in focus else 0, "shadowColor": LEVEL_HEX[stage["level"]]},
            "label": {"show": True, "position": "bottom", "formatter": label, "fontSize": 12,
                      "color": text_colour, "textBorderWidth": 0,
                      "fontWeight": "bold" if is_open else "normal", "opacity": 1 if stage["id"] in focus or is_open else 0.6},
            "tooltip": {"formatter": tooltip(stage, text)},
        })
        if i:                                         # an arrow from the rung below; green when both ends are ticked
            both = STAGES[i - 1]["id"] in ticked and stage["id"] in ticked
            links.append({"source": STAGES[i - 1]["id"], "target": stage["id"],
                          "lineStyle": {"color": charts.TONE["positive"] if both else "#8A8F98",
                                        "type": "solid" if both else "dashed", "width": 3 if both else 2}})
    # A hidden x/y grid places the nodes (x = stage number, y = up or down the winding road); on a grid the circle
    # sizes are pixels, so they stay round whatever the width of the screen.
    hidden = {"show": False}
    return charts.base(
        tooltip={**charts.base()["tooltip"], "trigger": "item"},
        grid={"left": 70, "right": 70, "top": 55, "bottom": 70},
        xAxis={"type": "value", "min": min(0, direction * 8), "max": max(0, direction * 8), **hidden},
        yAxis={"type": "value", "min": -1, "max": 1, **hidden},
        series=[{"type": "graph", "coordinateSystem": "cartesian2d", "data": nodes, "links": links,
                 "edgeSymbol": ["none", "arrow"], "edgeSymbolSize": 9, "lineStyle": {"curveness": 0.25},
                 "emphasis": {"scale": 1.08, "label": {"fontWeight": "bold"}}}])


def draw_path(level: str) -> None:
    """The path, the level legend, and a chip row that opens a stage (also works without a mouse)."""
    st.header(k("path.title"), anchor="path", divider="red")
    st.caption(k("path.caption"))
    clicked = new_click(charts.show(path_chart(level, current_stage(level)), key="rm_path", height=340), "_rm_path_click")
    if clicked in BY_ID and clicked != st.session_state[STAGE_KEY]:
        set_stage(clicked)
        st.rerun()                                    # redraw the path with the new stage outlined
    legend = "  ".join(learning.level_badge(lv) for lv in learning.LEVELS)
    st.markdown(f"{legend}  \n{k('path.legend')}")

    first, last = focus_stages(level)[0], focus_stages(level)[-1]
    st.info(k("focus", level=learning.level_label(level), first=stage_name(first), last=stage_name(last)),
            icon=":material/my_location:")
    st.session_state["_rm_pick"] = st.session_state[STAGE_KEY]    # the chips show the open stage on every run
    st.pills(k("path.pick"), [s["id"] for s in STAGES], key="_rm_pick", format_func=chip_label,
             on_change=lambda: set_stage(st.session_state.get("_rm_pick") or st.session_state[STAGE_KEY]))


LEVEL_DOT = {"beginner": "🟢", "intermediate": "🟠", "advanced": "🔴"}   # the level colour in plain text


def chip_label(stage_id: str) -> str:
    """A chip: ✓ when explained, else a dot in the stage's level colour."""
    mark = "✓" if stage_id in done() else LEVEL_DOT[BY_ID[stage_id]["level"]]
    return f"{mark} {stage_name(stage_id)}"


# ----------------------------------------------------------------------------- the stage panel
def items(title: str, rank: str, entries: list[dict[str, Any]]) -> None:
    """One group of things to learn: a coloured badge, then 'name: one-line plain explanation' bullets."""
    if not entries:
        return
    st.markdown(f":{RANK_BADGE[rank]}-badge[{title}]")
    st.markdown("\n".join(f"- **{item.get('name', '')}**: {item.get('why', '')}" for item in entries))


def draw_panel(level: str) -> None:
    """Everything about the open stage, with buttons to the rung below and above."""
    stage_id = current_stage(level)
    stage, text = BY_ID[stage_id], stage_text(stage_id)
    index = [s["id"] for s in STAGES].index(stage_id)
    with st.container(border=True):
        st.subheader(stage_name(stage_id), anchor="stage")
        st.markdown(f"{learning.level_badge(stage['level'])} :gray-badge[:material/schedule: {text.get('weeks', '')}]"
                    + (f" :green-badge[✓ {k('path.tip_done')}]" if stage_id in done() else ""))
        st.markdown(text.get("short", ""))
        left, right = st.columns([3, 2], gap="large")
        with left:
            st.markdown(f"**{k('panel.learn')}** {text.get('learn', '')}")
            for rank in RANKS:
                items(k(f"ranks.{rank}"), rank, text.get(rank) or [])
        with right:
            with st.container(border=True):
                st.markdown(f":material/construction: **{k('path.tip_prove')}**")
                st.markdown(text.get("prove", ""))
                st.caption(k("panel.files") + " " + " · ".join(academy.file_link(path) for path in stage["files"]))
            st.markdown(f"**{k('panel.lessons')}**")
            for page, section in stage["lessons"]:
                label = f"{t(f'common.nav.{page}')} › {learning.section_title(page, section)}"
                learning.page_link(page, label, section=section, icon=":material/school:")
            links = [link for link in text.get("links") or [] if str(link.get("url", "")).startswith("https://")]
            if links:
                st.markdown(f"**{k('panel.links')}**")
                st.markdown("\n".join(f"- {learning.KIND_ICONS.get(link.get('kind', ''), '🔗')} "
                                      f"[{i18n.whole(link.get('title', link['url']))}]({link['url']})" for link in links))
        tick_box(stage_id, "panel", k("selfcheck.box"))
        back, ahead = st.columns(2)
        if index > 0:
            back.button(k("panel.prev", stage=stage_name(STAGES[index - 1]["id"])), on_click=set_stage,
                        args=(STAGES[index - 1]["id"],), icon=":material/arrow_back:", width="stretch")
        if index + 1 < len(STAGES):
            ahead.button(k("panel.next", stage=stage_name(STAGES[index + 1]["id"])), on_click=set_stage,
                         args=(STAGES[index + 1]["id"],), icon=":material/arrow_forward:", width="stretch")


# ----------------------------------------------------------------------------- self-check and radar
def skill_scores(stage_ids: set[str]) -> list[int]:
    """Per skill: the share (0-100) of everything the roadmap teaches about it that these stages cover."""
    totals = {skill: sum(s["skills"].get(skill, 0) for s in STAGES) for skill in SKILLS}
    covered = {skill: sum(s["skills"].get(skill, 0) for s in STAGES if s["id"] in stage_ids) for skill in SKILLS}
    return [round(100 * covered[skill] / totals[skill]) if totals[skill] else 0 for skill in SKILLS]


def radar_chart(level: str) -> dict[str, Any]:
    """Radar of nine skills: what your level's stages grow (outline) and what you can already explain (filled)."""
    return charts.base(
        legend={"bottom": 0},
        radar={"indicator": [{"name": k(f"radar.skills.{skill}"), "max": 100} for skill in SKILLS],
               "radius": "62%", "splitNumber": 4, "axisName": {"fontSize": 11}, "splitArea": {"show": False}},
        series=[{"type": "radar", "data": [
            {"name": k("radar.focus", level=learning.level_label(level)), "value": skill_scores(set(focus_stages(level))),
             "lineStyle": {"type": "dashed", "color": LEVEL_HEX[level]}, "itemStyle": {"color": LEVEL_HEX[level]},
             "areaStyle": {"opacity": 0.08}},
            {"name": k("radar.you"), "value": skill_scores(done()), "itemStyle": {"color": "#2F6FDE"},
             "areaStyle": {"opacity": 0.35}},
        ]}])


def draw_selfcheck(level: str) -> None:
    """A box per stage, the progress bar, the rule checked for gaps, the next rung, and the skills radar."""
    st.header(k("selfcheck.title"), anchor="selfcheck", divider="red")
    st.markdown(k("selfcheck.intro"))
    left, right = st.columns([3, 2], gap="large")
    with left:
        for stage in STAGES:
            box, bar = st.columns([3, 2], vertical_alignment="center")
            with box:
                tick_box(stage["id"], "grid", f"{LEVEL_DOT[stage['level']]} {stage_name(stage['id'])}")
            bar.progress(stage_fill(stage["id"]) / 100, text=k("dashboard.stage_fill", pct=stage_fill(stage["id"])))
        ticked = done()
        st.progress(len(ticked) / len(STAGES), text=k("selfcheck.progress", n=len(ticked), total=len(STAGES)))
        order = [s["id"] for s in STAGES]
        highest = max((order.index(s) for s in ticked), default=-1)
        gaps = [s for s in order[:max(highest, 0)] if s not in ticked]   # unticked rungs below the highest tick
        if gaps:
            st.warning(k("selfcheck.gap", stages=", ".join(stage_name(s) for s in gaps)), icon=":material/stairs:")
        nxt = next((s for s in order if s not in ticked), None)
        if nxt is None:
            st.success(k("selfcheck.all_done"), icon=":material/celebration:")
        else:
            st.button(k("selfcheck.next", stage=stage_name(nxt)), on_click=set_stage, args=(nxt,),
                      icon=":material/arrow_upward:", type="primary")
    with right:
        st.markdown(f"**{k('radar.title')}**")
        charts.show(radar_chart(level), key="rm_radar", height=340, clickable=False)
        st.caption(k("radar.caption"))


# ----------------------------------------------------------------------------- what's new in 2026
def trends_chart() -> dict[str, Any]:
    """Dated landmarks on a time strip: one row per rank, hover for what it is, click to open its stage."""
    e = html.escape
    rows = [k(f"ranks.{rank}") for rank in RANKS]
    data = []
    for day, trend_id, rank, stage_id in TRENDS:
        text = tl_dict(f"{NS}.trends.items.{trend_id}")
        card = (f"<b>{e(str(text.get('title', '')))}</b><br/>{e(str(text.get('when', '')))} · {e(k(f'ranks.{rank}'))}"
                f"<br/>{e(str(text.get('what', '')))}<br/><i>{e(k('trends.stage', stage=stage_name(stage_id)))}</i>")
        data.append({"name": trend_id, "value": [day, k(f"ranks.{rank}")], "stage": stage_id,
                     "itemStyle": {"color": RANK_HEX[rank]}, "tooltip": {"formatter": card},
                     "label": {"show": True, "formatter": str(text.get("short", trend_id))}})
    return charts.base(
        tooltip={**charts.base()["tooltip"], "trigger": "item"},
        grid={"left": 110, "right": 40, "top": 20, "bottom": 40},
        xAxis={"type": "time", "min": "2024-11-01", "max": "2027-01-31",
               "axisLabel": {"formatter": "{yyyy}-{MM}", "hideOverlap": True}, "splitLine": {"show": False}},
        yAxis={"type": "category", "data": rows, "inverse": True, "axisTick": {"show": False}},
        series=[{"type": "scatter", "data": data, "symbolSize": 16,
                 "label": {"position": "top", "fontSize": 10, "color": "#E6E6E6" if prefs.is_dark() else "#262730",
                           "textBorderWidth": 0}, "labelLayout": {"hideOverlap": True},
                 "emphasis": {"scale": 1.4, "label": {"show": True, "fontWeight": "bold"}}}])


def draw_trends() -> None:
    """The time strip; a click opens the stage the landmark belongs to (the panel above)."""
    st.header(k("trends.title"), anchor="trends", divider="red")
    st.caption(k("trends.caption"))
    clicked = new_click(charts.show(trends_chart(), key="rm_trends", height=260), "_rm_trend_click")
    if clicked in BY_ID:
        set_stage(clicked)
        st.toast(k("trends.opened", stage=stage_name(clicked)), icon=":material/route:")
        st.rerun()                                    # redraw the path and the panel above with this stage
    st.markdown("  ".join(f":{RANK_BADGE[r]}-badge[{k(f'ranks.{r}')}]" for r in RANKS) + f"  \n{k('trends.legend')}")


# ----------------------------------------------------------------------------- my progress (whole Academy)
def page_title(page: str) -> str:
    """The page's name in the menu, e.g. 'Ontologies'."""
    return t(f"common.nav.{page}")


def link_params() -> dict[str, str]:
    """Language, theme, level and progress, for links that open another page (like learning.page_link)."""
    params = {key: str(st.query_params[key]) for key in ("lang", "theme", "level") if key in st.query_params}
    params.update(progress.url_param())
    return params


def rings_chart() -> dict[str, Any]:
    """One bar per kind of item (sections, resources, labs, stages, chapters): how much of each is ticked."""
    kinds = list(progress.KINDS)
    values = []
    for i, kind in enumerate(kinds):
        items = [item for item in progress.all_items() if item.kind == kind]
        ticked, total = progress.counts(items)
        values.append({"value": round(progress.share(items)), "itemStyle": {"color": charts.PALETTE[i + 1],
                                                                            "borderRadius": 6},
                       "tooltip": {"formatter": html.escape(k("dashboard.ring_tip", kind=k(f"dashboard.kinds.{kind}"),
                                                                n=ticked, total=total, w=progress.WEIGHTS[kind]))}})
    return charts.base(
        textStyle=progress.text_style(),
        tooltip={**charts.base()["tooltip"], "trigger": "item"},
        grid={"left": 10, "right": 44, "top": 8, "bottom": 8, "containLabel": True},
        xAxis={"type": "value", "max": 100, "show": False},          # charts stay left-to-right in every language
        yAxis={"type": "category", "data": [k(f"dashboard.kinds.{kind}") for kind in kinds], "inverse": True,
               "axisLine": {"show": False}, "axisTick": {"show": False}},
        series=[{"type": "bar", "data": values, "barWidth": 14, "showBackground": True,
                 "backgroundStyle": {"color": "rgba(138,143,152,0.18)", "borderRadius": 6},
                 "label": {"show": True, "position": "right", "formatter": "{c}%", "fontSize": 11,
                           "color": progress.text_style()["color"], "textBorderColor": "transparent", "textBorderWidth": 0}}])


def area_chart() -> dict[str, Any]:
    """Radar of the skill areas (data engineering, semantics, contracts ...), computed from the real ticks."""
    areas = [area for area in progress.AREAS if any(item.area == area for item in progress.all_items())]
    scores = [round(progress.share([item for item in progress.all_items() if item.area == area])) for area in areas]
    return charts.base(
        textStyle=progress.text_style(),
        radar={"indicator": [{"name": k(f"dashboard.areas.{area}"), "max": 100} for area in areas],
               "radius": "62%", "splitNumber": 4, "axisName": {"fontSize": 11}, "splitArea": {"show": False}},
        series=[{"type": "radar", "data": [{"name": k("dashboard.areas_you"), "value": scores,
                                            "itemStyle": {"color": charts.TONE["positive"]}, "areaStyle": {"opacity": 0.35}}]}])


def heat_chart() -> dict[str, Any]:
    """The heat strip: one cell per Academy page, coloured by the share ticked; hover for counts, click to open."""
    cells, pages = [], [page for page in progress.PAGES if progress.page_items(page)]   # pages that have items
    for x, page in enumerate(pages):
        items = progress.page_items(page)
        ticked, total = progress.counts(items)
        pct = round(progress.share(items))
        counts = k("dashboard.heat_tip", pct=pct, n=ticked, total=total)
        tip = (f"<b>{html.escape(page_title(page))}</b><br/>{html.escape(counts)}"
               f"<br/><i>{html.escape(k('dashboard.heat_click'))}</i>")
        cells.append({"name": page, "value": [x, 0, pct], "tooltip": {"formatter": tip},
                      "label": {"show": True, "formatter": f"{pct}%"}})
    names = [page_title(page) for page in pages]
    return charts.base(
        textStyle=progress.text_style(),
        tooltip={**charts.base()["tooltip"], "trigger": "item"},
        grid={"left": 10, "right": 10, "top": 6, "bottom": 52, "containLabel": False},
        xAxis={"type": "category", "data": names, "inverse": i18n.is_rtl(), "splitArea": {"show": False},
               "axisTick": {"show": False}, "axisLine": {"show": False},
               "axisLabel": {"interval": 0, "fontSize": 10, "width": 90, "overflow": "break"}},
        yAxis={"type": "category", "data": [""], "show": False},
        visualMap={"show": False, "min": 0, "max": 100,
                   "inRange": {"color": ["rgba(138,143,152,0.25)", "#E08A00", charts.TONE["positive"]]}},
        series=[{"type": "heatmap", "data": cells, "itemStyle": {"borderColor": "rgba(255,255,255,0.6)", "borderWidth": 3,
                                                                  "borderRadius": 6},
                 "emphasis": {"itemStyle": {"shadowBlur": 10, "shadowColor": "rgba(0,0,0,0.3)"}}}])


def next_steps(level: str, limit: int = 3) -> list[progress.Item]:
    """The first unticked must-know items for the reader's level: the sections that teach that level's stages
    (in stage order), then the stages themselves, then the labs of that level, then anything left in the Academy."""
    ticked, items = progress.done(), progress.by_id()
    ordered = [f"s:{page}.{section}" for sid in focus_stages(level) for page, section in BY_ID[sid]["lessons"]]
    ordered += [f"r:{sid}" for sid in focus_stages(level)]
    ordered += [item.id for item in progress.all_items() if item.kind == "lab" and lab_level(item) == level]
    ordered += [item.id for kind in ("concept", "stage", "chapter", "lab", "link")
                for item in progress.all_items() if item.kind == kind]
    steps: list[progress.Item] = []
    for item_id in dict.fromkeys(ordered):           # keeps the first position of each id
        if item_id in items and item_id not in ticked:
            steps.append(items[item_id])
            if len(steps) == limit:
                break
    return steps


def lab_level(item: progress.Item) -> str:
    """The level of an exercise (from the English locale file), '' when it has none."""
    entries = (progress.english(item.page).get("exercises") or {}).get("items") or []
    n = int(item.id.rsplit(".", 1)[1])
    return str(entries[n].get("level", "")) if n < len(entries) else ""


def open_item(item: progress.Item) -> None:
    """A link to where an item lives: its page, scrolled to its section."""
    icon = {"concept": ":material/school:", "link": ":material/link:", "lab": ":material/science:",
            "stage": ":material/route:", "chapter": ":material/menu_book:"}[item.kind]
    label = f"{k(f'dashboard.kinds.{item.kind}')} · {page_title(item.page)} › {progress.label(item)}"
    learning.page_link(item.page, label, section=item.section or None, icon=icon)


def progress_link() -> str:
    """The address of this page with the reader's progress in it, to copy, bookmark or send."""
    base = str(getattr(st.context, "url", "") or "http://localhost:8501/academy_roadmap").split("?")[0]
    query = "&".join(f"{key}={value}" for key, value in link_params().items())
    return f"{base}?{query}" if query else base


def draw_dashboard(level: str) -> None:
    """My progress: the gauge, rings, radar, heat strip, next best steps, reset and share."""
    st.header(k("dashboard.title"), anchor="progress", divider="red")
    st.caption(k("dashboard.caption"))
    items = progress.all_items()
    ticked, total = progress.counts(items)
    gauge_col, rings_col, radar_col = st.columns([4, 4, 5], gap="medium")
    with gauge_col:
        charts.show(progress.gauge(progress.share(items), k("dashboard.gauge_title"), big=True), key="rm_gauge",
                    height=260, clickable=False)
        st.caption(k("dashboard.counted", n=ticked, total=total))
    with rings_col:
        st.markdown(f"**{k('dashboard.rings_title')}**")
        charts.show(rings_chart(), key="rm_rings", height=250, clickable=False)
    with radar_col:
        st.markdown(f"**{k('dashboard.areas_title')}**")
        charts.show(area_chart(), key="rm_areas", height=270, clickable=False)

    st.markdown(f"**{k('dashboard.heat_title')}**")
    clicked = new_click(charts.show(heat_chart(), key="rm_heat", height=120), "_rm_heat_click")
    if clicked in progress.PAGES:
        st.switch_page(f"views/{clicked}.py", query_params=link_params())

    steps_col, share_col = st.columns([3, 2], gap="large")
    with steps_col:
        st.markdown(f":material/directions: **{k('dashboard.next_title', level=learning.level_label(level))}**")
        steps = next_steps(level)
        if not steps:
            st.success(k("dashboard.all_done"), icon=":material/celebration:")
        for item in steps:
            open_item(item)
    with share_col:
        st.markdown(f":material/share: **{k('dashboard.share_title')}**")
        st.code(progress_link(), language=None, wrap_lines=True)
        st.caption(k("dashboard.share_caption"))
        with st.popover(k("dashboard.reset"), icon=":material/restart_alt:", disabled=not ticked):
            st.warning(k("dashboard.reset_confirm", n=ticked), icon=":material/warning:")
            st.button(k("dashboard.reset_yes"), on_click=progress.reset, type="primary", key="_rm_reset_yes")


# ----------------------------------------------------------------------------- two books, one demo
def book_file(book: str, chapter: str) -> str:
    """The repository file of a chapter, always from the English locale (a path is never translated)."""
    return str(progress.english("books")["books"][book]["chapters"][chapter].get("file", ""))


def draw_book(book: str) -> None:
    """One book: its card, a progress bar, then each chapter as a checkbox with skills, Academy links and a file."""
    data = tl_dict(f"books.books.{book}")
    url = str(progress.english("books")["books"][book].get("url", ""))
    chapters = list((data.get("chapters") or {}).keys())
    items = [progress.by_id()[f"b:{book}.{ch}"] for ch in chapters if f"b:{book}.{ch}" in progress.by_id()]
    ticked, total = progress.counts(items)
    st.markdown(f"#### {i18n.whole(data.get('title', book))}")
    st.caption(f"{i18n.whole(data.get('authors', ''))} · {i18n.whole(data.get('edition', ''))} · {data.get('blurb', '')}")
    if url.startswith("https://"):
        st.markdown(f":material/open_in_new: [{t('books.publisher')}]({url})")
    st.progress(progress.share(items) / 100, text=t("books.progress", n=ticked, total=total))
    for chapter in chapters:
        text = data["chapters"][chapter]
        item_id = f"b:{book}.{chapter}"
        done_mark = "✓ " if item_id in progress.done() else ""
        with st.expander(f"{done_mark}{text.get('title', chapter)}"):
            st.markdown(f"**{t('books.skills')}**")
            st.markdown("\n".join(f"- {skill}" for skill in text.get("skills") or []))
            refs = text.get("see_also") or []
            if refs:
                st.markdown(f"**{t('books.academy')}**")
                for ref in refs:
                    page, section = str(ref.get("page")), str(ref.get("section"))
                    learning.page_link(page, f"{page_title(page)} › {learning.section_title(page, section)}",
                                       section=section, icon=":material/school:")
            path = book_file(book, chapter)
            if path:
                st.caption(f"{t('books.in_demo')} {academy.file_link(path)}")
            progress.checkbox(item_id, t("books.box"), where="book_")


def draw_books() -> None:
    """Two books side by side (tabs on a narrow screen would hide one): AI Engineering and Fundamentals of DE."""
    st.header(t("books.title"), anchor="books", divider="red")
    st.markdown(t("books.intro"))
    left, right = st.columns(2, gap="large")
    with left:
        draw_book("aieng")
    with right:
        draw_book("fode")
    st.caption(t("books.note"))


# ----------------------------------------------------------------------------- labs and exercises
def draw_labs() -> None:
    """Every exercise of the Academy as a checklist, grouped by page, with a link to where it is explained."""
    st.header(k("labs.title"), anchor="labs", divider="red")
    st.caption(k("labs.caption"))
    labs = [item for item in progress.all_items() if item.kind == "lab"]
    pages = [page for page in progress.PAGES if any(item.page == page for item in labs)]
    cols = st.columns(min(len(pages), 3) or 1)
    for i, page in enumerate(pages):
        mine = sorted((item for item in labs if item.page == page), key=lambda item: int(item.id.rsplit(".", 1)[1]))
        ticked, total = progress.counts(mine)
        with cols[i % len(cols)], st.container(border=True):
            st.markdown(f"**{page_title(page)}** :gray-badge[{ticked} / {total}]")
            for item in mine:
                level = lab_level(item)
                badge = f"{LEVEL_DOT[level]} " if level in LEVEL_DOT else ""
                progress.checkbox(item.id, f"{badge}{progress.label(item)}", where="lab_")
            learning.page_link(page, k("labs.open"), section=mine[0].section if page != "academy_quiz" else None,
                               icon=":material/arrow_outward:")


# ----------------------------------------------------------------------------- the page
academy.header(k("title"), k("concept"), k("lesson"))
learning.level_picker()
level = learning.chosen_level()
academy.objectives(tl(f"{NS}.objectives"))
st.warning(f"**{k('rule_title')}** {k('rule')}", icon=":material/stairs:")

draw_dashboard(level)
draw_path(level)
draw_panel(level)
draw_selfcheck(level)
draw_books()
draw_labs()
draw_trends()

academy.takeaways(tl(f"{NS}.takeaways"))
learning.page_link("academy_quiz", k("next"), icon=":material/quiz:")
