"""Data & agent lifecycle: one picture of the whole demo, with live numbers from this repository and the warehouse.

Lesson for learners: two lifecycles run side by side.

1. The DATA lifecycle (Reis & Housley, Fundamentals of Data Engineering): generation -> ingestion -> storage ->
   transformation -> serving, carried by undercurrents (security, data quality, orchestration, ops, governance).
   Drawn as a Sankey of real row counts: GDELT files -> bronze -> silver -> gold -> the pages and agents that read them.
2. The AGENTIC DEVELOPMENT lifecycle: specify -> plan -> build -> evaluate -> guard -> deploy -> observe -> improve,
   and back to specify. Drawn as a ring; every stage shows a number counted from its evidence file.
3. The BRIDGE: a matrix of how each agentic stage acts on each data stage (hover a cell for the explanation).

Nothing here is typed in by hand: counts come from meta.ingest_log, meta.dq_results and the tables themselves,
and the ring counts requirements, tasks, eval cases, tests and runbooks in the repository files.
"""
from __future__ import annotations

import html
import math
import re
from typing import Any

import pandas as pd
import streamlit as st
import yaml

import academy
import charts
import i18n
import learning
import prefs
import queries
import ui
from i18n import t
from pulse.core.config import ROOT

# ----------------------------------------------------------------------------- the data lifecycle (lineage)
# Colours by data-lifecycle stage (Fundamentals of Data Engineering). Storage is not a column: every layer is stored.
STAGES = ["generation", "ingestion", "storage", "transformation", "serving", "undercurrents"]
STAGE_COLOR = {"generation": "#6B7A8F", "ingestion": "#B5651D", "transformation": "#2F6FDE", "storage": "#0F9BB0",
               "serving": "#E08A00", "consumer": "#1E9E6A", "agent": "#7B4BC4", "undercurrents": "#C3272E"}

# Every table drawn in the Sankey: (node id, data stage, Academy page, Academy section that explains it).
TABLES = [
    ("files.events", "generation", "academy_foundations", "sources_ingestion"),
    ("files.gkg", "generation", "academy_foundations", "sources_ingestion"),
    ("ref.semantics", "generation", "academy_ontology", "semantic_layer"),
    ("meta.ingest_log", "ingestion", "academy_foundations", "quality"),
    ("bronze.events", "ingestion", "academy_foundations", "medallion"),
    ("bronze.gkg", "ingestion", "academy_foundations", "medallion"),
    ("silver.events", "transformation", "academy_foundations", "medallion"),
    ("silver.articles", "transformation", "academy_foundations", "medallion"),
    ("silver.article_themes", "transformation", "academy_ontology", "semantic_layer"),
    ("silver.article_countries", "transformation", "academy_foundations", "medallion"),
    ("gold.fct_events_daily", "serving", "academy_foundations", "modelling"),
    ("gold.fct_event_sources", "serving", "academy_foundations", "modelling"),
    ("gold.fct_articles", "serving", "academy_foundations", "modelling"),
    ("gold.bridge_article_domain", "serving", "academy_foundations", "modelling"),
    ("gold.bridge_article_subtopic", "serving", "academy_foundations", "modelling"),
    ("gold.bridge_article_country", "serving", "academy_foundations", "modelling"),
    ("gold.fct_topic_daily", "serving", "academy_foundations", "history_forecast"),
    ("gold.fct_country_daily", "serving", "academy_foundations", "history_forecast"),
    ("gold.topic_outlook", "serving", "academy_foundations", "history_forecast"),
]
# How data moves, written to match 4-pipelines/duckdb/*.sql and src/pulse/pipelines/*.py (the lineage).
FLOWS = [
    ("files.events", "bronze.events"), ("files.gkg", "bronze.gkg"),
    ("files.events", "meta.ingest_log"), ("files.gkg", "meta.ingest_log"),
    ("bronze.events", "silver.events"), ("bronze.gkg", "silver.articles"),
    ("silver.articles", "silver.article_themes"), ("silver.articles", "silver.article_countries"),
    ("silver.events", "gold.fct_events_daily"), ("silver.events", "gold.fct_event_sources"),
    ("silver.articles", "gold.fct_articles"), ("silver.article_themes", "gold.bridge_article_domain"),
    ("silver.article_themes", "gold.bridge_article_subtopic"), ("silver.article_countries", "gold.bridge_article_country"),
    ("ref.semantics", "gold.bridge_article_domain"), ("ref.semantics", "gold.bridge_article_subtopic"),
    ("gold.fct_articles", "gold.fct_topic_daily"), ("gold.bridge_article_domain", "gold.fct_topic_daily"),
    ("gold.bridge_article_country", "gold.fct_country_daily"), ("gold.fct_topic_daily", "gold.topic_outlook"),
]
# Who reads which table: app pages (views/<page>.py) and agents (5-agents/prompts/<agent>.md).
CONSUMERS = {
    "page.feed": ["gold.fct_articles", "gold.bridge_article_subtopic", "gold.fct_topic_daily"],
    "page.explore": ["gold.fct_articles", "gold.bridge_article_domain"],
    "page.knowledge_graph": ["gold.fct_articles", "silver.article_themes"],
    "page.world_map": ["gold.fct_country_daily"],
    "page.trends": ["gold.fct_topic_daily"],
    "page.outlook": ["gold.topic_outlook"],
    "page.events_radar": ["gold.fct_events_daily", "gold.fct_event_sources"],
    "page.data_trust": ["meta.ingest_log"],
    "agent.analyst": ["gold.fct_articles", "gold.bridge_article_domain", "gold.bridge_article_country"],
    "agent.briefing": ["gold.fct_articles"],
    "agent.pipeline-ops": ["meta.ingest_log"],
}
# Where each data stage is explained in the Academy (used by the bridge's drill-through).
STAGE_SECTION = {"generation": ("academy_foundations", "sources_ingestion"),
                 "ingestion": ("academy_foundations", "sources_ingestion"), "storage": ("academy_foundations", "medallion"),
                 "transformation": ("academy_foundations", "modelling"),
                 "serving": ("academy_ontology", "semantic_layer"), "undercurrents": ("academy_foundations", "quality")}
AGENT_PAGE = {"analyst": "ask_analyst", "briefing": "daily_briefing", "pipeline-ops": "chaos_ops"}
BUILDERS = {"files.events": "src/pulse/pipelines/fetch.py", "files.gkg": "src/pulse/pipelines/fetch.py",
            "ref.semantics": "3-semantics/domains.yaml", "meta.ingest_log": "src/pulse/pipelines/ingest.py",
            "bronze.events": "src/pulse/pipelines/ingest.py", "bronze.gkg": "src/pulse/pipelines/ingest.py"}

# ----------------------------------------------------------------------------- the agentic development lifecycle
# (stage, evidence files, Academy page, section, app page that shows it or None)
RING = [
    ("specify", ["1-specs/spec.md", "1-specs/constitution.md", "1-specs/traceability.md"], "academy_specs",
     "requirements_basics", None),
    ("plan", ["1-specs/plan.md", "1-specs/bmad-mapping.md"], "academy_specs", "spec_driven", "learn"),
    ("build", ["1-specs/tasks.md", "4-pipelines/duckdb/30_gold.sql", "src/pulse/agents/team.py"], "academy_agents",
     "coding_agents", None),
    ("evaluate", ["5-agents/evals/cases.yaml", "src/pulse/agents/evals.py", "tests/test_pipeline.py"], "academy_agents",
     "safety_evals", None),
    ("guard", ["src/pulse/agents/guardrails.py", "src/pulse/agents/harness.py"], "academy_harness", "checkpoints", "chaos_ops"),
    ("deploy", ["run.py", "databricks.yml", "7-platforms/databricks/resources/job.yml"], "academy_foundations",
     "platforms", "feed"),
    ("observe", ["2-contracts/README.md", "src/pulse/contracts/quality.py"], "academy_contracts", "checks", "data_trust"),
    ("improve", ["8-ops/README.md", "src/pulse/ops/chaos.py"], "academy_harness", "incidents", "chaos_ops"),
]
# The bridge: how strongly each agentic stage acts on each data stage (2 = core, 1 = supports). Text in the locale file.
BRIDGE = {
    "specify": {"generation": 1, "ingestion": 2, "storage": 1, "transformation": 2, "serving": 2, "undercurrents": 1},
    "plan": {"storage": 2, "transformation": 2, "serving": 1, "undercurrents": 1},
    "build": {"ingestion": 1, "transformation": 2, "serving": 2},
    "evaluate": {"transformation": 1, "serving": 2, "undercurrents": 1},
    "guard": {"ingestion": 2, "serving": 2, "undercurrents": 2},
    "deploy": {"ingestion": 1, "storage": 2, "serving": 2, "undercurrents": 1},
    "observe": {"ingestion": 2, "transformation": 1, "serving": 1, "undercurrents": 2},
    "improve": {"ingestion": 2, "transformation": 1, "undercurrents": 2},
}


def text_color() -> str:
    """Label colour that reads on the page background (charts.base() sets it for text, Sankey labels need it too)."""
    return "#E6E6E6" if prefs.is_dark() else "#262730"


def arrow(back: bool = False) -> str:
    """'→' (or '←' for a reverse link), mirrored in Arabic so the arrow still points from the first item to the second."""
    return "←" if back != i18n.is_rtl() else "→"


def esc(value: Any) -> str:
    """HTML-escape a value for a tooltip."""
    return html.escape(str(value))


def section_link(page: str, section: str) -> None:
    """A link to one Academy section, labelled 'Page › Section'."""
    label = f"{t(f'common.nav.{page}')} › {learning.section_title(page, section)}"
    learning.page_link(page, label, section=section, icon=":material/school:")


# ----------------------------------------------------------------------------- live numbers
@st.cache_data(show_spinner=False)
def table_rows(stamp: tuple[int, int]) -> dict[str, int]:
    """Row count of every table in the warehouse, plus the two GDELT feeds (rows loaded from their files)."""
    sizes = queries.run("SELECT schema_name || '.' || table_name AS name, estimated_size AS n FROM duckdb_tables()")
    rows = dict(zip(sizes["name"], sizes["n"].astype(int), strict=True))
    for name in [n for n, *_ in TABLES if n.startswith(("bronze.", "silver.", "gold.", "meta."))]:
        rows[name] = int(queries.run(f"SELECT COUNT(*) AS n FROM {name}")["n"].iloc[0])   # exact (names are ours)
    feeds = queries.run("SELECT feed, COUNT(*) AS files, SUM(rows_loaded) AS n FROM meta.ingest_log GROUP BY feed")
    for feed, n in zip(feeds["feed"], feeds["n"], strict=True):
        rows[f"files.{feed}"] = int(n or 0)
    rows["ref.semantics"] = sum(v for k, v in rows.items() if k.startswith("ref."))
    return rows


def sql_files() -> dict[str, str]:
    """Which file creates which table, read from the CREATE statements, so a renamed file shows up here."""
    found = dict(BUILDERS)
    for path in sorted((ROOT / "4-pipelines" / "duckdb").glob("*.sql")) + sorted((ROOT / "src/pulse/pipelines").glob("*.py")):
        for table in re.findall(r"CREATE OR REPLACE TABLE ([a-z]+\.[a-z_]+)", path.read_text(encoding="utf-8")):
            found.setdefault(table, str(path.relative_to(ROOT)))
    return found


@st.cache_data(show_spinner=False)
def evidence(stamp: tuple[int, int]) -> dict[str, Any]:
    """Numbers for the ring, counted in the repository files (cheap: a few regular expressions)."""
    spec, plan, tasks = (academy.read(f"1-specs/{name}.md") for name in ("spec", "plan", "tasks"))
    cases = (yaml.safe_load(academy.read("5-agents/evals/cases.yaml")) or {}).get("cases", [])
    team = academy.read("src/pulse/agents/team.py")
    tests = sum(len(re.findall(r"^def test_", p.read_text(encoding="utf-8"), re.M)) for p in (ROOT / "tests").glob("test_*.py"))
    dq = queries.run("SELECT passed FROM meta.dq_results")
    files = queries.run("SELECT status FROM meta.ingest_log")
    risks = re.findall(r"\b(READ|WRITE|EXTERNAL), \w+\)", team)
    return {
        "fr": len(set(re.findall(r"\*\*FR-\d+", spec))), "nfr": len(set(re.findall(r"\*\*NFR-\d+", spec))),
        "decisions": len(re.findall(r"^\| D\d+ ", plan, re.M)),
        "tasks_done": len(re.findall(r"^\s*- \[[xX]\]", tasks, re.M)), "tasks": len(re.findall(r"^\s*- \[[ xX]\]", tasks, re.M)),
        "cases": len(cases), "tests": tests,
        "safety": sum(1 for c in cases if c.get("fault") or c.get("expect_guardrail") or c.get("kind") == "sql_guard"),
        "read": risks.count("READ"), "write": risks.count("WRITE"), "external": risks.count("EXTERNAL"),
        "pages": len(list((ROOT / "6-apps/newsroom/views").glob("*.py"))),
        "dbx": len(list((ROOT / "7-platforms/databricks/resources").glob("*.yml"))),
        "checks": len(dq), "passed": int(dq["passed"].sum()),
        "files": len(files), "loaded": int((files["status"] == "loaded").sum()),
        "runbooks": len(list((ROOT / "8-ops/runbooks").glob("*.md"))),
        "faults": len(re.findall(r'^    "[a-z_]+":', academy.read("src/pulse/ops/chaos.py"), re.M)),
        "contracts": len(list((ROOT / "2-contracts").glob("*.yaml"))),
    }


def checks_for(dq: pd.DataFrame, node: str) -> pd.DataFrame:
    """Contract checks that belong to one node: their id starts with the table name (ingest checks -> the ledger)."""
    if node == "meta.ingest_log":
        return dq[dq.layer == "ingest"]
    return dq[dq.id.str.startswith(node + ".")]


# ----------------------------------------------------------------------------- 1. data lifecycle: the Sankey
def node_label(node: str) -> str:
    """What the reader sees on a node: table names stay as they are (they are code), pages and agents translated."""
    kind, _, name = node.partition(".")
    if kind == "page":
        return t(f"common.nav.{name}")
    if kind == "agent":
        return t(f"lifecycle.agents.{name}")
    if kind == "files":
        return t(f"lifecycle.data.files_{name}")
    if node == "ref.semantics":
        return t("lifecycle.data.semantics")
    return node


def sankey_options(rows: dict[str, int], dq: pd.DataFrame, built_by: dict[str, str]) -> dict[str, Any]:
    """Sankey of the lineage. Band width grows with the square root of the rows that flow (the smaller side),
    so a 56-row ledger stays visible next to a 265,750-row table; the tooltips give the exact counts."""
    stage_of = {n: s for n, s, *_ in TABLES}
    nodes = []
    for node, stage, *_ in TABLES:
        checks = checks_for(dq, node)
        bad = int((~checks.passed).sum())
        lines = [f"<b>{esc(node_label(node))}</b>", t("lifecycle.data.tip_rows", n=f"{rows.get(node, 0):,}"),
                 t("lifecycle.data.tip_stage", stage=t(f"lifecycle.stages.{stage}.name")),
                 t("lifecycle.data.tip_file", file=esc(built_by.get(node, "-")))]
        if len(checks):
            verdict = "✅" if bad == 0 else "⚠️"
            lines.append(f"{verdict} " + t("lifecycle.data.tip_checks", n=f"{len(checks) - bad}/{len(checks)}"))
        lines.append(f"<i>{t('lifecycle.data.tip_click')}</i>")
        nodes.append({"name": node, "id": node, "kind": "table",
                      "label": {"formatter": node_label(node) + (" ⚠️" if bad else "")},
                      "itemStyle": {"color": STAGE_COLOR[stage], "borderColor": "#C3272E" if bad else STAGE_COLOR[stage],
                                    "borderWidth": 3 if bad else 1},
                      "tooltip": {"formatter": "<br/>".join(lines)}})
    for node, reads in CONSUMERS.items():
        kind = node.split(".")[0]
        tip = [f"<b>{esc(node_label(node))}</b>", t(f"lifecycle.data.tip_{kind}"),
               t("lifecycle.data.tip_reads", tables=", ".join(reads)), f"<i>{t('lifecycle.data.tip_click')}</i>"]
        nodes.append({"name": node, "id": node, "kind": kind, "label": {"formatter": node_label(node)},
                      "itemStyle": {"color": STAGE_COLOR["agent" if kind == "agent" else "consumer"]},
                      "tooltip": {"formatter": "<br/>".join(tip)}})

    def width(n: int) -> float:
        return round(math.sqrt(max(n, 1)), 1)

    links = []
    for src, dst in FLOWS:
        tip = f"{esc(node_label(src))} {arrow()} {esc(node_label(dst))}<br/>" + t(
            "lifecycle.data.tip_flow", a=f"{rows.get(src, 0):,}", b=f"{rows.get(dst, 0):,}")
        flow = min(rows.get(src, 0), rows.get(dst, 0))
        links.append({"source": src, "target": dst, "value": width(flow), "tooltip": {"formatter": tip},
                      "lineStyle": {"color": STAGE_COLOR[stage_of[dst]], "opacity": 0.25}})
    for node, reads in CONSUMERS.items():
        for src in reads:
            tip = f"{esc(node_label(node))} {arrow(back=True)} {esc(src)}"
            links.append({"source": src, "target": node, "value": width(rows.get(src, 0)) / 3,
                          "tooltip": {"formatter": tip}, "lineStyle": {"color": "source", "opacity": 0.2}})
    series = {"type": "sankey", "data": nodes, "links": links, "left": 10, "right": 150, "top": 10, "bottom": 10,
              "nodeWidth": 14, "nodeGap": 9, "nodeAlign": "justify", "layoutIterations": 64, "draggable": True,
              "emphasis": {"focus": "adjacency"},
              "label": {"color": text_color(), "fontSize": 11},
              "lineStyle": {"curveness": 0.5}}
    return charts.base(tooltip={**charts.base()["tooltip"], "trigger": "item"}, series=[series])


def stage_strip() -> None:
    """The five data-lifecycle stages as coloured chips: the key to the Sankey colours."""
    cols = st.columns(5)
    for col, stage in zip(cols, STAGES[:5], strict=True):
        color = STAGE_COLOR[stage]
        col.markdown(f"<div style='border-top:4px solid {color};padding-top:4px'><b>{t(f'lifecycle.stages.{stage}.name')}"
                     f"</b><br/><small>{t(f'lifecycle.stages.{stage}.here')}</small></div>", unsafe_allow_html=True)
    st.caption(t("lifecycle.data.legend"))


def undercurrents(ev: dict[str, Any]) -> None:
    """The undercurrents under every stage, each with a live number from the repository."""
    st.markdown(f"**{t('lifecycle.under.title')}**")
    items = [("security", t("lifecycle.under.security_n", read=ev["read"], external=ev["external"]), "academy_harness",
              "checkpoints"),
             ("quality", t("lifecycle.under.quality_n", n=f"{ev['passed']}/{ev['checks']}"), "academy_contracts", "checks"),
             ("orchestration", t("lifecycle.under.orchestration_n", n=ev["dbx"]), "academy_foundations", "orchestration"),
             ("ops", t("lifecycle.under.ops_n", runbooks=ev["runbooks"], faults=ev["faults"]), "academy_harness", "incidents"),
             ("governance", t("lifecycle.under.governance_n", n=ev["contracts"]), "academy_ontology", "semantic_layer")]
    for col, (key, number, page, section) in zip(st.columns(len(items)), items, strict=True):
        with col.container(border=True):
            st.markdown(f"**{t(f'lifecycle.under.{key}')}**")
            st.markdown(f"#### {number}")
            st.caption(t(f"lifecycle.under.{key}_what"))
            section_link(page, section)


def data_details(node: str, rows: dict[str, int], dq: pd.DataFrame, built_by: dict[str, str]) -> None:
    """Drill-through panel for one Sankey node: rows, the file that builds it, its checks, where to learn more."""
    with st.container(border=True):
        st.markdown(f"#### {node_label(node)}")
        kind, _, name = node.partition(".")
        if kind in ("page", "agent"):
            st.markdown(t(f"lifecycle.data.tip_{kind}") + "  \n" + t("lifecycle.data.tip_reads", tables=", ".join(
                f"`{r}`" for r in CONSUMERS[node])))
            target = name if kind == "page" else AGENT_PAGE[name]
            learning.page_link(target, t("lifecycle.open_page", page=t(f"common.nav.{target}")), icon=":material/open_in_new:")
            if kind == "agent":
                st.markdown(academy.file_link(f"5-agents/prompts/{name}.md"))
                section_link("academy_agents", "agents_in_demo")
            return
        stage, page, section = next((s, p, sec) for n, s, p, sec in TABLES if n == node)
        checks = checks_for(dq, node)
        c1, c2, c3 = st.columns(3)
        c1.metric(t("lifecycle.data.rows"), f"{rows.get(node, 0):,}")
        c2.metric(t("lifecycle.data.stage"), t(f"lifecycle.stages.{stage}.name"))
        c3.metric(t("lifecycle.data.checks"), f"{int(checks.passed.sum())}/{len(checks)}" if len(checks) else "-")
        st.markdown(t("lifecycle.data.built_by") + " " + academy.file_link(built_by.get(node, "README.md")))
        if len(checks):
            frame = checks[["id", "severity", "passed", "bad", "description"]]
            st.dataframe(frame, hide_index=True, width="stretch",
                         column_config={"passed": st.column_config.CheckboxColumn(t("lifecycle.data.passed"))})
        else:
            st.caption(t("lifecycle.data.no_checks"))
        users = [c for c, reads in CONSUMERS.items() if node in reads]
        if users:
            st.caption(t("lifecycle.data.read_by", who=", ".join(node_label(u) for u in users)))
        section_link(page, section)


# ----------------------------------------------------------------------------- 2. agentic lifecycle: the ring
def ring_numbers(ev: dict[str, Any]) -> dict[str, str]:
    """The live number shown under each stage of the ring."""
    return {
        "specify": t("lifecycle.ring.n_specify", fr=ev["fr"], nfr=ev["nfr"]),
        "plan": t("lifecycle.ring.n_plan", n=ev["decisions"]),
        "build": t("lifecycle.ring.n_build", n=f"{ev['tasks_done']}/{ev['tasks']}"),
        "evaluate": t("lifecycle.ring.n_evaluate", cases=ev["cases"], tests=ev["tests"]),
        "guard": t("lifecycle.ring.n_guard", n=ev["safety"], external=ev["external"]),
        "deploy": t("lifecycle.ring.n_deploy", pages=ev["pages"], dbx=ev["dbx"]),
        "observe": t("lifecycle.ring.n_observe", n=f"{ev['passed']}/{ev['checks']}"),
        "improve": t("lifecycle.ring.n_improve", runbooks=ev["runbooks"], faults=ev["faults"]),
    }


def ring_options(numbers: dict[str, str]) -> dict[str, Any]:
    """Eight stages on a circle, arrows from each to the next and from improve back to specify."""
    n = len(RING)
    nodes, links = [], []
    for i, (stage, files, *_) in enumerate(RING):
        angle = math.pi / 2 - 2 * math.pi * i / n                     # start at the top, go clockwise
        name = t(f"lifecycle.ring.{stage}.name")
        tip = (f"<b>{i + 1}. {esc(name)}</b><br/>{t(f'lifecycle.ring.{stage}.what')}<br/><b>{numbers[stage]}</b><br/>"
               + t("lifecycle.ring.tip_files", files=esc(", ".join(files))) + f"<br/><i>{t('lifecycle.data.tip_click')}</i>")
        nodes.append({"name": name, "id": stage, "x": 100 * math.cos(angle), "y": -100 * math.sin(angle),
                      "symbolSize": 108, "itemStyle": {"color": charts.PALETTE[i % len(charts.PALETTE)]},
                      "label": {"formatter": f"{name}\n{numbers[stage]}"},
                      "tooltip": {"formatter": tip}})
        links.append({"source": i, "target": (i + 1) % n})
    series = {"type": "graph", "layout": "none", "data": nodes, "links": links, "roam": False,
              "edgeSymbol": ["none", "arrow"], "edgeSymbolSize": 12, "left": "22%", "right": "22%", "top": 70, "bottom": 70,
              "lineStyle": {"width": 3, "curveness": 0.25, "opacity": 0.6, "color": "#8A8F98"},
              "label": {"show": True, "position": "inside", "color": "#FFFFFF", "fontSize": 11, "fontWeight": "bold",
                        "lineHeight": 15},   # no width: line breaks come only from the "\n" (Arabic must not break mid-word)
              "emphasis": {"scale": 1.15, "focus": "self"}}
    center = {"type": "text", "left": "center", "top": "middle",
              "style": {"text": t("lifecycle.ring.center"), "fill": text_color(), "fontSize": 15, "fontWeight": "bold",
                        "textAlign": "center"}}
    return charts.base(series=[series], graphic=[center])


def ring_details(stage: str, numbers: dict[str, str]) -> None:
    """Drill-through panel for one ring stage: what happens, the evidence files, where to read and see more."""
    _, files, page, section, app_page = next(r for r in RING if r[0] == stage)
    with st.container(border=True):
        st.markdown(f"#### {t(f'lifecycle.ring.{stage}.name')} · {numbers[stage]}")
        st.markdown(t(f"lifecycle.ring.{stage}.what"))
        st.markdown(t(f"lifecycle.ring.{stage}.here"))
        st.markdown(f"**{t('lifecycle.ring.evidence')}** " + " · ".join(academy.file_link(f) for f in files))
        section_link(page, section)
        if app_page:
            label = t("lifecycle.open_page", page=t(f"common.nav.{app_page}"))
            learning.page_link(app_page, label, icon=":material/open_in_new:")


# ----------------------------------------------------------------------------- 3. the bridge
def bridge_options() -> dict[str, Any]:
    """Heatmap: agentic stages (rows) x data stages (columns); colour = how strongly one acts on the other."""
    agentic = [r[0] for r in RING]
    shade = {1: "#F2B8BB", 2: "#C3272E"} if not prefs.is_dark() else {1: "#6E2A2E", 2: "#C3272E"}
    data = []
    for y, stage in enumerate(agentic):
        for x, dstage in enumerate(STAGES):
            level = BRIDGE[stage].get(dstage, 0)
            if not level:
                continue
            tip = (f"<b>{esc(t(f'lifecycle.ring.{stage}.name'))} {arrow()} {esc(t(f'lifecycle.stages.{dstage}.name'))}</b><br/>"
                   + t(f"lifecycle.bridge.cells.{stage}.{dstage}"))
            data.append({"value": [x, y, level], "id": f"{stage}|{dstage}", "itemStyle": {"color": shade[level]},
                         "label": {"show": True, "formatter": "●●" if level == 2 else "●",
                                   "color": "#FFFFFF" if level == 2 or prefs.is_dark() else "#7A1A1F"},
                         "tooltip": {"formatter": tip}})
    dark = prefs.is_dark()
    stripes = ["rgba(255,255,255,0.03)", "rgba(255,255,255,0.07)"] if dark else ["rgba(0,0,0,0.02)", "rgba(0,0,0,0.05)"]
    axis = {"axisLabel": {"color": text_color(), "fontSize": 12, "interval": 0},   # show every label
            "axisTick": {"show": False},
            "splitArea": {"show": True, "areaStyle": {"color": stripes}}, "axisLine": {"show": False}}
    return charts.base(
        grid={"left": 130, "right": 20, "top": 40, "bottom": 20},
        xAxis={"type": "category", "position": "top", "data": [t(f"lifecycle.stages.{s}.name") for s in STAGES], **axis},
        yAxis={"type": "category", "inverse": True, "data": [t(f"lifecycle.ring.{s}.name") for s in agentic], **axis},
        series=[{"type": "heatmap", "data": data, "itemStyle": {"borderColor": "transparent", "borderWidth": 3},
                 "emphasis": {"itemStyle": {"shadowBlur": 8}}}])


# ============================================================================= the page
st.title(t("lifecycle.title"))
ui.lesson(t("lifecycle.lesson_tag"), t("lifecycle.lesson"))

stamp = queries.warehouse_stamp()
rows = table_rows(stamp)
dq = queries.run("SELECT id, contract, layer, severity, passed, bad, description FROM meta.dq_results")
ev = evidence(stamp)
built_by = sql_files()

# The headline numbers: one row that already tells the whole story.
k = st.columns(6)
k[0].metric(t("lifecycle.kpi.files"), f"{ev['loaded']}/{ev['files']}", help=t("lifecycle.kpi.files_help"))
k[1].metric(t("lifecycle.kpi.articles"), f"{rows.get('gold.fct_articles', 0):,}", help=t("lifecycle.kpi.articles_help"))
k[2].metric(t("lifecycle.kpi.checks"), f"{ev['passed']}/{ev['checks']}", help=t("lifecycle.kpi.checks_help"))
k[3].metric(t("lifecycle.kpi.fr"), ev["fr"], help=t("lifecycle.kpi.fr_help"))
k[4].metric(t("lifecycle.kpi.tasks"), f"{ev['tasks_done']}/{ev['tasks']}", help=t("lifecycle.kpi.tasks_help"))
k[5].metric(t("lifecycle.kpi.evals"), ev["cases"], help=t("lifecycle.kpi.evals_help"))

# ----------------------------------------------------------------------------- 1
st.header(t("lifecycle.data.title"), divider="red")
st.markdown(t("lifecycle.data.intro"))
stage_strip()
clicked = charts.show(sankey_options(rows, dq, built_by), key="lc_sankey", height=640)
if clicked and (clicked.get("data") or {}).get("id"):
    st.session_state["lc_node"] = clicked["data"]["id"]
node = st.session_state.get("lc_node")
if node in dict.fromkeys([n for n, *_ in TABLES] + list(CONSUMERS)):
    data_details(node, rows, dq, built_by)
else:
    st.info(t("lifecycle.data.pick"), icon=":material/touch_app:")
undercurrents(ev)

# ----------------------------------------------------------------------------- 2
st.header(t("lifecycle.ring.title"), divider="red")
st.markdown(t("lifecycle.ring.intro"))
numbers = ring_numbers(ev)
picked = charts.show(ring_options(numbers), key="lc_ring", height=560)
if picked and (picked.get("data") or {}).get("id"):
    st.session_state["lc_stage"] = picked["data"]["id"]
ring_details(st.session_state.get("lc_stage", "specify"), numbers)

# ----------------------------------------------------------------------------- 3
st.header(t("lifecycle.bridge.title"), divider="red")
st.markdown(t("lifecycle.bridge.intro"))
cell = charts.show(bridge_options(), key="lc_bridge", height=420)
if cell and (cell.get("data") or {}).get("id"):
    st.session_state["lc_cell"] = cell["data"]["id"]
stage, dstage = st.session_state.get("lc_cell", "guard|ingestion").split("|")
with st.container(border=True):
    st.markdown(f"#### {t(f'lifecycle.ring.{stage}.name')} {arrow()} {t(f'lifecycle.stages.{dstage}.name')}")
    st.markdown(t(f"lifecycle.bridge.cells.{stage}.{dstage}"))
    left, right = st.columns(2)
    with left:
        ring_page, ring_section = next((p, s) for r, _, p, s, _ in RING if r == stage)
        section_link(ring_page, ring_section)
    with right:
        section_link(*STAGE_SECTION[dstage])
st.caption(t("lifecycle.bridge.legend"))
st.success(t("lifecycle.takeaway"), icon=":material/lightbulb:")
