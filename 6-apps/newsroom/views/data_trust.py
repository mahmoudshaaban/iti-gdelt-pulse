"""Data trust: can I believe the numbers? A plain answer first, then freshness, the contract results, lineage and ledger.

Lesson for learners (data contracts): each table has a contract (2-contracts/*.yaml) that lists the columns it
promises and SQL checks that count bad rows. bad = 0 means pass. The checks run after every build, and the agents
read the same results, so a person and an agent see the same truth about the data.

Lineage is parsed from the SQL itself (src/pulse/pipelines/lineage.py) and coloured by those check results, so a
failing check can be traced back to its source file ("Trace a failure"). Freshness is shown as an SLA badge only.
"""
from __future__ import annotations

import html
import math
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

import academy
import charts
import i18n
import learning
import queries
import ui
from i18n import lang, t
from pulse.apps import local
from pulse.core.config import CONTRACTS_DIR, ROOT, SQL_DIR
from pulse.pipelines import build as pipeline
from pulse.pipelines import lineage

LAYERS = ["ingest", "bronze", "silver", "gold", "meta"]      # pipeline order, used to sort the per-layer table
PASS_COLOR, FAIL_COLOR = "#0aac23", "#dc3c3d"                 # green / red: readable on light and dark backgrounds


def plain_summary(dq: pd.DataFrame) -> None:
    """The answer a visitor came for, in one sentence: '142 checks, all passing' or 'n of 142 failing'."""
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


# ----------------------------------------------------------------------------- freshness (data age)
# GDELT publishes a file every 15 minutes. "Fresh" allows one missed slot plus GDELT's own publishing delay.
CADENCE_MIN, FRESH_MIN, LATE_MIN = 15, 30, 6 * 60
SLA_COLORS = {"fresh": "green", "late": "orange", "stale": "red"}


def sla_status(age_min: float) -> str:
    """fresh (newest data at most 30 min old), late (at most 6 h) or stale (older): the data-age SLA."""
    return "fresh" if age_min <= FRESH_MIN else "late" if age_min <= LATE_MIN else "stale"


def age_text(minutes: float) -> str:
    """'25 min', '5 h', '3 d': how old something is, in the reader's language."""
    minutes = max(minutes, 0)
    if minutes < 60:
        return t("data_trust.fresh.min", n=int(minutes))
    if minutes < 48 * 60:
        return t("data_trust.fresh.h", n=int(minutes // 60))
    return t("data_trust.fresh.d", n=int(minutes // (24 * 60)))


def freshness() -> None:
    """The SLA badge: how old the newest article is, and when the last file was ingested, against the 15-min cadence.

    Informational only, never a failing contract check: the committed sample is a fixed snapshot, so it would
    turn red on its own an hour after every build. The ages are computed here in Python, not in the cached SQL,
    so they follow the clock.
    """
    stamps = queries.run("SELECT (SELECT MAX(published_at) FROM gold.fct_articles) AS newest, "
                         "(SELECT MAX(loaded_at) FROM meta.ingest_log) AS ingested")
    newest, ingested = stamps.newest[0], stamps.ingested[0]
    if pd.isna(newest):
        return
    # published_at is UTC (GDELT); loaded_at is the local clock of the machine that ran the build (DuckDB's
    # current_timestamp stored without a zone), so each one is compared with the matching clock.
    data_age = (pd.Timestamp.now(tz="UTC").tz_localize(None) - pd.Timestamp(newest)).total_seconds() / 60
    ingest_age = (pd.Timestamp.now() - pd.Timestamp(ingested)).total_seconds() / 60 if not pd.isna(ingested) else None
    status = sla_status(data_age)
    with st.container(border=True):
        left, mid, right, act = st.columns([2, 1, 1, 1.3], vertical_alignment="center")
        with left:
            st.markdown(f"#### :material/schedule: {t('data_trust.fresh.title')}  \n"
                        f":{SLA_COLORS[status]}-badge[{t(f'data_trust.fresh.status.{status}')}] "
                        f"{t(f'data_trust.fresh.meaning.{status}')}")
        mid.metric(t("data_trust.fresh.data_age"), age_text(data_age), help=t("data_trust.fresh.data_age_help"))
        right.metric(t("data_trust.fresh.ingest_age"), age_text(ingest_age) if ingest_age is not None else "–",
                     help=t("data_trust.fresh.ingest_age_help"))
        with act:
            if st.button(t("common.sidebar.refresh"), icon=":material/refresh:", width="stretch", key="dt_refresh",
                         help=t("common.sidebar.refresh_help")):
                with st.spinner(t("common.sidebar.refreshing")):
                    result = local.refresh_latest()           # free GDELT download + rebuild, throttled to 1 per 10 min
                if result["ok"]:
                    st.cache_data.clear()
                    st.rerun()
                st.toast(result["reason"], icon=":material/info:")
            learning.page_link("chaos_ops", t("common.nav.chaos_ops"), icon=":material/build:")
        st.caption(t("data_trust.fresh.caption", cadence=CADENCE_MIN, fresh=FRESH_MIN, late=LATE_MIN // 60))


# ----------------------------------------------------------------------------- lineage graph
APP_DIR = Path(__file__).resolve().parents[1]                  # 6-apps/newsroom
KIND_SYMBOL = {"file": "rect", "table": "circle", "app": "diamond", "agent": "diamond"}
STATUS_COLOR = {"pass": "#1E9E6A", "warn": "#E08A00", "fail": "#C3272E", "none": "#8A8F98", "reader": "#2F6FDE"}
STATUS_ORDER = ["pass", "warn", "fail", "none", "reader"]       # legend order; also the ECharts category index


def kind_of(node: str) -> str:
    """'file', 'app', 'agent' or 'table', from the node id prefix."""
    return node.split(":")[0] if node.split(":")[0] in ("file", "app", "agent") else "table"


def check_prefixes(node: str) -> tuple[str, ...]:
    """Which check ids belong to a node: a table owns '<table>.*'; the GDELT files own the ingest (ledger) checks."""
    if node.startswith("file:GDELT"):
        return ("ingest.", "meta.ingest_log.")
    return (f"{node}.",) if kind_of(node) == "table" else ()


def node_checks(dq: pd.DataFrame, node: str) -> pd.DataFrame:
    """The contract check results that belong to one node."""
    prefixes = check_prefixes(node)
    return dq[dq.id.str.startswith(prefixes)] if prefixes else dq.iloc[0:0]


def node_status(checks: pd.DataFrame, kind: str) -> str:
    """fail (an error check fails, or a check query broke), warn (only warnings fail), pass, none (no checks)."""
    if kind in ("app", "agent"):
        return "reader"
    if checks.empty:
        return "none"
    bad = checks[~checks.passed]
    if bad.empty:
        return "pass"
    return "fail" if (bad.severity == "error").any() else "warn"


def node_label(node: str) -> str:
    """What the graph prints next to a node: the table name, the file name, or the translated page name."""
    kind, _, rest = node.partition(":")
    if kind == "app":
        return t("data_trust.lineage.shared_queries") if rest == "queries" else t(f"common.nav.{rest}")
    if kind == "agent":
        return t(f"data_trust.lineage.agent_{rest}")
    return rest if kind == "file" else node


@st.cache_data(show_spinner=False)
def lineage_steps(stamp: tuple[int, int]) -> dict[str, lineage.Step]:
    """Parsed SQL steps + the app pages and agents that read gold (found by scanning their code for gold.<table>)."""
    steps = lineage.pipeline_steps()
    gold = {target for target in steps if target.startswith("gold.")}
    readers: dict[str, list[Path]] = {f"app:{p.stem}": [p] for p in sorted((APP_DIR / "views").glob("*.py"))
                                      if not p.stem.startswith("academy_") and p.stem not in ("data_trust", "learn")}
    readers["app:queries"] = [APP_DIR / "queries.py"]          # the shared queries most news pages call
    readers["agent:planner"] = [ROOT / "src/pulse/agents/planner.py"]
    readers["agent:team"] = [ROOT / "src/pulse/agents/team.py"]
    for node, files in readers.items():
        sources = lineage.gold_readers(files, gold)
        if sources:                                            # a page that reads no gold table is left out
            steps[node] = lineage.Step(node, sources, str(files[0].relative_to(ROOT)))
    return steps


def row_counts(nodes: list[str]) -> dict[str, int]:
    """Live row count of every table node that exists in the warehouse (names come from the catalog, not the reader)."""
    existing = set(queries.run("SELECT table_schema || '.' || table_name AS t FROM information_schema.tables").t)
    tables = [n for n in nodes if n in existing]
    if not tables:
        return {}
    union = " UNION ALL ".join(f"SELECT '{n}' AS t, COUNT(*) AS n FROM {n}" for n in tables)
    counts = queries.run(union)
    return dict(zip(counts.t, counts.n.astype(int), strict=True))


def tooltip_html(node: str, kind: str, rows: int | None, checks: pd.DataFrame, file: str) -> str:
    """The hover card of a node, pre-built in Python (data escaped) so ECharts only has to show it."""
    lines = [f"<b>{html.escape(node_label(node))}</b>", t(f"data_trust.lineage.kind.{kind}")]
    if rows is not None:
        lines.append(t("data_trust.lineage.rows", n=f"{rows:,}"))
    if not checks.empty:
        lines.append(t("data_trust.lineage.checks_line", ok=int(checks.passed.sum()), bad=int((~checks.passed).sum())))
    if file:
        lines.append(t("data_trust.lineage.built_by", file=html.escape(file)))
    return "<br/>".join(lines)


def lineage_options(steps: dict[str, lineage.Step], dq: pd.DataFrame, counts: dict[str, int],
                    path: set[str] | None) -> dict[str, object]:
    """ECharts graph, left to right: files -> bronze/ref -> silver -> gold -> app pages and agents.

    Columns come from lineage.depth() (longest path from a file), so every arrow points right. Colour = status of
    the node's contract checks, size = rows (log scale), shape = kind. `path` (trace mode) dims every node outside it.
    """
    nodes = sorted(set(steps) | {s for step in steps.values() for s in step.sources})
    col = lineage.depth(steps)
    last = max(col[n] for n in nodes if kind_of(n) in ("file", "table")) + 1
    for node in nodes:                                          # readers always sit in the rightmost column
        if kind_of(node) in ("app", "agent"):
            col[node] = last
    data = []
    for c in range(last + 1):
        column = sorted((n for n in nodes if col[n] == c), key=lambda n: (kind_of(n) != "file", n))
        for i, node in enumerate(column):
            kind, checks = kind_of(node), node_checks(dq, node)
            status, rows = node_status(checks, kind), counts.get(node)
            dim = path is not None and node not in path
            data.append({
                "name": node, "node": node, "x": c * 140, "y": (i - (len(column) - 1) / 2) * 52,
                "symbol": KIND_SYMBOL[kind], "category": STATUS_ORDER.index(status),
                "symbolSize": 12 + 3 * math.log10(rows + 1) if rows is not None else 16,
                "itemStyle": {"color": STATUS_COLOR[status], "opacity": 0.15 if dim else 1,
                              "borderColor": "#C3272E" if path and node in path else "transparent", "borderWidth": 3},
                "label": {"show": True, "formatter": node_label(node), "position": "bottom", "fontSize": 10,
                          "opacity": 0.25 if dim else 1},
                "tooltip": {"formatter": tooltip_html(node, kind, rows, checks, steps[node].file if node in steps else "")},
            })
    # Arrows into the readers are faint (there are many); hovering a node lights up its own arrows (adjacency).
    links = [{"source": s, "target": step.target,
              "lineStyle": {"color": "#C3272E", "width": 2.5, "opacity": 0.9} if path and s in path and step.target in path
              else {"opacity": 0.08 if path else 0.12 if kind_of(step.target) in ("app", "agent") else 0.5}}
             for step in steps.values() for s in step.sources]
    return charts.base(
        legend={"data": [t(f"data_trust.lineage.status.{s}") for s in STATUS_ORDER], "bottom": 0},
        series=[{"type": "graph", "layout": "none", "roam": True, "data": data, "links": links,
                 "categories": [{"name": t(f"data_trust.lineage.status.{s}"), "itemStyle": {"color": STATUS_COLOR[s]}}
                                for s in STATUS_ORDER],
                 "edgeSymbol": ["none", "arrow"], "edgeSymbolSize": 6,
                 "lineStyle": {"color": "source", "curveness": 0.08},
                 "emphasis": {"focus": "adjacency", "lineStyle": {"width": 3}},
                 "top": 30, "bottom": 60, "left": 110, "right": 150}])


def failing_nodes(steps: dict[str, lineage.Step], dq: pd.DataFrame) -> list[str]:
    """Nodes with at least one failing check, most upstream first (fix those first: the rest may follow)."""
    nodes = sorted(set(steps) | {s for step in steps.values() for s in step.sources})
    col = lineage.depth(steps)
    bad = [n for n in nodes if node_status(node_checks(dq, n), kind_of(n)) in ("fail", "warn")]
    return sorted(bad, key=lambda n: (col.get(n, 0), n))


def node_details(steps: dict[str, lineage.Step], dq: pd.DataFrame, counts: dict[str, int], node: str) -> None:
    """The panel under the graph for the clicked node: numbers, its checks, upstream / downstream and the code."""
    checks, step = node_checks(dq, node), steps.get(node)
    parents = step.sources if step else []
    children = sorted(s.target for s in steps.values() if node in s.sources)
    with st.container(border=True):
        st.markdown(f"#### {i18n.bidi(node_label(node))}")
        m1, m2, m3, m4 = st.columns(4)
        m1.metric(t("data_trust.lineage.m_rows"), f"{counts[node]:,}" if node in counts else "–")
        m2.metric(t("data_trust.lineage.m_checks"), f"{int(checks.passed.sum())} / {len(checks)}")
        m3.metric(t("data_trust.lineage.m_upstream"), len(lineage.upstream(steps, node)))
        m4.metric(t("data_trust.lineage.m_downstream"), len(lineage.downstream(steps, node)))
        fmt = ", ".join
        st.markdown(f"**{t('data_trust.lineage.reads')}** {i18n.bidi(fmt(node_label(p) for p in parents)) or '–'}  \n"
                    f"**{t('data_trust.lineage.feeds')}** {i18n.bidi(fmt(node_label(c) for c in children)) or '–'}")
        if not checks.empty:
            st.dataframe(checks[["id", "severity", "passed", "bad", "description"]].sort_values(["passed", "id"]),
                         hide_index=True, width="stretch", height=min(38 + 35 * len(checks), 280),
                         column_config={"passed": st.column_config.CheckboxColumn(t("data_trust.axis.passed")),
                                        "severity": t("data_trust.axis.severity")})
        if step and step.file.endswith(".sql"):
            sql = lineage.statement((ROOT / step.file).read_text(encoding="utf-8"), node)
            st.code(sql, language="sql", height=260)
        if step and step.file:
            st.caption(t("data_trust.lineage.built_by", file=academy.file_link(step.file)))

# ----------------------------------------------------------------------------- page header + the plain answer
st.title(t("data_trust.title"))
ui.lesson(t("data_trust.lesson_tag"), t("data_trust.lesson"))

dq = queries.run("SELECT id, contract, layer, severity, passed, bad, description, remedy FROM meta.dq_results")
failing = dq[~dq.passed]
plain_summary(dq)
freshness()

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

# ----------------------------------------------------------------------------- lineage (interactive)
st.divider()
st.subheader(t("data_trust.lineage.title"))
st.caption(t("data_trust.lineage.note"))
steps = lineage_steps(queries.warehouse_stamp())
counts = row_counts(sorted(steps))
bad_nodes = failing_nodes(steps, dq)
trace = st.toggle(t("data_trust.lineage.trace"), key="dt_trace", value=bool(bad_nodes),
                  help=t("data_trust.lineage.trace_help"))
path: set[str] | None = None
if trace and bad_nodes:
    path = set(bad_nodes).union(*(lineage.upstream(steps, n) for n in bad_nodes))
    impacted = sorted({d for n in bad_nodes for d in lineage.downstream(steps, n) if kind_of(d) in ("app", "agent")})
    st.error(t("data_trust.lineage.trace_found", first=i18n.bidi(node_label(bad_nodes[0])),
               nodes=i18n.bidi(", ".join(node_label(n) for n in bad_nodes)),
               readers=", ".join(node_label(r) for r in impacted) or "–"), icon=":material/troubleshoot:")
elif trace:
    st.success(t("data_trust.lineage.trace_none"), icon=":material/check_circle:")
clicked = charts.show(lineage_options(steps, dq, counts, path), key=f"dt_lineage_{bool(path)}", height=640)
if clicked and isinstance(clicked.get("data"), dict) and clicked["data"].get("node"):
    st.session_state["dt_node"] = clicked["data"]["node"]
selected = st.session_state.get("dt_node") or (bad_nodes[0] if bad_nodes else None)
if selected in set(steps) | {s for step in steps.values() for s in step.sources}:
    node_details(steps, dq, counts, selected)
else:
    st.caption(t("data_trust.lineage.click_hint"))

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
