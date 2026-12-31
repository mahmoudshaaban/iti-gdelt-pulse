"""Academy 4, data contracts: ODCS-style YAML in, SQL checks out, results stored for people and agents.

The counts on this page come from pulse.contracts.quality (the code that really generates the checks) and from
meta.dq_results (the result of the last build). Pick a contract to see its YAML next to the SQL generated from it.
"""
from __future__ import annotations

import altair as alt
import pandas as pd
import streamlit as st

import academy
import queries
import ui
from pulse.contracts import quality
from pulse.ops import chaos

academy.header("Data contracts", "Data contracts",
               "A promise from the team that produces a table to everyone who uses it: these columns exist, these rules "
               "hold, or you will know.")

checks = quality.load_checks()                               # exactly what the pipeline runs after every build


def kind(check_id: str) -> str:
    """Which part of the contract generated this check (see the table in 2-contracts/README.md)."""
    for suffix in ("schema", "required", "unique"):
        if check_id.endswith("." + suffix):
            return suffix
    return "quality (hand-written SQL)"


df = pd.DataFrame([{"id": c.id, "contract": c.contract, "layer": c.layer, "severity": c.severity, "kind": kind(c.id),
                    "description": c.description, "sql": c.sql, "remedy": c.remedy} for c in checks])
results = queries.run("SELECT id, passed, bad FROM meta.dq_results")
df = df.merge(results, on="id", how="left")

c1, c2, c3, c4 = st.columns(4, border=True)
c1.metric("Contracts", df.contract.nunique())
c2.metric("Generated checks", len(df))
c3.metric("error / warn", f"{(df.severity == 'error').sum()} / {(df.severity == 'warn').sum()}")
c4.metric("Passing now", f"{int(df.passed.eq(True).sum())} / {len(df)}")

left, right = st.columns([3, 2], gap="large")
with left:
    by_kind = df.groupby(["kind", "severity"]).size().reset_index(name="checks")
    st.altair_chart(alt.Chart(by_kind).mark_bar(cornerRadiusEnd=4).encode(
        x=alt.X("checks:Q", title="Checks"), y=alt.Y("kind:N", title=None, sort="-x", axis=alt.Axis(labelLimit=260)),
        color=alt.Color("severity:N", scale=alt.Scale(domain=["error", "warn"], range=["#C3272E", "#f2a600"]),
                        legend=alt.Legend(orient="bottom")),
        tooltip=["kind", "severity", "checks"]).properties(height=alt.Step(40), title="Checks by kind and severity"))
with right:
    ui.mermaid("""flowchart TB
  Y[2-contracts/*.yaml] --> Q[quality.py]
  Q -->|properties| S[schema check]
  Q -->|required: true| R[NULL check]
  Q -->|unique: true| U[duplicate check]
  Q -->|quality: SQL| H[hand-written rule]
  S & R & U & H --> D[(meta.dq_results)]""", height=300, source=False)

st.markdown("Every check is **one SQL query returning one number, `bad`**. `bad = 0` means pass. "
            "`error` means stop trusting the table; `warn` means a person should look.")

# ----------------------------------------------------------------------------- pick a contract
st.subheader("From YAML to SQL: pick a contract")
contract = st.selectbox("Contract", sorted(df.contract.unique()), key="acad_contract",
                        index=sorted(df.contract.unique()).index("silver.events") if "silver.events" in set(df.contract) else 0)
yaml_tab, checks_tab = st.tabs(["The contract (YAML)", "The checks generated from it (SQL)"])
with yaml_tab:
    path = f"2-contracts/{contract}.yaml"
    st.code(academy.read(path), language="yaml", height=460)          # long files scroll inside the box
    st.caption(f"Read live from {academy.file_link(path)}")
with checks_tab:
    mine = df[df.contract == contract]
    st.caption(f"{len(mine)} checks. Open one to see its SQL and the remedy written for the engineer on call.")
    for row in mine.itertuples():
        status = "not run" if pd.isna(row.passed) else "pass" if bool(row.passed) else "fail"
        color = {"pass": "green", "fail": "red"}.get(status, "gray")
        with st.expander(f"{row.id} · {row.kind} · {row.severity} · {status}"):
            st.markdown(f":{color}-badge[{status}] {ui.md_escape(row.description)}")
            st.code(row.sql, language="sql")
            st.caption(f"Remedy: {row.remedy}")

academy.why("The contract is readable by people (review it in a pull request) and executable by machines. The same "
            "YAML runs on DuckDB and on Databricks (notebooks/20_quality.py), so both engines agree on 'good data'.")
academy.mistake("Writing engine-specific SQL in a check (a regex, a DuckDB-only function). Then the Databricks run "
                "breaks. Keep checks portable: TRY_CAST, CASE, COUNT, LIKE, sub-queries.")
academy.show_excerpt("src/pulse/contracts/quality.py", "def checks_for_table", "return out", 40,
                     note="The whole generator: about 30 lines")

# ----------------------------------------------------------------------------- prevent vs detect
st.subheader("Prevent and detect: expectations vs checks")
left, right = st.columns(2)
with left:
    st.markdown("**Prevent (inside the pipeline).** Lakeflow expectations act while rows are written: warn, drop "
                "the row, or fail the update.")
    academy.show_excerpt("7-platforms/databricks/pipeline/02_silver.sql", "CONSTRAINT event_id_present", None, 3)
with right:
    st.markdown("**Detect (after the build).** Contract checks look at whole tables: counts, duplicates, "
                "reconciliation between layers, and they store the result.")
    academy.show_excerpt("2-contracts/silver.events.yaml", "- id: silver.events.quad_class_valid", None, 5)

# ----------------------------------------------------------------------------- chaos lab
st.subheader("Prove the alarms work: the chaos lab")
faults = pd.DataFrame([{"fault": name, "what it does": text.split("->")[0].strip(),
                        "check that catches it": text.split("->")[-1].strip()} for name, text in chaos.FAULTS.items()])
st.dataframe(faults, hide_index=True, width="stretch")
st.caption("Read from `chaos.FAULTS` in src/pulse/ops/chaos.py. "
           "Each fault writes a broken COPY; the clean file is never touched.")
if ui.PUBLIC_DEMO:
    st.caption("On the shared link the chaos lab is read-only. " + ui.PUBLIC_NOTE)
st.page_link("views/chaos_ops.py", label="Open the Chaos lab + Ops page", icon=":material/science:")
academy.note("Inject `corrupt_zip`, show the failing check on Data trust, then let the pipeline-ops agent propose a fix "
             "and press Approve. That is the whole contract story in five minutes.")
