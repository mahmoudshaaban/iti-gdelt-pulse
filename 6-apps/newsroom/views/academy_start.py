"""Academy 1, start here: how GDELT Pulse was built, end to end, in eleven steps.

Each step shows its goal, the files involved (linked to GitHub), a real excerpt read live from the repository,
a diagram and why the step matters. Pick a step with the selector; Previous / Next walk through them in order.
"""
from __future__ import annotations

import streamlit as st

import academy
import ui

academy.header("How we built it, end to end", "Start here",
               "From a requirement written in plain English to a dashboard and agents you can trust. "
               "Eleven steps, each one a folder of this repository.")

# ----------------------------------------------------------------------------- the Academy at a glance
st.markdown("This Academy is the self-study companion of the ITI session on **agentic data engineering**. "
            "Read the pages in order, try the interactive parts, then test yourself in the quiz.")
cols = st.columns(4)
LINKS = [("views/academy_foundations.py", "Data engineering foundations", ":material/layers:"),
         ("views/academy_ontology.py", "Ontologies & knowledge graphs", ":material/hub:"),
         ("views/academy_contracts.py", "Data contracts", ":material/handshake:"),
         ("views/academy_agents.py", "Agentic data engineering", ":material/smart_toy:"),
         ("views/academy_specs.py", "Requirements & spec-driven", ":material/checklist:"),
         ("views/learn.py", "Project map", ":material/map:"),
         ("views/academy_quiz.py", "Quiz & discussion", ":material/quiz:"),
         ("views/news_hub.py", "The finished product: News Hub", ":material/newspaper:")]
for i, (page, label, icon) in enumerate(LINKS):
    with cols[i % 4]:
        st.page_link(page, label=label, icon=icon)

st.divider()

# ----------------------------------------------------------------------------- the eleven steps
# One dict per step. `excerpt` = (file, start marker, end marker or None, max lines): read live from disk.
STEPS = [
    {"name": "Specs", "folder": "1-specs",
     "goal": "Write down WHAT we build and WHY before any code: a constitution, requirements with IDs and acceptance tests.",
     "files": ["1-specs/constitution.md", "1-specs/spec.md", "1-specs/plan.md", "1-specs/tasks.md"],
     "excerpt": ("1-specs/spec.md", "| **FR-01**", None, 3),
     "diagram": "flowchart LR\n  C[constitution] --> S[spec: FR / NFR] --> P[plan: decisions] --> T[tasks]\n"
                "  T --> K[code] --> Q[checks]\n  Q -. proves .-> S",
     "why": "Every requirement has an ID and a test. Later, when a check fails, you know which promise to the user broke."},
    {"name": "Contracts", "folder": "2-contracts",
     "goal": "Promise, per table, which columns exist and which rules hold. The checks are generated from the YAML.",
     "files": ["2-contracts/silver.events.yaml", "src/pulse/contracts/quality.py"],
     "excerpt": ("2-contracts/silver.events.yaml", "schema:", None, 16),
     "diagram": "flowchart LR\n  Y[contract YAML] --> G[quality.py generates SQL] --> R[(meta.dq_results)]\n"
                "  R --> A[Data trust page]\n  R --> O[pipeline-ops agent]",
     "why": "A contract is readable by people and executable by machines: one file, two audiences."},
    {"name": "Semantics", "folder": "3-semantics",
     "goal": "Define every business word and metric ONCE: classes, relationships, CAMEO codes, domains, regions, formulas.",
     "files": ["3-semantics/ontology.yaml", "3-semantics/domains.yaml", "3-semantics/regions.yaml",
               "src/pulse/semantics/ontology.py"],
     "excerpt": ("3-semantics/ontology.yaml", "  article_count:", None, 10),
     "diagram": "flowchart LR\n  O[ontology.yaml] --> R[ref.* tables] --> GD[gold dims]\n  O --> L[lookup_ontology tool]\n"
                "  O --> APP[app formulas]\n  O --> X[OWL, metric views]",
     "why": "If the app, the agent and the dashboard each define 'tone' on their own, they will disagree."},
    {"name": "Bronze", "folder": "src/pulse",
     "goal": "Copy every raw file exactly (all text) with its file name, and record each file in a ledger.",
     "files": ["src/pulse/pipelines/ingest.py", "src/pulse/core/gdelt.py", "2-contracts/meta.ingest_log.yaml"],
     "excerpt": ("src/pulse/pipelines/ingest.py", "def ingest_file", "return status", 25),
     "diagram": "flowchart LR\n  Z[zip file] --> L{already loaded?}\n  L -- yes --> SK[skipped]\n"
                "  L -- no --> RR[read_rows] --> B[(bronze)]\n  RR --> LOG[(meta.ingest_log)]",
     "why": "Raw stays raw: if silver has a bug, fix the SQL and rebuild. You never download again."},
    {"name": "Silver", "folder": "4-pipelines",
     "goal": "Type, clean and de-duplicate: one row per event and one per article, lists unnested.",
     "files": ["4-pipelines/duckdb/20_silver.sql"],
     "excerpt": ("4-pipelines/duckdb/20_silver.sql", "ranked AS (", "WHERE rn = 1", 12),
     "diagram": "flowchart LR\n  B[(bronze text)] --> T[TRY_CAST, NULLIF] --> D[ROW_NUMBER, rn = 1] --> S[(silver)]",
     "why": "The same event arrives in several files. Without de-duplication every count is inflated."},
    {"name": "Gold", "folder": "4-pipelines",
     "goal": "Shape the data for questions: a star schema with facts, dimensions and bridge tables.",
     "files": ["4-pipelines/duckdb/30_gold.sql"],
     "excerpt": ("4-pipelines/duckdb/30_gold.sql", "CREATE OR REPLACE TABLE gold.fct_events_daily", "GROUP BY ALL", 16),
     "diagram": "flowchart LR\n  F[fct_articles] --- BD[bridge_article_domain] --- DD[dim_domain]\n"
                "  F --- BC[bridge_article_country] --- DC[dim_country]\n  E[fct_events_daily] --- DC\n"
                "  E --- DCA[dim_cameo_root]",
     "why": "Agents, the app and dashboards read gold only, so one tested layer serves every consumer."},
    {"name": "Quality", "folder": "src/pulse",
     "goal": "Run every contract check after every build and store the results where people and agents can read them.",
     "files": ["src/pulse/contracts/quality.py", "src/pulse/pipelines/build.py"],
     "excerpt": ("src/pulse/contracts/quality.py", "if p.get(\"required\"):", "\"The de-duplication step", 10),
     "diagram": "flowchart LR\n  B[build] --> C[run_checks] --> R[(meta.dq_results)]\n"
                "  R -->|bad = 0| P[pass]\n  R -->|bad > 0| F[fail + remedy]",
     "why": "A pipeline that runs is not a pipeline you can trust. Checks turn trust into a number."},
    {"name": "Agents", "folder": "5-agents",
     "goal": "Put a model in a loop with tools that declare their risk, a SQL guard and a human approval gate.",
     "files": ["src/pulse/agents/harness.py", "src/pulse/agents/team.py", "5-agents/prompts/analyst.md",
               "5-agents/evals/cases.yaml"],
     "excerpt": ("src/pulse/agents/harness.py", "def guard_sql", "return f\"SELECT * FROM", 18),
     "diagram": "flowchart LR\n  U[question] --> M[model] -->|tool call| H{harness checks risk}\n"
                "  H -->|READ| T[run tool] --> M\n  H -->|EXTERNAL| HU[human approves?]\n"
                "  M -->|final answer| A[answer + SQL + sources]",
     "why": "The model never touches the database. It can only ask; the harness decides."},
    {"name": "App", "folder": "6-apps",
     "goal": "Give people one place to use the data: filters, charts, agents and data health, all from gold.",
     "files": ["6-apps/newsroom/app.py", "6-apps/newsroom/queries.py", "6-apps/newsroom/filters.py", "6-apps/newsroom/ui.py"],
     "excerpt": ("6-apps/newsroom/queries.py", "def _cached_query", "con.close()", 10),
     "diagram": "flowchart LR\n  SB[sidebar filters] --> Q[queries.py: read-only, bound ?] --> W[(gold)]\n"
                "  Q --> V[views/*.py pages]",
     "why": "Read-only connections and bound parameters: a search box can never become a DROP TABLE."},
    {"name": "Databricks", "folder": "7-platforms",
     "goal": "Run the same contracts, semantics and agents on a lakehouse: Lakeflow pipeline, Unity Catalog, AI/BI, Genie.",
     "files": ["databricks.yml", "7-platforms/databricks/README.md", "7-platforms/databricks/pipeline/02_silver.sql"],
     "excerpt": ("7-platforms/databricks/pipeline/02_silver.sql", "CONSTRAINT event_id_present", None, 4),
     "diagram": "flowchart LR\n  S[stage_files] --> P[Lakeflow pipeline] --> Q[quality: same contracts] --> M[metric views]\n"
                "  M --> D[AI/BI dashboard]\n  M --> G[Genie]",
     "why": "If specs, contracts and semantics are files, the platform is a detail you can change."},
    {"name": "Ops", "folder": "8-ops",
     "goal": "Break things on purpose (chaos lab), and give every alarm a runbook that people and agents follow.",
     "files": ["8-ops/README.md", "8-ops/runbooks/corrupt_file.md", "src/pulse/ops/chaos.py"],
     "excerpt": ("8-ops/runbooks/corrupt_file.md", "**Confirm**", None, 7),
     "diagram": "flowchart LR\n  F[chaos fault] --> C[check fails] --> RB[runbook]\n"
                "  RB --> AG[ops agent proposes] --> H[human approves] --> OK[checks pass]",
     "why": "A data product is done when it fails safely and tells you what to do, not when it runs once."},
]
names = [f"{i}. {s['name']}" for i, s in enumerate(STEPS, 1)]

# Previous / Next buttons change the selector through session_state, before the widget is drawn.
if st.session_state.get("academy_step") not in names:     # first visit, or the selected step was clicked off
    st.session_state["academy_step"] = names[0]
step_index = names.index(st.session_state["academy_step"])


def go(delta: int) -> None:
    st.session_state["academy_step"] = names[(step_index + delta) % len(names)]


st.subheader("The journey, step by step")
st.segmented_control("Step", names, key="academy_step", label_visibility="collapsed")
step = STEPS[step_index]
st.progress((step_index + 1) / len(STEPS), text=f"Step {step_index + 1} of {len(STEPS)}: folder `{step['folder']}`")

with st.container(border=True):
    left, right = st.columns([5, 6], gap="large")
    with left:
        st.markdown(f"### {step['name']}")
        st.markdown(f"**Goal.** {step['goal']}")
        st.markdown("**Files involved**  \n" + "  \n".join(academy.file_link(f) for f in step["files"]))
        academy.why(step["why"])
    with right:
        ui.mermaid(step["diagram"], height=230)
    st.markdown("**A real excerpt** (read from the file on disk, so it is never out of date)")
    academy.show_excerpt(*step["excerpt"])

prev_col, _, next_col = st.columns([1, 4, 1])
prev_col.button("Previous", on_click=go, args=(-1,), width="stretch", icon=":material/arrow_back:")
next_col.button("Next", on_click=go, args=(1,), width="stretch", icon=":material/arrow_forward:")

# ----------------------------------------------------------------------------- the whole picture
st.divider()
st.subheader("The whole picture in one diagram")
ui.mermaid("""flowchart TB
  subgraph Declarative["Declarative assets (people review them)"]
    SPEC[1-specs] --- CON[2-contracts] --- SEM[3-semantics] --- PR[5-agents/prompts]
  end
  RAW[(GDELT zip files)] --> BR[(bronze)] --> SI[(silver)] --> GO[(gold)]
  SEM --> GO
  CON -. checks .-> BR & SI & GO
  GO --> APP[News Hub app] & AG[agents] & DBX[Databricks AI/BI + Genie]
  PR --> AG
  AG -->|EXTERNAL needs a yes| HUM((human))""", height=470)
academy.note("Ask students to name, for each box, the file that defines it. If they can, they understand the project.")
