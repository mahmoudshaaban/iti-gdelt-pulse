"""Learn: the project map. Each numbered folder is one layer of an agentic data product, in teaching order.

The lesson: declarative assets (specs, contracts, semantics, SQL, prompts) live apart from the code that runs them,
so people can read and review them. Everything on this page is read from the repository as it is now:
the file count per folder, the spec documents, and the metric formulas of the semantic layer. Only the explanations
come from locales/<lang>/learn.yaml; folder names, file contents and formulas are data and are not translated.
"""
from __future__ import annotations

import pandas as pd
import streamlit as st

import academy
import learning
from i18n import t
from pulse.core.config import ROOT
from pulse.semantics import ontology as semantics

academy.header(t("learn.title"), t("learn.concept"), t("learn.lesson"))

# ----------------------------------------------------------------------------- the folders, counted live
FOLDERS = ["1-specs", "2-contracts", "3-semantics", "4-pipelines", "5-agents", "6-apps", "7-platforms", "8-ops"]


def file_count(folder: str) -> int:
    """How many files a folder holds right now (Python caches do not count)."""
    path = ROOT / folder
    if not path.exists():
        return 0
    return sum(1 for p in path.rglob("*") if p.is_file() and "__pycache__" not in p.parts)


rows = [{"folder": folder, "holds": t(f"learn.folders.{folder}.holds"), "teaches": t(f"learn.folders.{folder}.teaches"),
         "files": file_count(folder)} for folder in FOLDERS]
# The column keys stay English (they are data); column_config gives them translated headers.
st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", column_config={
    "folder": st.column_config.TextColumn(t("learn.columns.folder")),
    "holds": st.column_config.TextColumn(t("learn.columns.holds")),
    "teaches": st.column_config.TextColumn(t("learn.columns.teaches"), width="large"),
    "files": st.column_config.NumberColumn(t("learn.columns.files")),
})
st.caption(t("learn.code_caption"))

# ----------------------------------------------------------------------------- how the pieces connect
st.subheader(t("learn.connections_title"))
learning.diagram("learn", "connections", height=420)    # each block links to the Academy section that explains it

# ----------------------------------------------------------------------------- the spec documents, read live
st.subheader(t("learn.specs_title"))
st.caption(t("learn.specs_note"))
order = ["constitution.md", "spec.md", "plan.md", "tasks.md"]          # reading order; other files follow by name
specs = sorted((ROOT / "1-specs").glob("*.md"), key=lambda p: (order.index(p.name) if p.name in order else len(order), p.name))
if not specs:
    st.caption(t("learn.no_specs"))
for p in specs:
    with st.expander(p.name, expanded=p.name == "constitution.md"):
        st.markdown(p.read_text(encoding="utf-8"))

# ----------------------------------------------------------------------------- the metrics of the semantic layer
st.subheader(t("learn.metrics_title"))
metrics = semantics.load()["metrics"]
st.dataframe(pd.DataFrame([{"metric": k, "formula": v["sql"], "table": v["table"], "meaning": v["description"]}
                           for k, v in metrics.items()]), hide_index=True, width="stretch", column_config={
    "metric": st.column_config.TextColumn(t("learn.columns.metric")),
    "formula": st.column_config.TextColumn(t("learn.columns.formula")),
    "table": st.column_config.TextColumn(t("learn.columns.table")),
    "meaning": st.column_config.TextColumn(t("learn.columns.meaning")),
})
st.caption(t("learn.metrics_caption"))

# ----------------------------------------------------------------------------- try the agent's lookup tool
st.subheader(t("learn.lookup_title"))
term = st.text_input(t("learn.lookup_label"), "technology", key="learn_term", help=t("learn.lookup_help"))
if term.strip():
    hits = semantics.lookup(term)                       # exactly what the analyst's lookup_ontology tool returns
    found = {k: v for k, v in hits.items() if isinstance(v, dict) and v}
    if found:
        st.json(found, expanded=2)
    else:
        st.caption(t("learn.not_found", term=term))
