"""Data trust: can I believe the numbers? Data contract results, pipeline lineage and the ingest ledger."""
from __future__ import annotations

import altair as alt
import pandas as pd
import streamlit as st

import queries
import ui
from pulse.core.config import CONTRACTS_DIR, SQL_DIR
from pulse.pipelines import build as pipeline

st.title("Data trust")
ui.lesson("Data contracts", "Each table has a contract (2-contracts/*.yaml): the columns it promises and SQL checks that "
          "count bad rows. bad = 0 means pass. They run after every build, and the agents read the results too.")

top_left, top_right = st.columns([3, 1])
with top_right:
    if st.button("Rebuild warehouse", width="stretch", help="bronze -> silver -> gold -> checks, about 10 seconds"):
        with st.spinner("Building..."):
            st.session_state["build"] = pipeline.build()
    if "build" in st.session_state:
        q = st.session_state["build"]["quality"]
        st.caption(f"Last rebuild: {q['passed']}/{q['total']} checks passing.")

# ----------------------------------------------------------------------------- contracts
dq = queries.run("SELECT id, contract, layer, severity, passed, bad, description, remedy FROM meta.dq_results")
failing = dq[~dq.passed]
errors, warnings = (failing.severity == "error").sum(), (failing.severity == "warn").sum()
with top_left:
    k1, k2, k3 = st.columns(3, border=True)
    k1.metric("Checks passing", f"{int(dq.passed.sum())} / {len(dq)}")
    k2.metric("Failing errors", int(errors), help="error = do not trust answers built on this table")
    k3.metric("Failing warnings", int(warnings), help="warn = a human should look")

if failing.empty:
    st.success(f"All {len(dq)} contract checks pass. Answers built on gold can be trusted.", icon=":material/verified:")
else:
    st.error(f"{len(failing)} check(s) failing. Open the Chaos lab + Ops page to let the pipeline-ops agent propose a fix.",
             icon=":material/error:")
    for row in failing.sort_values(["severity", "id"]).itertuples():
        with st.container(border=True):
            st.markdown(f":{'red' if row.severity == 'error' else 'orange'}-badge[{row.severity}] **{row.id}** "
                        f"· {row.bad:,} bad rows  \n{ui.md_escape(row.description)}")
            st.caption(f"Remedy: {row.remedy}")

LAYERS = ["ingest", "bronze", "silver", "gold", "meta"]
results = dq.assign(result=dq.passed.map({True: "pass", False: "fail"}))
summary = results.groupby(["contract", "layer", "result"]).size().reset_index(name="checks")
left, right = st.columns([3, 2])
with left:
    st.subheader("Checks per contract")
    chart = (alt.Chart(summary).mark_bar(cornerRadiusEnd=4)
             .encode(x=alt.X("checks:Q", title="Checks", stack=True), y=alt.Y("contract:N", title=None, sort="-x"),
                     color=alt.Color("result:N", scale=alt.Scale(domain=["pass", "fail"], range=["#0aac23", "#dc3c3d"]),
                                     title="Result", legend=alt.Legend(orient="bottom")),
                     tooltip=["contract", "layer", "result", "checks"])
             .properties(height=320))
    st.altair_chart(chart)
with right:
    st.subheader("Checks per layer")
    per_layer = dq.groupby("layer").agg(checks=("id", "count"), passing=("passed", "sum")).reset_index()
    per_layer["layer"] = pd.Categorical(per_layer.layer, [x for x in LAYERS if x in set(per_layer.layer)] +
                                        sorted(set(per_layer.layer) - set(LAYERS)), ordered=True)
    st.dataframe(per_layer.sort_values("layer"), hide_index=True, width="stretch", column_config={
        "passing": st.column_config.ProgressColumn(format="%d", max_value=int(per_layer.checks.max()))})
    st.caption("Ingest checks guard files, bronze guards raw rows, silver guards types and keys, gold guards the star schema.")

with st.expander(f"All {len(dq)} checks"):
    c1, c2 = st.columns(2)
    layer = c1.multiselect("Layer", sorted(dq.layer.unique()), key="dt_layer", placeholder="All layers")
    severity = c2.multiselect("Severity", sorted(dq.severity.unique()), key="dt_sev", placeholder="All severities")
    view = dq[dq.layer.isin(layer or dq.layer) & dq.severity.isin(severity or dq.severity)]   # empty pick = all
    st.dataframe(view.sort_values(["passed", "layer", "id"]), hide_index=True, width="stretch",
                 column_config={"passed": st.column_config.CheckboxColumn(),
                                "remedy": st.column_config.TextColumn(width="large")})

contract_files = sorted(CONTRACTS_DIR.glob("*.yaml"))
if contract_files:
    with st.expander("Read a contract (the promise behind the checks)"):
        chosen = st.selectbox("Contract file", contract_files, format_func=lambda p: p.name, key="dt_contract")
        st.code(chosen.read_text(encoding="utf-8"), language="yaml")

# ----------------------------------------------------------------------------- lineage
st.divider()
st.subheader("Lineage: bronze -> silver -> gold")
st.caption("Bronze keeps each file exactly as it came. Silver adds types, removes duplicates and splits lists. "
           "Gold is a star schema built for questions. Counts are live from the warehouse.")
tables = queries.run("SELECT table_schema || '.' || table_name AS t FROM information_schema.tables "
                     "WHERE table_schema IN ('bronze', 'silver', 'gold') ORDER BY 1").t.tolist()
counts = {t: int(queries.run(f"SELECT COUNT(*) AS n FROM {t}").n[0]) for t in tables}   # names come from the catalog, not users

FLOW = [  # (from, to): how data moves; written by hand to match 4-pipelines/duckdb/*.sql
    ("bronze.events", "silver.events"), ("silver.events", "gold.fct_event_sources"), ("silver.events", "gold.fct_events_daily"),
    ("bronze.gkg", "silver.articles"), ("bronze.gkg", "silver.article_themes"), ("bronze.gkg", "silver.article_countries"),
    ("silver.articles", "gold.fct_articles"), ("silver.article_themes", "gold.bridge_article_domain"),
    ("silver.article_countries", "gold.bridge_article_country"), ("silver.country_centroids", "gold.dim_country"),
]
fill = {"bronze": "#f4e1c1", "silver": "#e4e7ec", "gold": "#f7d774"}
dot = ["digraph { rankdir=LR; node [shape=box style=\"rounded,filled\" fontname=Helvetica fontsize=11];"]
for t in tables:
    dot.append(f'"{t}" [label="{t}\\n{counts[t]:,} rows" fillcolor="{fill[t.split(".")[0]]}"];')
dot += [f'"{a}" -> "{b}";' for a, b in FLOW if a in counts and b in counts]
dot.append("}")
st.graphviz_chart("\n".join(dot))

with st.expander("The SQL that builds silver and gold"):
    for sql_file in sorted(SQL_DIR.glob("*.sql")):
        st.caption(sql_file.name)
        st.code(sql_file.read_text(encoding="utf-8"), language="sql")

# ----------------------------------------------------------------------------- ingest ledger
st.subheader("Ingest ledger (meta.ingest_log)")
st.caption("One row per file. The ledger makes re-runs safe (a loaded file is skipped) "
           "and turns a bad file into a row, not a crash.")
ledger = queries.run("SELECT feed, status, COUNT(*) AS files, SUM(rows_loaded) AS rows "
                     "FROM meta.ingest_log GROUP BY ALL ORDER BY 1, 2")
l1, l2 = st.columns([1, 2])
l1.dataframe(ledger, hide_index=True, width="stretch")
l2.dataframe(queries.run("SELECT file, feed, status, rows_loaded, reason, loaded_at "
                         "FROM meta.ingest_log ORDER BY loaded_at DESC, file"),
             hide_index=True, width="stretch", height=260)
