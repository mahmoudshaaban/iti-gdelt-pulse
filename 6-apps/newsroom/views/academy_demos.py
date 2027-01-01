"""Academy 3, the two technical demos: how the laptop demo and the Databricks demo were built, step by step.

The user's rule for this page: the Streamlit Academy holds ALL the explanation of both demos. Databricks itself holds
only the implementation (bundle, Lakeflow SQL, notebooks, dashboard, Genie files). A reader of this page should
understand how each demo works and how it was built without opening a Databricks workspace.

How the page is built (read it top to bottom, like the page itself):
  header -> "My level" picker -> learning goals -> links to the Lifecycle page and the Project map
  -> "What runs where": an interactive ECharts map of every component, coloured by runtime (hover, click)
  -> six concept sections, each drawn by learning.concept() as three tabs (Beginner, Intermediate, Advanced),
     each followed by an expander "In this demo" with live tables, live code excerpts and the steps:
       two_runtimes      one product, two runtimes: two architecture diagrams and a side-by-side table
       laptop_demo       the laptop demo step by step, from `python run.py build` to Streamlit Cloud
       databricks_demo   the Databricks demo step by step, from the bundle to the job DAG
       status            what ran and what is next, with dates
       reproduce         the commands to run both demos yourself, and the Free Edition limits
       why_two           what a learner takes away from porting a data product
  -> exercises -> common mistakes -> takeaways -> quiz -> link to the next lesson

Golden rule of the Academy: nothing is copied by hand. Excerpts are read from the files on disk, counts are computed
(checks per engine, sample files, eval cases, faults, Unity pages), the dashboard's pages and widgets are read from its
.lvdash.json, the Genie questions from genie_agent.json, and the job graph is drawn from resources/job.yml.
All words live in locales/<en|ar|de>/academy_demos.yaml. Nothing here calls a model or Databricks: free and offline.
"""
from __future__ import annotations

import html
import json
from collections.abc import Callable
from typing import Any

import pandas as pd
import streamlit as st
import yaml

import academy
import charts
import i18n
import learning
import ui
from i18n import t, tl
from pulse.agents import evals
from pulse.contracts import quality
from pulse.core.config import SAMPLE_DIR
from pulse.ops.chaos import FAULTS

NS = "academy_demos"                                    # this page's locale namespace, and its id for learning.*
DBX = "7-platforms/databricks"                          # the Databricks track, relative to the repository root


def k(key: str, **values: Any) -> str:
    """Short form of t() for this page: k("map.title") == t("academy_demos.map.title")."""
    return t(f"{NS}.{key}", **values)


def kl(key: str) -> list[Any]:
    """Short form of tl() for this page's translated lists (bullets, steps, quiz questions)."""
    return tl(f"{NS}.{key}")


def section(section_id: str, live: Callable[[], None] | None = None) -> None:
    """One concept: the three level tabs from the locale file, then (optionally) its live part in an expander."""
    learning.concept(NS, section_id)
    if live is not None:
        with st.expander(k("live"), icon=":material/play_circle:"):
            live()


def step(number: int, step_id: str, body: Callable[[], None] | None = None) -> None:
    """One numbered step of a demo walk-through: a title, its explanation (markdown) and, optionally, live evidence."""
    with st.expander(f"{number} · {k(f'steps.{step_id}.title')}"):
        st.markdown(k(f"steps.{step_id}.body", **numbers()))
        if body is not None:
            body()


def files(paths: list[str]) -> None:
    """'Files involved' line: each path as a link to GitHub."""
    st.caption(k("files_involved") + " " + " · ".join(academy.file_link(p) for p in paths))


# ============================================================================= numbers read from the repository
@st.cache_data(show_spinner=False)
def check_counts() -> dict[str, Any]:
    """Checks per engine, computed from 2-contracts/ exactly as each runtime computes them (never typed in)."""
    every, dbx = quality.load_checks(), quality.load_checks("databricks")
    contracts = {c.contract for c in every}
    return {"laptop": len(every), "databricks": len(dbx), "contracts": len(contracts),
            "duckdb_only": sorted(contracts - {c.contract for c in dbx})}


def sample_files() -> int:
    """GDELT files in the committed sample (both feeds)."""
    return len(list(SAMPLE_DIR.glob("*/*.zip")))


def eval_cases() -> int:
    """Behaviour test cases of the agents and the SQL guard (5-agents/evals/cases.yaml), read by the real eval runner."""
    return len(evals.load_cases())


def numbers() -> dict[str, Any]:
    """Live counts that the step texts may quote as {laptop}, {databricks}, {contracts}, {files}, {faults}, {evals}."""
    counts = check_counts()
    return {"laptop": counts["laptop"], "databricks": counts["databricks"], "contracts": counts["contracts"],
            "files": sample_files(), "faults": len(FAULTS), "evals": eval_cases()}


def json_file(path: str) -> Any:
    """A JSON file of the repository, or {} when it is missing (a missing file must not break the lesson)."""
    text = academy.read(path)
    return json.loads(text) if text else {}


def job_spec() -> dict[str, Any]:
    """resources/job.yml as a dict: the two jobs, their parameters and tasks."""
    return (yaml.safe_load(academy.read(f"{DBX}/resources/job.yml")) or {}).get("resources", {}).get("jobs", {})


# ============================================================================= "what runs where" map
# One row per component: id (its label and text live in the locale file under map.nodes.<id>), runtime, the file
# that implements it, its status, and its place on the map (column = stage of the data flow, row = runtime lane).
# Status codes: tested (offline, on the laptop), ran (ran on Databricks Free Edition), deployed (deployed, not yet
# checked by eye), not_run (written, never run), pending (not built yet on Databricks: task T65).
LAPTOP, DATABRICKS, BOTH = "laptop", "databricks", "both"
COLORS = {LAPTOP: charts.PALETTE[1], BOTH: charts.PALETTE[2], DATABRICKS: charts.PALETTE[3]}
NODES: list[tuple[str, str, str, str, float, float]] = [
    # id               runtime     file                                         status     col  row
    ("run_py",         LAPTOP,     "run.py",                                    "tested",  7.0, 0.0),
    ("ingest",         LAPTOP,     "src/pulse/pipelines/ingest.py",             "tested",  1.0, 0.0),
    ("duckdb_sql",     LAPTOP,     "4-pipelines/duckdb/20_silver.sql",          "tested",  2.0, 0.0),
    ("forecast",       LAPTOP,     "src/pulse/pipelines/forecast.py",           "pending", 4.0, 0.0),
    ("streamlit",      LAPTOP,     "6-apps/newsroom/app.py",                    "tested",  5.0, 0.0),
    ("chaos",          LAPTOP,     "src/pulse/ops/chaos.py",                    "tested",  6.0, 0.0),
    ("evals",          LAPTOP,     "src/pulse/agents/evals.py",                 "tested",  6.0, 0.8),
    ("cloud",          LAPTOP,     "6-apps/newsroom/ui.py",                     "tested",  7.0, 0.8),
    ("sample",         BOTH,       "data/sample",                               "ran",     0.0, 1.9),
    ("specs",          BOTH,       "1-specs/spec.md",                           "tested",  0.0, 2.7),
    ("pulse",          BOTH,       "src/pulse/core/warehouse.py",               "ran",     1.0, 2.3),
    ("quality",        BOTH,       "src/pulse/contracts/quality.py",            "ran",     3.0, 1.9),
    ("contracts",      BOTH,       "2-contracts/silver.events.yaml",            "ran",     3.0, 2.7),
    ("semantics",      BOTH,       "3-semantics/ontology.yaml",                 "ran",     4.0, 2.3),
    ("agents",         BOTH,       "src/pulse/agents/team.py",                  "ran",     6.0, 2.3),
    ("setup",          DATABRICKS, f"{DBX}/notebooks/00_setup.py",              "ran",     0.0, 3.9),
    ("stage",          DATABRICKS, f"{DBX}/notebooks/10_stage_files.py",        "ran",     1.0, 3.9),
    ("lakeflow",       DATABRICKS, f"{DBX}/pipeline/02_silver.sql",             "ran",     2.0, 3.9),
    ("dq_notebook",    DATABRICKS, f"{DBX}/notebooks/20_quality.py",            "ran",     3.0, 3.9),
    ("metric_views",   DATABRICKS, f"{DBX}/notebooks/25_semantic_layer.py",     "ran",     4.0, 3.9),
    ("unity_ontology", DATABRICKS, f"{DBX}/notebooks/40_unity_ontology.py",     "not_run", 4.0, 4.7),
    ("ontobricks",     DATABRICKS, f"{DBX}/ontobricks/README.md",               "not_run", 3.0, 4.7),
    ("dashboard",      DATABRICKS, f"{DBX}/dashboard/gdelt_news_hub.lvdash.json", "deployed", 5.0, 3.9),
    ("genie",          DATABRICKS, f"{DBX}/genie/instructions.md",              "not_run", 5.0, 4.7),
    ("agents_nb",      DATABRICKS, f"{DBX}/notebooks/30_agents.py",             "ran",     6.0, 3.9),
    ("job",            DATABRICKS, f"{DBX}/resources/job.yml",                  "ran",     7.0, 3.9),
    ("bundle",         DATABRICKS, "databricks.yml",                            "ran",     7.0, 4.7),
]
EDGES = [("sample", "ingest"), ("sample", "stage"), ("pulse", "ingest"), ("pulse", "stage"), ("run_py", "ingest"),
         ("ingest", "duckdb_sql"), ("duckdb_sql", "quality"), ("duckdb_sql", "forecast"), ("forecast", "streamlit"),
         ("quality", "streamlit"), ("contracts", "quality"), ("specs", "contracts"), ("semantics", "duckdb_sql"),
         ("semantics", "setup"), ("semantics", "metric_views"), ("semantics", "unity_ontology"),
         ("semantics", "ontobricks"), ("agents", "streamlit"), ("agents", "evals"), ("agents", "agents_nb"),
         ("chaos", "ingest"), ("streamlit", "cloud"), ("setup", "stage"), ("stage", "lakeflow"),
         ("lakeflow", "dq_notebook"), ("quality", "dq_notebook"), ("dq_notebook", "metric_views"),
         ("metric_views", "dashboard"), ("metric_views", "genie"), ("lakeflow", "agents_nb"), ("job", "agents_nb"),
         ("bundle", "job")]
STATUS_BORDER = {"not_run": "dashed", "pending": "dashed", "deployed": "dotted"}   # honest at a glance
STATUS_SECTION = {"laptop": "laptop_demo", "both": "two_runtimes", "databricks": "databricks_demo"}


def node_tooltip(node_id: str, runtime: str, path: str, status: str) -> str:
    """The hover card of one map node: name, runtime, status, file. HTML is built here and escaped."""
    esc = html.escape
    return (f"<b>{esc(k(f'map.nodes.{node_id}.name'))}</b><br/>{esc(k(f'map.runtimes.{runtime}'))}"
            f" · {esc(k(f'map.status.{status}'))}<br/><code>{esc(path)}</code><br/>"
            f"<span style='opacity:.8'>{esc(k('map.click_hint'))}</span>")


def map_options() -> dict[str, Any]:
    """ECharts graph with fixed positions: three lanes (laptop, shared, Databricks), the data flow left to right."""
    rtl = i18n.is_rtl()
    data: list[dict[str, Any]] = []
    for runtime, row in ((LAPTOP, 0.4), (BOTH, 2.3), (DATABRICKS, 4.3)):        # lane titles, at the reading start
        data.append({"name": f"lane_{runtime}", "id": f"lane_{runtime}", "x": (8.2 if rtl else -1.2) * 150,
                     "y": row * 110, "symbolSize": 1, "itemStyle": {"color": "transparent"}, "tooltip": {"show": False},
                     "label": {"show": True, "formatter": k(f"map.runtimes.{runtime}"), "fontWeight": "bold",
                               "color": COLORS[runtime], "fontSize": 13, "position": "inside", "width": 120,
                               "overflow": "break"}})
    for node_id, runtime, path, status, col, row in NODES:
        x = (7.0 - col) if rtl else col                                         # Arabic: the flow runs right to left
        data.append({"name": k(f"map.nodes.{node_id}.name"), "id": node_id, "x": x * 150, "y": row * 110,
                     "symbolSize": 26, "value": status,
                     "itemStyle": {"color": COLORS[runtime], "borderColor": "#888", "borderWidth": 2,
                                   "borderType": STATUS_BORDER.get(status, "solid"),
                                   "opacity": 0.55 if status in STATUS_BORDER else 1},
                     "tooltip": {"formatter": node_tooltip(node_id, runtime, path, status)}})
    links = [{"source": a, "target": b} for a, b in EDGES]
    return charts.base(series=[{
        "type": "graph", "layout": "none", "roam": False, "data": data, "links": links,
        "edgeSymbol": ["none", "arrow"], "edgeSymbolSize": 7,
        "label": {"show": True, "position": "bottom", "fontSize": 10, "width": 86, "overflow": "break"},
        "lineStyle": {"color": "#999", "opacity": 0.5, "width": 1.2, "curveness": 0.08},
        "emphasis": {"focus": "adjacency", "lineStyle": {"width": 2.5, "opacity": 0.9}},
    }])


def what_runs_where() -> None:
    """The interactive map, a legend in words, and the details of the clicked component below it."""
    st.subheader(k("map.title"), anchor="map")
    st.caption(k("map.intro"))
    clicked = charts.show(map_options(), key="demos_map", height=540)
    node_id = str(((clicked or {}).get("data") or {}).get("id", ""))
    if node_id and not node_id.startswith("lane_"):
        st.session_state["demos_map_node"] = node_id
    legend = " · ".join(f":{c}-badge[{k(f'map.runtimes.{r}')}]" for r, c in
                        ((LAPTOP, "blue"), (BOTH, "green"), (DATABRICKS, "orange")))
    st.markdown(legend + "  \n" + k("map.legend"))
    chosen = st.session_state.get("demos_map_node")
    node = next((n for n in NODES if n[0] == chosen), None)
    if node is None:
        st.info(k("map.pick"), icon=":material/touch_app:")
        return
    node_id, runtime, path, status, _, _ = node
    with st.container(border=True):
        st.markdown(f"#### {k(f'map.nodes.{node_id}.name')}")
        st.markdown(f"**{k('map.runtime_label')}** {k(f'map.runtimes.{runtime}')} · "
                    f"**{k('map.status_label')}** {k(f'map.status.{status}')}")
        st.markdown(k(f"map.nodes.{node_id}.desc"))
        st.markdown(f"**{k('map.file_label')}** {academy.file_link(path)}")
        learning.page_link(NS, k("map.read_more"), section=STATUS_SECTION[runtime], icon=":material/arrow_downward:")


# ============================================================================= section 1: one product, two runtimes
def live_two_runtimes() -> None:
    """Both architectures, the side-by-side table, and the one interface that makes the port possible."""
    left, right = st.columns(2, gap="large")
    with left:
        learning.diagram(NS, "laptop_arch", height=420)
    with right:
        learning.diagram(NS, "databricks_arch", height=420)
    learning.table(NS, "side_by_side")
    academy.show_excerpt("src/pulse/core/warehouse.py", "class Warehouse(Protocol):", "def query", 5,
                         note=k("excerpts.protocol"))
    academy.show_excerpt("src/pulse/core/warehouse.py", "class SparkWarehouse:", None, 17,
                         note=k("excerpts.spark_wh"))


# ============================================================================= section 2: the laptop demo
def laptop_steps() -> None:
    """Ten steps, from one command to the public link. Each step shows real code or real counts."""
    counts = check_counts()
    step(1, "build", lambda: academy.show_excerpt("run.py", 'elif a.command == "build":', '"failing"', 14,
                                                  note=k("excerpts.build")))

    def bronze() -> None:
        st.metric(k("metrics.sample_files"), sample_files())
        academy.show_excerpt("src/pulse/pipelines/ingest.py", "def read_rows(", 'return "loaded"', 25,
                             note=k("excerpts.read_rows"))
    step(2, "bronze", bronze)

    def medallion() -> None:
        academy.show_excerpt("4-pipelines/duckdb/20_silver.sql", "CREATE OR REPLACE TABLE silver.events AS",
                             "SELECT * EXCLUDE (rn)", 34, note=k("excerpts.silver"))
        academy.show_excerpt("4-pipelines/duckdb/30_gold.sql", "CREATE OR REPLACE TABLE gold.bridge_article_domain", "HAVING", 12,
                             note=k("excerpts.gold"))
        files(["4-pipelines/duckdb/20_silver.sql", "4-pipelines/duckdb/30_gold.sql", "4-pipelines/duckdb/40_trends.sql"])
    step(3, "medallion", medallion)

    def checks() -> None:
        cols = st.columns(2, border=True)
        cols[0].metric(k("metrics.checks_laptop"), counts["laptop"])
        cols[1].metric(k("metrics.contracts"), counts["contracts"])
        academy.show_excerpt("src/pulse/contracts/quality.py", "def load_checks(", "for table in contract", 8,
                             note=k("excerpts.load_checks"))
    step(4, "checks", checks)
    step(5, "forecast", lambda: academy.show_excerpt("src/pulse/pipelines/forecast.py", "def holt(", "return out, sigma", 18,
                                                     note=k("excerpts.holt")))

    def pages() -> None:
        cols = st.columns(4)
        for col, (page, icon) in zip(cols, (("feed", ":material/newspaper:"), ("trends", ":material/trending_up:"),
                                            ("outlook", ":material/insights:"), ("data_trust", ":material/verified:")),
                                     strict=True):
            with col:
                learning.page_link(page, t(f"common.nav.{page}"), icon=icon)
    step(6, "pages", pages)
    step(7, "agents", lambda: academy.show_excerpt("src/pulse/apps/local.py", "def make_llm_factory",
                                                   "ScriptedLLM(agent_name)", 8, note=k("excerpts.llm")))

    def chaos() -> None:
        st.metric(k("metrics.faults"), len(FAULTS))
        academy.show_excerpt("src/pulse/ops/chaos.py", "FAULTS = {", "}", 9, note=k("excerpts.faults"))
        learning.page_link("chaos_ops", t("common.nav.chaos_ops"), icon=":material/science:")
    step(8, "chaos", chaos)
    step(9, "evals", lambda: st.metric(k("metrics.eval_cases"), eval_cases()))

    def cloud() -> None:
        academy.show_excerpt("6-apps/newsroom/ui.py", "# On the shared link", "os.environ.get", 5, note=k("excerpts.public"))
        academy.show_excerpt("src/pulse/apps/local.py", "def ensure_warehouse", "_READY.add(db)", 18,
                             note=k("excerpts.ensure"))
        st.caption(k("cloud_status", mode=k("cloud_on") if ui.PUBLIC_DEMO else k("cloud_off")))
    step(10, "cloud", cloud)


# ============================================================================= section 3: the Databricks demo
def dashboard_table() -> pd.DataFrame:
    """One row per dashboard page: its widgets by type and their titles, read from the .lvdash.json."""
    rows = []
    for page in json_file(f"{DBX}/dashboard/gdelt_news_hub.lvdash.json").get("pages", []):
        kinds: dict[str, int] = {}
        titles = []
        for item in page.get("layout", []):
            widget = item.get("widget", {})
            spec = widget.get("spec", {})
            kind = spec.get("widgetType") or ("text" if "multilineTextboxSpec" in widget else "other")
            kinds[kind] = kinds.get(kind, 0) + 1
            title = (spec.get("frame") or {}).get("title")
            if title:
                titles.append(title)
        rows.append([page.get("displayName", ""), len(page.get("layout", [])),
                     ", ".join(f"{n} {kind}" for kind, n in kinds.items()), "; ".join(titles)])
    return pd.DataFrame(rows, columns=kl("dashboard_columns"))


def job_mermaid() -> str:
    """The job graph, drawn from resources/job.yml: one block per task, an arrow per depends_on."""
    lines = ["flowchart LR"]
    for job_name, job in job_spec().items():
        lines.append(f'  subgraph {job_name}["{job_name}"]')
        for task in job.get("tasks", []):
            key = task["task_key"]
            what = k(f"job_tasks.{key}")
            lines.append(f'    {key}["{key}<br/>{what}"]')
        lines.append("  end")
        for task in job.get("tasks", []):
            for dep in task.get("depends_on", []):
                lines.append(f"  {dep['task_key']} --> {task['task_key']}")
    return "\n".join(lines)


def job_parameters() -> pd.DataFrame:
    """The parameters of the main job, with their defaults, read from resources/job.yml."""
    params = job_spec().get("gdelt_pulse_job", {}).get("parameters", [])
    return pd.DataFrame([[p["name"], str(p.get("default", "")), k(f"job_params.{p['name']}")] for p in params],
                        columns=kl("params_columns"))


def databricks_steps() -> None:
    """Eleven steps: bundle, setup, staging, Lakeflow, checks, metric views, agents, ontology, Genie, dashboard, job."""
    counts = check_counts()
    step(1, "bundle", lambda: academy.show_excerpt("databricks.yml", "variables:", "default: true", 40,
                                                   note=k("excerpts.bundle")))
    step(2, "setup", lambda: academy.show_excerpt(f"{DBX}/notebooks/00_setup.py", "try:", 'os.makedirs(f"{base}/sandbox"',
                                                  20, note=k("excerpts.setup")))

    def staging() -> None:
        academy.show_excerpt("src/pulse/platforms/spark_ingest.py", "def stage_file(", "return status", 15,
                             note=k("excerpts.stage"))
        files([f"{DBX}/notebooks/10_stage_files.py", "src/pulse/platforms/spark_ingest.py"])
    step(3, "staging", staging)

    def lakeflow() -> None:
        academy.show_excerpt(f"{DBX}/resources/pipeline.yml", "gdelt_pulse_pipeline:", "gkg_landing_path", 22,
                             note=k("excerpts.pipeline_yml"))
        academy.show_excerpt(f"{DBX}/pipeline/01_bronze.sql", "FROM (", "STREAM read_files", 5, note=k("excerpts.bronze"))
        academy.show_excerpt(f"{DBX}/pipeline/02_silver.sql", "CREATE OR REFRESH MATERIALIZED VIEW silver.events (",
                             "COMMENT", 10, note=k("excerpts.expectations"))
        academy.show_excerpt(f"{DBX}/pipeline/03_gold.sql", "CREATE OR REFRESH MATERIALIZED VIEW gold.bridge_article_domain",
                             "HAVING", 10, note=k("excerpts.gold_mv"))
        learning.table(NS, "sql_diff")
    step(4, "lakeflow", lakeflow)

    def checks() -> None:
        cols = st.columns(3, border=True)
        cols[0].metric(k("metrics.checks_databricks"), counts["databricks"])
        cols[1].metric(k("metrics.checks_laptop"), counts["laptop"])
        cols[2].metric(k("metrics.duckdb_only"), len(counts["duckdb_only"]))
        st.caption(k("checks_caption", contracts=", ".join(counts["duckdb_only"]) or "–"))
        academy.show_excerpt(f"{DBX}/notebooks/20_quality.py", "results = run_checks", 'print(f"checks passing', 10,
                             note=k("excerpts.dq_notebook"))
    step(5, "quality", checks)

    def metric_views() -> None:
        academy.show_excerpt("3-semantics/generated/metric_view.sql", "CREATE OR REPLACE VIEW", "dimensions:", 18,
                             note=k("excerpts.metric_view"))
        academy.show_excerpt(f"{DBX}/notebooks/25_semantic_layer.py", "SELECT region, MEASURE(event_count)",
                             "GROUP BY ALL", 3, note=k("excerpts.measure"))
    step(6, "metric_views", metric_views)
    step(7, "dbx_agents", lambda: academy.show_excerpt(f"{DBX}/notebooks/30_agents.py", "ctx = Context(", None, 8,
                                                   note=k("excerpts.context")))

    def ontology() -> None:
        pages = json_file("3-semantics/generated/unity_pages.json")
        st.metric(k("metrics.unity_pages"), len(pages) if isinstance(pages, list) else 0)
        academy.show_excerpt(f"{DBX}/notebooks/40_unity_ontology.py", "w = WorkspaceClient()", "resp.text", 8,
                             note=k("excerpts.unity"))
        files([f"{DBX}/ontobricks/README.md", "3-semantics/generated/gdelt.ttl"])
    step(8, "ontology", ontology)

    def genie() -> None:
        space = json_file(f"{DBX}/genie/genie_agent.json")
        questions = [q["question"][0] for q in space.get("config", {}).get("sample_questions", [])]
        tables = space.get("data_sources", {}).get("tables", [])
        cols = st.columns(2, border=True)
        cols[0].metric(k("metrics.genie_tables"), len(tables) + len(space.get("data_sources", {}).get("metric_views", [])))
        cols[1].metric(k("metrics.genie_questions"), len(questions))
        st.markdown(f"**{k('genie_questions')}**")
        st.markdown("\n".join(f"- {q}" for q in questions))
        academy.show_excerpt(f"{DBX}/genie/instructions.md", "Domains (", None, 1, note=k("excerpts.genie"))
        academy.show_excerpt(f"{DBX}/genie/example_queries.sql", "-- 1. What is the latest", "-- 2.", 10,
                             note=k("excerpts.genie_sql"))
    step(9, "genie", genie)

    def dashboard() -> None:
        st.dataframe(dashboard_table(), hide_index=True, width="stretch")
        st.caption(k("dashboard_caption"))
        files([f"{DBX}/dashboard/gdelt_news_hub.lvdash.json", f"{DBX}/resources/dashboard.yml",
               f"{DBX}/dashboard/README.md"])
    step(10, "dashboard", dashboard)

    def job() -> None:
        ui.mermaid(job_mermaid(), height=300)
        st.caption(k("job_caption"))
        st.dataframe(job_parameters(), hide_index=True, width="stretch")
    step(11, "job", job)


# ============================================================================= sections 4 to 6
def live_status() -> None:
    learning.table(NS, "status")
    counts = check_counts()
    st.caption(k("status_caption", n=counts["databricks"]))
    files(["TODO.md", f"{DBX}/README.md", "1-specs/tasks.md"])


def live_reproduce() -> None:
    """The commands (code, never translated) and the Free Edition limits."""
    left, right = st.columns(2, gap="large")
    with left:
        st.markdown(f"**{k('reproduce.laptop')}**")
        st.code("cd iti-gdelt-pulse\npython -m pip install -r requirements.txt\npython run.py build\npython run.py contracts\n"
                "python run.py evals\npython run.py chaos corrupt_zip\npython run.py triage\npython run.py chaos clear\n"
                "python run.py            # opens the app", language="bash")
    with right:
        st.markdown(f"**{k('reproduce.databricks')}**")
        st.code("databricks --version      # 1.x (0.267 is too old)\n"
                "databricks auth login --host https://<workspace>.cloud.databricks.com\n"
                "databricks bundle validate --var catalog=workspace\n"
                "databricks bundle deploy   --var catalog=workspace\n"
                "databricks bundle run gdelt_pulse_job --var catalog=workspace", language="bash")
    learning.table(NS, "free_edition")


def live_why() -> None:
    learning.table(NS, "lessons")
    academy.show_excerpt("2-contracts/gold.trends.yaml", "id: gold.trends", "engines:", 5, note=k("excerpts.engines"))


# ============================================================================= the page
academy.header(t("common.nav.academy_demos"), k("concept"), k("lesson"))
learning.level_picker()
academy.objectives(kl("goals"))
link_cols = st.columns(2)
with link_cols[0]:
    learning.page_link("lifecycle", k("link_lifecycle"), icon=":material/autorenew:")
with link_cols[1]:
    learning.page_link("learn", k("link_learn"), icon=":material/map:")

what_runs_where()

section("two_runtimes", live_two_runtimes)
section("laptop_demo")
laptop_steps()
section("databricks_demo")
databricks_steps()
section("status", live_status)
section("reproduce", live_reproduce)
section("why_two", live_why)

st.header(k("exercises.title"), anchor="exercises", divider="red")
for ex in kl("exercises.items"):
    with st.expander(ex["title"]):
        st.markdown(learning.level_badge(ex["level"]))    # level is a code value (beginner ...): same in every language
        st.markdown("\n".join(f"{i}. {s}" for i, s in enumerate(ex["steps"], 1)))

st.subheader(k("mistakes.title"))
for text in kl("mistakes.items"):
    academy.mistake(text)

academy.takeaways(kl("takeaways"))

st.header(k("quiz_ui.title"), anchor="quiz", divider="red")
st.caption(k("quiz_ui.intro"))
questions = kl("quiz")
score = academy.quiz("demos", questions)
st.caption(k("quiz_ui.score", score=score, total=len(questions)))

st.divider()
cols = st.columns(3)
with cols[0]:
    learning.page_link("lifecycle", k("link_lifecycle"), icon=":material/autorenew:")
with cols[1]:
    learning.page_link("learn", k("link_learn"), icon=":material/map:")
with cols[2]:
    learning.page_link("academy_foundations", k("next", page=t("common.nav.academy_foundations")),
                       icon=":material/arrow_forward:")
