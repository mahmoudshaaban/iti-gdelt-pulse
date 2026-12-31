"""Academy 6, requirements engineering and spec-driven development (GitHub Spec Kit and the BMAD Method).

Everything is parsed live from 1-specs/: the constitution, the FR/NFR tables, the tasks and the traceability matrix.
The traceability explorer follows one requirement to its tasks, files, contract checks and their current status.
"""
from __future__ import annotations

import re

import altair as alt
import pandas as pd
import streamlit as st

import academy
import queries
import ui
from pulse.contracts import quality

academy.header("Requirements & spec-driven development", "Requirements engineering",
               "The specification, not the prompt, is the source of truth. People and AI coding agents read the spec, "
               "plan, slice the plan into tasks, and build.")

# ----------------------------------------------------------------------------- the flow
left, right = st.columns([3, 2], gap="large")
with left:
    ui.mermaid("""flowchart LR
  C("speckit-constitution<br/>constitution.md") --> S("speckit-specify<br/>spec.md")
  S --> P("speckit-plan<br/>plan.md") --> T("speckit-tasks<br/>tasks.md") --> I("speckit-implement<br/>code")
  I --> K[contract checks + tests]
  K -.->|traceability.md| S""", height=180)
with right:
    st.markdown("[GitHub Spec Kit](https://github.com/github/spec-kit) is a light command flow that leaves a few "
                "markdown files per feature. The [BMAD Method](https://docs.bmad-method.org/) runs the same idea as an "
                "agile team of AI personas (analyst, PM, architect, PO, developer). This repo uses Spec Kit file names "
                "and maps the BMAD roles on top.")

# ----------------------------------------------------------------------------- constitution and spec
spec_tables = academy.md_tables("1-specs/spec.md")
fr = next((t for k, t in spec_tables.items() if k.startswith("4.")), pd.DataFrame())
nfr = next((t for k, t in spec_tables.items() if k.startswith("5.")), pd.DataFrame())
tasks_text = academy.read("1-specs/tasks.md")
tasks = pd.DataFrame(re.findall(r"^- \[([ x])\] \*\*(T\d+)\*\* (?:\[([^\]]+)\] )?(.*)$", tasks_text, re.M),
                     columns=["done", "task", "reqs", "text"])
tasks["done"] = tasks.done == "x"
c1, c2, c3, c4 = st.columns(4, border=True)
c1.metric("Functional requirements", len(fr))
c2.metric("Non-functional requirements", len(nfr))
c3.metric("Tasks done", f"{int(tasks.done.sum())} / {len(tasks)}")
c4.metric("Constitution principles", len(next(iter(academy.md_tables("1-specs/constitution.md").values()), [])))

tab_const, tab_spec, tab_tasks, tab_bmad = st.tabs(["Constitution", "Spec: FR and NFR", "Tasks by phase", "BMAD personas"])
with tab_const:
    principles = next(iter(academy.md_tables("1-specs/constitution.md").values()), pd.DataFrame())
    for row in principles.itertuples(index=False):
        with st.expander(f"{row[0]}. {academy.plain(row[1])}"):
            st.markdown(f"{row[2]}  \n\n**Where you can see it:** {row[3]}")
    academy.why("Specs change every week; these rules change rarely, and only on purpose. A plan that breaks one must say so.")
with tab_spec:
    kind = st.radio("Show", ["Functional (FR)", "Non-functional (NFR)"], horizontal=True, key="acad_spec_kind")
    table = fr if kind.startswith("Functional") else nfr
    st.dataframe(table.map(academy.plain), hide_index=True, width="stretch", height=420)
    academy.mistake("A requirement without an acceptance test ('the app should be fast'). Write how anyone can check it: "
                    "'a fresh build takes under 30 seconds'.")
with tab_tasks:
    # The phase of a task is the last '## Phase' heading above it.
    phase, phases = "", {}
    for line in tasks_text.splitlines():
        if line.startswith("## "):
            phase = line[3:].strip()
        found = re.match(r"^- \[[ x]\] \*\*(T\d+)\*\*", line)
        if found:
            phases[found.group(1)] = phase
    tasks["phase"] = tasks.task.map(phases)
    per_phase = tasks.assign(status=tasks.done.map({True: "done", False: "open"})).groupby(["phase", "status"]).size()
    st.altair_chart(alt.Chart(per_phase.reset_index(name="tasks")).mark_bar(cornerRadiusEnd=4).encode(
        x=alt.X("tasks:Q", title="Tasks", stack=True), y=alt.Y("phase:N", title=None, sort=list(dict.fromkeys(tasks.phase))),
        color=alt.Color("status:N", scale=alt.Scale(domain=["done", "open"], range=["#0aac23", "#C3272E"]),
                        legend=alt.Legend(orient="bottom")),
        tooltip=["phase", "status", "tasks"]).properties(height=alt.Step(34)))
    st.caption("Parsed from 1-specs/tasks.md: `[x]` = exists today, `[ ]` = still open. Open tasks are honest gaps.")
with tab_bmad:
    bmad = next(iter(academy.md_tables("1-specs/bmad-mapping.md").values()), pd.DataFrame())
    st.dataframe(bmad.map(academy.plain), hide_index=True, width="stretch")
    st.caption(f"From {academy.file_link('1-specs/bmad-mapping.md')}")

# ----------------------------------------------------------------------------- traceability explorer
st.subheader("Traceability explorer: follow one requirement")
st.markdown("The key lesson: **every requirement is traceable to code and to a test.** Pick a requirement and follow it.")
trace_tables = academy.md_tables("1-specs/traceability.md")
matrix = pd.concat([t for k, t in trace_tables.items() if "requirements" in k.lower()], ignore_index=True)
labels = {r.Req: f"{r.Req}  {r[1]}" for r in matrix.itertuples(index=False)}
req = st.selectbox("Requirement", list(labels), format_func=labels.get, key="acad_req")
row = matrix[matrix.Req == req].iloc[0]
spec_row = pd.concat([fr, nfr], ignore_index=True)
spec_row = spec_row[spec_row.iloc[:, 0].map(academy.plain) == req]

with st.container(border=True):
    if not spec_row.empty:
        st.markdown(f"**Requirement.** {spec_row.iloc[0, 1]}")
        st.markdown(f"**Acceptance test.** {spec_row.iloc[0, 2]}")
    left, mid, right = st.columns(3, gap="large")
    with left:
        st.markdown("**Implemented in**")
        files = academy.paths_in(row.iloc[2])
        st.markdown("  \n".join(academy.file_link(f) for f in files) or row.iloc[2])
    with mid:
        st.markdown("**Tasks**")
        mine = tasks[tasks.reqs.str.contains(rf"\b{re.escape(req)}\b", regex=True)]
        for t in mine.itertuples():
            box = ":material/check_box:" if t.done else ":material/check_box_outline_blank:"
            st.markdown(f"{box} **{t.task}** {academy.plain(t.text)}")
        if mine.empty:
            st.caption("No task names this requirement.")
    with right:
        st.markdown("**Where you see it**")
        st.markdown(row.iloc[4])

    # Proven by: the backticked names that are real contract checks, with their status from the last build.
    named = re.findall(r"`([^`]+)`", row.iloc[3])
    check_ids = {c.id for c in quality.load_checks()}
    proven = [n for n in named if n in check_ids]
    st.markdown("**Proven by**  \n" + academy.plain(row.iloc[3]))
    if proven:
        status = queries.run(f"SELECT id, passed, bad FROM meta.dq_results WHERE id IN ({queries.marks(proven)}) ORDER BY id",
                             proven)
        st.dataframe(status.assign(result=status.passed.map({True: "pass", False: "fail"}))[["id", "result", "bad"]],
                     hide_index=True, width="stretch")
        st.caption("Live status of the contract checks named in the matrix (meta.dq_results).")

academy.note("Read a row left to right to see where a requirement lives and what proves it. Read it right to left "
             "when a check fails: you learn which promise to the user is broken.")
gaps = academy.excerpt("1-specs/traceability.md", "## Gaps", None, 8)
with st.expander("Honest gaps in the matrix"):
    st.markdown(gaps)
st.page_link("views/academy_quiz.py", label="Exercise: add a Sports domain, spec first (Quiz & discussion)",
             icon=":material/arrow_forward:")
