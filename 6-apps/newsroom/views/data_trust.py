"""Data trust: can I believe the numbers? A plain answer first, then the contract results, lineage and ingest ledger.

Lesson for students (data contracts): each table has a contract (2-contracts/*.yaml) that lists the columns it
promises and SQL checks that count bad rows. bad = 0 means pass. The checks run after every build, and the agents
read the same results, so a person and an agent see the same truth about the data.
"""
from __future__ import annotations

import altair as alt
import pandas as pd
import streamlit as st

import i18n
import queries
import ui
from i18n import lang, t
from pulse.core.config import CONTRACTS_DIR, SQL_DIR
from pulse.pipelines import build as pipeline

LAYERS = ["ingest", "bronze", "silver", "gold", "meta"]      # pipeline order, used to sort the per-layer table
PASS_COLOR, FAIL_COLOR = "#0aac23", "#dc3c3d"                 # green / red: readable on light and dark backgrounds


def plain_summary(dq: pd.DataFrame) -> None:
    """The answer a visitor came for, in one sentence: '137 checks, all passing' or 'n of 137 failing'."""
    failing = dq[~dq.passed]
    with st.container(border=True):
        if failing.empty:
            st.markdown(f"### :material/verified: {t('data_trust.summary.all_pass', n=len(dq))}")
            st.markdown(t("data_trust.summary.all_pass_meaning"))
        else:
            errors = int((failing.severity == "error").sum())
            warnings = int((failing.severity == "warn").sum())
            st.markdown(f"### :material/error: {t('data_trust.summary.failing', bad=len(failing), total=len(dq))}")
            st.markdown(t("data_trust.summary.failing_meaning", errors=errors, warnings=warnings))
        st.caption(t("data_trust.summary.how"))


def lineage_dot(tables: list[str], counts: dict[str, int]) -> str:
    """Graphviz text for the lineage diagram: one box per table (with its row count), one arrow per data flow."""
    flow = [  # (from, to): how data moves; written by hand to match 4-pipelines/duckdb/*.sql
        ("bronze.events", "silver.events"), ("silver.events", "gold.fct_event_sources"),
        ("silver.events", "gold.fct_events_daily"), ("bronze.gkg", "silver.articles"), ("bronze.gkg", "silver.article_themes"),
        ("bronze.gkg", "silver.article_countries"), ("silver.articles", "gold.fct_articles"),
        ("silver.article_themes", "gold.bridge_article_domain"), ("silver.article_countries", "gold.bridge_article_country"),
        ("silver.country_centroids", "gold.dim_country"),
    ]
    fill = {"bronze": "#f4e1c1", "silver": "#e4e7ec", "gold": "#f7d774"}   # light fills, one per layer
    # Transparent background and grey arrows work on light and dark pages. The text sits on a light fill,
    # so it is dark in both themes (fontcolor); that is why it is set here and not left to the theme.
    dot = ['digraph { rankdir=LR; bgcolor="transparent"; edge [color="#888888"];',
           'node [shape=box style="rounded,filled" fontname=Helvetica fontsize=11 fontcolor="#1f1f1f" color="#888888"];']
    for name in tables:
        rows = t("data_trust.lineage.rows", n=f"{counts[name]:,}")
        dot.append(f'"{name}" [label="{name}\\n{rows}" fillcolor="{fill[name.split(".")[0]]}"];')
    dot += [f'"{a}" -> "{b}";' for a, b in flow if a in counts and b in counts]
    dot.append("}")
    return "\n".join(dot)


# ----------------------------------------------------------------------------- page header + the plain answer
st.title(t("data_trust.title"))
ui.lesson(t("data_trust.lesson_tag"), t("data_trust.lesson"))

dq = queries.run("SELECT id, contract, layer, severity, passed, bad, description, remedy FROM meta.dq_results")
failing = dq[~dq.passed]
plain_summary(dq)

# ----------------------------------------------------------------------------- details: numbers and rebuild
st.subheader(t("data_trust.details"))
if lang() != "en":                                   # descriptions and remedies come from the YAML contracts
    st.caption(t("data_trust.english_note"))
top_left, top_right = st.columns([3, 1])
with top_right:
    if st.button(t("data_trust.rebuild"), width="stretch", help=t("data_trust.rebuild_help")):
        with st.spinner(t("data_trust.building")):
            st.session_state["build"] = pipeline.build()
    if "build" in st.session_state:
        q = st.session_state["build"]["quality"]
        st.caption(t("data_trust.last_rebuild", passed=q["passed"], total=q["total"]))
with top_left:
    k1, k2, k3 = st.columns(3, border=True)
    k1.metric(t("data_trust.kpi.passing"), f"{int(dq.passed.sum())} / {len(dq)}")
    k2.metric(t("data_trust.kpi.errors"), int((failing.severity == "error").sum()), help=t("data_trust.kpi.errors_help"))
    k3.metric(t("data_trust.kpi.warnings"), int((failing.severity == "warn").sum()), help=t("data_trust.kpi.warnings_help"))

# One card per failing check: what it checks, how many rows broke it, and the remedy from the contract.
if not failing.empty:
    st.error(t("data_trust.go_fix"), icon=":material/build:")
    for row in failing.sort_values(["severity", "id"]).itertuples():
        severity = t(f"data_trust.severity.{row.severity}")
        with st.container(border=True):
            st.markdown(f":{'red' if row.severity == 'error' else 'orange'}-badge[{severity}] **{i18n.bidi(row.id)}** "
                        f"· {t('data_trust.bad_rows', n=f'{row.bad:,}')}  \n{ui.md_escape(row.description)}")
            st.caption(t("data_trust.remedy", remedy=row.remedy))

# ----------------------------------------------------------------------------- checks per contract and per layer
pass_label, fail_label = t("data_trust.result.pass"), t("data_trust.result.fail")
results = dq.assign(result=dq.passed.map({True: pass_label, False: fail_label}))
summary = results.groupby(["contract", "layer", "result"]).size().reset_index(name="checks")
left, right = st.columns([3, 2])
with left:
    st.subheader(t("data_trust.per_contract"))
    chart = (alt.Chart(summary).mark_bar(cornerRadiusEnd=4)
             .encode(x=alt.X("checks:Q", title=t("data_trust.axis.checks"), stack=True),
                     y=alt.Y("contract:N", title=None, sort="-x"),          # contract names are file names: no title needed
                     color=alt.Color("result:N", title=t("data_trust.axis.result"), legend=alt.Legend(orient="bottom"),
                                     scale=alt.Scale(domain=[pass_label, fail_label], range=[PASS_COLOR, FAIL_COLOR])),
                     tooltip=[alt.Tooltip("contract:N", title=t("data_trust.axis.contract")),
                              alt.Tooltip("layer:N", title=t("data_trust.axis.layer")),
                              alt.Tooltip("result:N", title=t("data_trust.axis.result")),
                              alt.Tooltip("checks:Q", title=t("data_trust.axis.checks"))])
             .properties(height=320))
    st.altair_chart(chart)                           # Streamlit's chart theme follows light / dark by itself
with right:
    st.subheader(t("data_trust.per_layer"))
    per_layer = dq.groupby("layer").agg(checks=("id", "count"), passing=("passed", "sum")).reset_index()
    per_layer["layer"] = pd.Categorical(per_layer.layer, [x for x in LAYERS if x in set(per_layer.layer)] +
                                        sorted(set(per_layer.layer) - set(LAYERS)), ordered=True)
    st.dataframe(per_layer.sort_values("layer"), hide_index=True, width="stretch", column_config={
        "layer": t("data_trust.axis.layer"),         # layer values are schema names (code): only the header is translated
        "checks": t("data_trust.axis.checks"),
        "passing": st.column_config.ProgressColumn(t("data_trust.axis.passing"), format="%d",
                                                   max_value=int(per_layer.checks.max()))})
    st.caption(t("data_trust.layers_note"))

with st.expander(t("data_trust.all_checks", n=len(dq))):
    c1, c2 = st.columns(2)
    layer = c1.multiselect(t("data_trust.axis.layer"), sorted(dq.layer.unique()), key="dt_layer",
                           placeholder=t("data_trust.all_layers"))
    severity = c2.multiselect(t("data_trust.axis.severity"), sorted(dq.severity.unique()), key="dt_sev",
                              placeholder=t("data_trust.all_severities"), format_func=lambda s: t(f"data_trust.severity.{s}"))
    view = dq[dq.layer.isin(layer or dq.layer) & dq.severity.isin(severity or dq.severity)]   # empty pick = all
    st.dataframe(view.sort_values(["passed", "layer", "id"]), hide_index=True, width="stretch",
                 column_config={"passed": st.column_config.CheckboxColumn(t("data_trust.axis.passed")),
                                "remedy": st.column_config.TextColumn(t("data_trust.axis.remedy"), width="large")})

contract_files = sorted(CONTRACTS_DIR.glob("*.yaml"))
if contract_files:
    with st.expander(t("data_trust.read_contract")):
        chosen = st.selectbox(t("data_trust.contract_file"), contract_files, format_func=lambda p: p.name, key="dt_contract")
        st.code(chosen.read_text(encoding="utf-8"), language="yaml")

# ----------------------------------------------------------------------------- lineage
st.divider()
st.subheader(t("data_trust.lineage.title"))
st.caption(t("data_trust.lineage.note"))
tables = queries.run("SELECT table_schema || '.' || table_name AS t FROM information_schema.tables "
                     "WHERE table_schema IN ('bronze', 'silver', 'gold') ORDER BY 1").t.tolist()
counts = {tb: int(queries.run(f"SELECT COUNT(*) AS n FROM {tb}").n[0]) for tb in tables}   # names come from the catalog
st.graphviz_chart(lineage_dot(tables, counts))

with st.expander(t("data_trust.sql")):
    for sql_file in sorted(SQL_DIR.glob("*.sql")):
        st.caption(sql_file.name)
        st.code(sql_file.read_text(encoding="utf-8"), language="sql")

# ----------------------------------------------------------------------------- ingest ledger
st.subheader(t("data_trust.ledger.title"))
st.caption(t("data_trust.ledger.note"))
ledger = queries.run("SELECT feed, status, COUNT(*) AS files, SUM(rows_loaded) AS rows "
                     "FROM meta.ingest_log GROUP BY ALL ORDER BY 1, 2")
l1, l2 = st.columns([1, 2])
l1.dataframe(ledger, hide_index=True, width="stretch")
l2.dataframe(queries.run("SELECT file, feed, status, rows_loaded, reason, loaded_at "
                         "FROM meta.ingest_log ORDER BY loaded_at DESC, file"),
             hide_index=True, width="stretch", height=260)
