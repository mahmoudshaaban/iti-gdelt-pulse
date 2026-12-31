"""Academy 4, data contracts: a promise about a table, written as YAML, executed as SQL checks, read by people and agents.

The page reads top to bottom like a lesson:
  overview diagram -> five concept sections (each at three levels: Beginner, Intermediate, Advanced) ->
  comparison tables -> exercises -> common mistakes -> quiz.
All the teaching text lives in locales/<lang>/academy_contracts.yaml (sections, diagrams, tables), drawn by the
shared helpers in learning.py. This file adds the LIVE parts:
  - check counts per engine, from pulse.contracts.quality (the code the pipeline really runs)
  - pick a contract: its YAML next to the SQL checks generated from it, with the result of the last build
  - the checks failing right now (meta.dq_results) and the chaos lab faults that each check catches
Counts are never typed by hand: contracts grow, and the page grows with them.
"""
from __future__ import annotations

import pandas as pd
import streamlit as st

import academy
import i18n
import learning
import queries
import ui
from pulse.contracts import quality
from pulse.ops import chaos

NS = "academy_contracts"                      # the locale namespace of this page: locales/<lang>/academy_contracts.yaml


def t(key: str, **values: object) -> str:
    """Shortcut: t("live.pick.label") reads academy_contracts.live.pick.label in the chosen language."""
    return i18n.t(f"{NS}.{key}", **values)


def kind(check_id: str) -> str:
    """Which part of the contract generated a check: schema, required, unique, or a hand-written quality rule."""
    for suffix in ("schema", "required", "unique"):
        if check_id.endswith("." + suffix):
            return suffix
    return "quality"


def load_checks() -> pd.DataFrame:
    """Every check (what DuckDB runs) joined with its result from the last build (meta.dq_results)."""
    df = pd.DataFrame([{"id": c.id, "contract": c.contract, "severity": c.severity, "kind": kind(c.id),
                        "description": c.description, "sql": c.sql, "remedy": c.remedy} for c in quality.load_checks()])
    results = queries.run("SELECT id, passed, bad FROM meta.dq_results")
    return df.merge(results, on="id", how="left")


# ----------------------------------------------------------------------------- live part 1: checks per engine
def engine_counts(df: pd.DataFrame) -> None:
    """How many checks each engine runs, and which contracts the `engines` field limits to one engine."""
    contracts = quality.load_contracts()
    dbx = len(quality.load_checks("databricks"))                   # skips contracts with engines: [duckdb]
    c1, c2, c3, c4 = st.columns(4, border=True)
    c1.metric(t("live.counts.contracts"), len(contracts))
    c2.metric(t("live.counts.duckdb"), len(df), help=t("live.counts.duckdb_help"))
    c3.metric(t("live.counts.databricks"), dbx, help=t("live.counts.databricks_help"))
    c4.metric(t("live.counts.passing"), f"{int(df.passed.eq(True).sum())} / {len(df)}", help=t("live.counts.passing_help"))
    only = [f"`{c['id']}` ({', '.join(c['engines'])})" for c in contracts if "engines" in c]
    st.caption(t("live.counts.engines", only=", ".join(only) or "-", diff=len(df) - dbx))


# ----------------------------------------------------------------------------- live part 2: from YAML to SQL
def contract_picker(df: pd.DataFrame) -> None:
    """Pick a contract: the YAML file in one tab, the checks generated from it (with their last result) in the other."""
    st.markdown(f"#### {t('live.pick.title')}")
    names = sorted(df.contract.unique())
    contract = st.selectbox(t("live.pick.label"), names, key="acad_contract",
                            index=names.index("silver.events") if "silver.events" in names else 0)
    yaml_tab, checks_tab = st.tabs([t("live.pick.tab_yaml"), t("live.pick.tab_sql")])
    with yaml_tab:
        path = f"2-contracts/{contract}.yaml"
        st.code(academy.read(path), language="yaml", height=420)      # long files scroll inside the box
        st.caption(academy.file_link(path))
    with checks_tab:
        mine = df[df.contract == contract]
        st.caption(t("live.pick.count", n=len(mine)))
        for row in mine.itertuples():
            status = "not_run" if pd.isna(row.passed) else "pass" if bool(row.passed) else "fail"
            color = {"pass": "green", "fail": "red"}.get(status, "gray")
            title = f"{row.id} · {t('live.kinds.' + row.kind)} · {row.severity} · {t('live.status.' + status)}"
            with st.expander(i18n.bidi(title)):
                # description and remedy are written by engineers inside the contract: data, shown as written
                st.markdown(f":{color}-badge[{t('live.status.' + status)}] {ui.md_escape(row.description)}")
                st.code(row.sql, language="sql", wrap_lines=True)
                st.caption(f"{t('live.pick.remedy')}: {row.remedy}")


# ----------------------------------------------------------------------------- live part 3: failing now + chaos lab
def failing_now(df: pd.DataFrame) -> None:
    """The checks that fail after the last build: exactly what the pipeline-ops agent reads first."""
    failing = df[df.passed.eq(False)]
    if failing.empty:
        st.success(t("live.fail.all_pass"), icon=":material/check_circle:")
    else:
        st.warning(t("live.fail.some_fail", n=len(failing)), icon=":material/error:")
        st.dataframe(failing[["id", "severity", "bad", "remedy"]], hide_index=True, width="stretch")
    academy.show_excerpt("src/pulse/agents/team.py", "def get_quality_results", "return {", 8, note=t("live.fail.tool_note"))


def chaos_faults() -> None:
    """Each chaos lab fault breaks a COPY of a file on purpose; one named check must catch it."""
    st.markdown(f"#### {t('live.chaos.title')}")
    rows = []
    for name, text in chaos.FAULTS.items():                         # "what it does   -> check that catches it"
        what = i18n.tl_dict(f"{NS}.live.chaos").get("faults", {}).get(name) or text.split("->")[0].strip()
        rows.append({t("live.chaos.col_fault"): name, t("live.chaos.col_what"): what,
                     t("live.chaos.col_check"): text.split("->")[-1].strip()})
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    learning.page_link("chaos_ops", i18n.t("common.nav.chaos_ops"), icon=":material/science:")
    learning.page_link("data_trust", i18n.t("common.nav.data_trust"), icon=":material/verified:")


# ============================================================================= the lesson, top to bottom
checks = load_checks()

academy.header(t("title"), t("concept"), t("lesson"))
learning.level_picker()
academy.objectives(i18n.tl(f"{NS}.objectives"))
learning.diagram(NS, "overview")

learning.concept(NS, "what_is_contract")

learning.concept(NS, "contract_anatomy")
learning.table(NS, "anatomy")
academy.show_excerpt("2-contracts/gold.articles.yaml", "apiVersion:", "    quality:", 24, note=t("live.excerpt_note"))

learning.concept(NS, "checks")
learning.diagram(NS, "generation")
contract_picker(checks)
academy.show_excerpt("src/pulse/contracts/quality.py", "def checks_for_table", "return out", 40,
                     note=t("live.generator_note"))

learning.concept(NS, "engines")
engine_counts(checks)
learning.table(NS, "prevent_detect")

learning.concept(NS, "contracts_and_agents")
learning.diagram(NS, "incident")
failing_now(checks)
chaos_faults()
learning.table(NS, "tools")

# ----------------------------------------------------------------------------- practise
st.header(t("exercises.title"), anchor="exercises", divider="red")
for ex in i18n.tl(f"{NS}.exercises.items"):
    with st.expander(i18n.bidi(f"{learning.level_label(ex['level'])} · {ex['title']}")):
        st.markdown("\n".join(f"{i}. {step}" for i, step in enumerate(ex["steps"], 1)))

st.subheader(t("mistakes_title"))
for text in i18n.tl(f"{NS}.mistakes"):
    academy.mistake(text)

academy.takeaways(i18n.tl(f"{NS}.takeaways"))

st.header(t("quiz_title"), anchor="quiz", divider="red")
academy.quiz("contracts", i18n.tl(f"{NS}.quiz"))
st.caption(" · ".join(academy.file_link(p) for p in ("2-contracts/README.md", "src/pulse/contracts/quality.py",
                                                     "7-platforms/databricks/notebooks/20_quality.py")))
