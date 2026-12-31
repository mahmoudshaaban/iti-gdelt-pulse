"""Learn: the project map. Each numbered folder is one layer of an agentic data product, in teaching order."""
from __future__ import annotations

import pandas as pd
import streamlit as st

import ui
from pulse.core.config import ROOT
from pulse.semantics import ontology as semantics

st.title("Learn: the project map")
ui.lesson("Requirements engineering", "Specs come first, code comes last. Declarative assets (specs, contracts, semantics, "
          "SQL, prompts) live apart from the code that runs them, so people can read and review them.")

FOLDERS = [  # (folder, what it holds, what it teaches)
    ("1-specs", "Constitution, spec, plan, tasks", "Requirements engineering: what we build and why, before any code"),
    ("2-contracts", "One data contract per table (ODCS style YAML)", "Data contracts: promised columns + SQL quality checks"),
    ("3-semantics", "Ontology, domains, regions, metric formulas", "Semantic layer: one meaning per word, one formula each"),
    ("4-pipelines", "Silver and gold SQL transformations", "Data engineering: bronze -> silver -> gold, idempotent builds"),
    ("5-agents", "Agent prompts and evals", "Agentic AI: models in a loop with tools, tested like code"),
    ("6-apps", "This News Hub (Streamlit)", "Data products: the single point of truth people actually use"),
    ("7-platforms", "Databricks: pipelines, jobs, dashboards", "The same design on a lakehouse platform"),
    ("8-ops", "Runbooks for failing checks", "Operations: what to do when a contract breaks"),
]
rows = []
for folder, holds, teaches in FOLDERS:
    path = ROOT / folder
    files = [p for p in path.rglob("*") if p.is_file() and "__pycache__" not in p.parts] if path.exists() else []
    rows.append({"folder": folder, "holds": holds, "teaches": teaches, "files": len(files)})
st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch",
             column_config={"teaches": st.column_config.TextColumn(width="large")})
st.caption("Code lives in src/pulse/ (the engine) and run.py (one entry point). data/ holds the sample and the warehouse.")

st.subheader("How the pieces connect")
st.graphviz_chart("""digraph { rankdir=LR;
  node [shape=box style="rounded,filled" fillcolor="#f5f7fa" fontname=Helvetica fontsize=11];
  specs [label="1-specs\\nwhat and why"]; contracts [label="2-contracts\\npromises + checks"];
  semantics [label="3-semantics\\nmeaning + metrics"]; pipelines [label="4-pipelines\\nbronze/silver/gold"];
  agents [label="5-agents\\nanalyst, briefing, ops"]; apps [label="6-apps\\nNews Hub"]; ops [label="8-ops\\nrunbooks"];
  specs -> contracts; specs -> semantics; specs -> pipelines; semantics -> pipelines [label="ref tables"];
  pipelines -> contracts [label="checked by"]; semantics -> agents [label="lookup"]; semantics -> apps [label="formulas"];
  pipelines -> apps; pipelines -> agents [label="read gold"];
  contracts -> ops [label="failures"]; ops -> agents [label="pipeline-ops"]; }""")

st.subheader("Requirements (1-specs)")
specs = sorted((ROOT / "1-specs").glob("*.md"))
order = ["constitution.md", "spec.md", "plan.md", "tasks.md"]
specs.sort(key=lambda p: (order.index(p.name) if p.name in order else len(order), p.name))
if not specs:
    st.caption("No spec files yet.")
for p in specs:
    with st.expander(p.name, expanded=p.name == "constitution.md"):
        st.markdown(p.read_text(encoding="utf-8"))

st.subheader("Metrics: one definition, used everywhere")
metrics = semantics.load()["metrics"]
st.dataframe(pd.DataFrame([{"metric": k, "formula": v["sql"], "table": v["table"], "meaning": v["description"]}
                           for k, v in metrics.items()]), hide_index=True, width="stretch")
st.caption("Change a formula in 3-semantics/ontology.yaml and every chart in this app, the agents and the Databricks "
           "metric view follow.")

st.subheader("Look up a word the way the agent does")
term = st.text_input("Word", "technology", key="learn_term",
                     help="This calls semantics.lookup(), the analyst's lookup_ontology tool.")
if term.strip():
    hits = semantics.lookup(term)
    found = {k: v for k, v in hits.items() if isinstance(v, dict) and v}
    if found:
        st.json(found, expanded=2)
    else:
        st.caption(f"'{term}' is not defined in the semantic layer. An agent should say so instead of guessing.")
