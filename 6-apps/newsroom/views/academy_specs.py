"""Academy 6: requirements engineering and spec-driven development (GitHub Spec Kit and the BMAD Method).

The lesson climbs in eight sections, each at three levels (Beginner, Intermediate, Advanced, drawn by learning.py):
requirements basics -> user stories -> non-functional requirements -> traceability -> spec-driven development with
AI agents -> GitHub Spec Kit -> BMAD Method -> how THIS demo did it.

All the texts live in locales/<lang>/academy_specs.yaml. The project facts are never typed in here: the requirement
counts, user stories, tasks and the traceability matrix are parsed live from the markdown files in 1-specs/, and the
contract-check results come from the last build (meta.dq_results). Change a spec file and this page follows.
"""
from __future__ import annotations

import re

import altair as alt
import pandas as pd
import streamlit as st

import academy
import i18n
import learning
import queries
from i18n import t, tl
from pulse.contracts import quality

NS = "academy_specs"                                # this page's locale namespace (locales/<lang>/academy_specs.yaml)

# Which functional requirements make each user story true. The spec does not write this link down, so it is our
# reading of 1-specs/spec.md; the requirement texts themselves are read live from the file.
STORY_TO_FR = {"US-1": ["FR-10", "FR-19", "FR-22"], "US-2": ["FR-13", "FR-09"], "US-3": ["FR-14"],
               "US-4": ["FR-04", "FR-12", "FR-15", "FR-16"], "US-5": ["FR-07", "FR-08", "FR-17"],
               "US-6": ["FR-20", "FR-21"]}

# Words that betray an implementation detail in a user story (the exercise warns about them).
TOOL_WORDS = r"\b(duckdb|streamlit|python|sql|pandas|react|databricks|postgres(ql)?|javascript|database|table|api)\b"


# ----------------------------------------------------------------------------- reading 1-specs/
def spec_tables() -> tuple[pd.DataFrame, pd.DataFrame]:
    """The FR and NFR tables of spec.md (sections '4. Functional...' and '5. Non-functional...')."""
    tables = academy.md_tables("1-specs/spec.md")
    fr = next((tb for k, tb in tables.items() if k.startswith("4.")), pd.DataFrame())
    nfr = next((tb for k, tb in tables.items() if k.startswith("5.")), pd.DataFrame())
    return fr, nfr


def user_stories() -> dict[str, str]:
    """US-1 ... US-n from the bullet list in spec.md: '- **US-1** As an editor, ...'."""
    found = re.findall(r"^- \*\*(US-\d+)\*\* (.+)$", academy.read("1-specs/spec.md"), re.M)
    return dict(found)


def task_list() -> pd.DataFrame:
    """Every task of tasks.md with its checkbox, the requirements it names and its phase (the '## Phase' above it)."""
    rows, phase = [], ""
    for line in academy.read("1-specs/tasks.md").splitlines():
        if line.startswith("## "):
            phase = line[3:].strip()
        found = re.match(r"^- \[([ x])\] \*\*(T\d+)\*\* (?:\[([^\]]+)\] )?(.*)$", line)
        if found:
            done, task, reqs, text = found.groups()
            rows.append({"done": done == "x", "task": task, "reqs": reqs or "", "text": text, "phase": phase})
    return pd.DataFrame(rows, columns=["done", "task", "reqs", "text", "phase"])


def req_ids(text: str) -> set[str]:
    """Requirement IDs named in a task tag: 'FR-18, FR-19..21' -> {'FR-18', 'FR-19', 'FR-20', 'FR-21'}."""
    ids = set(re.findall(r"N?FR-\d+", text))
    for kind, first, last in re.findall(r"(N?FR)-(\d+)\.\.(\d+)", text):      # a range such as FR-19..21
        ids |= {f"{kind}-{n:02d}" for n in range(int(first), int(last) + 1)}
    return ids


def plain_id(cell: str) -> str:
    """'**FR-07**' -> 'FR-07' (the ID column of spec.md is bold)."""
    return academy.plain(cell).strip()


def source_caption(path: str) -> None:
    st.caption(t(f"{NS}.demo.source", link=academy.file_link(path)))


# ----------------------------------------------------------------------------- small interactive pieces
def sorter() -> None:
    """Mini game: is each statement a functional or a non-functional requirement? Feedback at once."""
    with st.container(border=True):
        st.markdown(f"**{t(f'{NS}.sorter.title')}**")
        st.caption(t(f"{NS}.sorter.hint"))
        names = {"fr": t(f"{NS}.sorter.fr"), "nfr": t(f"{NS}.sorter.nfr")}
        for i, item in enumerate(tl(f"{NS}.sorter.items")):
            pick = st.segmented_control(item["text"], ["fr", "nfr"], format_func=names.get, key=f"specs_sort_{i}")
            if pick is None:                              # not answered yet
                continue
            if pick == item["answer"]:
                st.success(f"{t(f'{NS}.sorter.right')} {item['why']}", icon=":material/check_circle:")
            else:
                st.error(f"{t(f'{NS}.sorter.wrong')} {item['why']}", icon=":material/cancel:")


def live_story(fr: pd.DataFrame) -> None:
    """Pick a user story from spec.md and see the functional requirements (with acceptance tests) behind it."""
    stories = user_stories()
    if not stories:
        return
    st.subheader(t(f"{NS}.demo.story_title"))
    story = st.selectbox(t(f"{NS}.demo.story_pick"), list(stories), key="specs_story")
    st.info(f"**{story}** {stories[story]}", icon=":material/person:")
    st.markdown(t(f"{NS}.demo.story_reqs"))
    wanted = STORY_TO_FR.get(story, [])
    rows = fr[fr.iloc[:, 0].map(plain_id).isin(wanted)] if not fr.empty else fr
    if rows.empty:
        st.caption(t(f"{NS}.demo.no_reqs"))
    else:
        st.dataframe(rows.map(academy.plain), hide_index=True, width="stretch")
    st.caption(t(f"{NS}.demo.files_note"))


def newest_feature(fr: pd.DataFrame, tasks: pd.DataFrame, matrix: pd.DataFrame) -> None:
    """The last phase of tasks.md as a worked example: its new FRs, its tasks and their traceability rows.

    'New' FRs are the ones named in the last phase and in no earlier phase, so the section stays right when the
    next feature is added as a new phase.
    """
    if tasks.empty or fr.empty:
        return
    last_phase = tasks.phase.iloc[-1]
    in_last = tasks[tasks.phase == last_phase]
    earlier = set().union(*[req_ids(r) for r in tasks[tasks.phase != last_phase].reqs]) if len(tasks) > len(in_last) else set()
    new = sorted(set().union(*[req_ids(r) for r in in_last.reqs]) - earlier)
    new = [r for r in new if r.startswith("FR-")] or [plain_id(c) for c in fr.iloc[-4:, 0]]   # fallback: last four FRs
    st.subheader(t(f"{NS}.demo.new_title", first=new[0], last=new[-1]))
    st.caption(f"{last_phase} · {t(f'{NS}.demo.new_intro')}")
    reqs_tab, tasks_tab, trace_tab = st.tabs([t(f"{NS}.demo.new_reqs"), t(f"{NS}.demo.new_tasks"), t(f"{NS}.demo.new_trace")])
    with reqs_tab:
        st.dataframe(fr[fr.iloc[:, 0].map(plain_id).isin(new)].map(academy.plain), hide_index=True, width="stretch")
    with tasks_tab:
        for task in in_last.itertuples():
            box = ":material/check_box:" if task.done else ":material/check_box_outline_blank:"
            st.markdown(f"{box} **{task.task}** `{task.reqs}` {academy.plain(task.text)}")
    with trace_tab:
        st.dataframe(matrix[matrix.iloc[:, 0].isin(new)].map(academy.plain), hide_index=True, width="stretch")
    source_caption("1-specs/tasks.md")


def tasks_chart(tasks: pd.DataFrame) -> None:
    """A bar per phase of tasks.md: green = done, ITI red = still open."""
    st.markdown(f"**{t(f'{NS}.demo.phases_title')}**")
    done, open_ = t(f"{NS}.demo.done"), t(f"{NS}.demo.open")
    status = tasks.done.map({True: done, False: open_})
    per_phase = tasks.assign(status=status).groupby(["phase", "status"]).size().reset_index(name="n")
    chart = alt.Chart(per_phase).mark_bar(cornerRadiusEnd=4).encode(
        x=alt.X("n:Q", title=t(f"{NS}.demo.tasks_axis"), stack=True),
        y=alt.Y("phase:N", title=None, sort=list(dict.fromkeys(tasks.phase))),           # file order, not A-Z
        color=alt.Color("status:N", scale=alt.Scale(domain=[done, open_], range=["#0aac23", "#C3272E"]),
                        legend=alt.Legend(orient="bottom", title=None)),
        tooltip=[alt.Tooltip("phase:N", title=t(f"{NS}.demo.phase_axis")), "status:N",
                 alt.Tooltip("n:Q", title=t(f"{NS}.demo.tasks_axis"))],
    ).properties(height=alt.Step(30))
    st.altair_chart(chart)
    st.caption(t(f"{NS}.demo.phases_caption"))


def explorer(fr: pd.DataFrame, nfr: pd.DataFrame, tasks: pd.DataFrame, matrix: pd.DataFrame) -> None:
    """Follow one requirement: its text, acceptance test, files, tasks, the place in the app and its live checks."""
    if matrix.empty:
        return
    st.subheader(t(f"{NS}.demo.explorer_title"))
    st.markdown(t(f"{NS}.demo.explorer_intro"))
    labels = {r[0]: i18n.bidi(f"{r[0]}  {r[1]}") for r in matrix.itertuples(index=False)}        # 'FR-19  Subcategories'
    req = st.selectbox(t(f"{NS}.demo.requirement"), list(labels), format_func=labels.get, key="specs_req")
    row = matrix[matrix.iloc[:, 0] == req].iloc[0]
    both = pd.concat([fr, nfr], ignore_index=True)
    spec_row = both[both.iloc[:, 0].map(plain_id) == req] if not both.empty else both

    with st.container(border=True):
        if not spec_row.empty:
            st.markdown(f"**{t(f'{NS}.demo.req_text')}** {spec_row.iloc[0, 1]}")
            st.markdown(f"**{t(f'{NS}.demo.acceptance')}** {spec_row.iloc[0, 2]}")
        left, mid, right = st.columns(3, gap="large")
        with left:
            st.markdown(f"**{t(f'{NS}.demo.implemented')}**")
            files = academy.paths_in(row.iloc[2])               # backticked paths that really exist -> GitHub links
            st.markdown("  \n".join(academy.file_link(f) for f in files) or row.iloc[2])
        with mid:
            st.markdown(f"**{t(f'{NS}.demo.tasks')}**")
            mine = tasks[tasks.reqs.map(lambda r: req in req_ids(r))]
            for task in mine.itertuples():
                box = ":material/check_box:" if task.done else ":material/check_box_outline_blank:"
                st.markdown(f"{box} **{task.task}** {academy.plain(task.text)}")
            if mine.empty:
                st.caption(t(f"{NS}.demo.no_task"))
        with right:
            st.markdown(f"**{t(f'{NS}.demo.see_it')}**")
            st.markdown(row.iloc[4])
        st.markdown(f"**{t(f'{NS}.demo.proven')}**  \n{academy.plain(row.iloc[3])}")
        live_checks(row.iloc[3])
        st.caption(t(f"{NS}.demo.files_note"))


def live_checks(proof: str) -> None:
    """The backticked names in a 'Proven by' cell that are real contract checks, with their result from the last build."""
    check_ids = {c.id for c in quality.load_checks()}
    proven = [n for n in re.findall(r"`([^`]+)`", proof) if n in check_ids]
    if not proven:
        return
    status = queries.run(f"SELECT id, passed, bad FROM meta.dq_results WHERE id IN ({queries.marks(proven)}) ORDER BY id",
                         proven)
    result = status.passed.map({True: t(f"{NS}.demo.pass"), False: t(f"{NS}.demo.fail")})
    table = pd.DataFrame({t(f"{NS}.demo.col_check"): status.id, t(f"{NS}.demo.col_result"): result,
                          t(f"{NS}.demo.col_bad"): status.bad})
    st.dataframe(table, hide_index=True, width="stretch")
    st.caption(t(f"{NS}.demo.status_caption"))


def exercise(fr: pd.DataFrame) -> None:
    """Hands-on: write a user story with Given/When/Then, get a review and a row ready for spec.md."""
    st.header(t(f"{NS}.exercise.title"), anchor="exercise", divider="red")
    st.markdown(t(f"{NS}.exercise.intro"))
    st.pills(t(f"{NS}.exercise.ideas_label"), tl(f"{NS}.exercise.ideas"), key="specs_idea")
    with st.form("specs_story_form"):
        c1, c2, c3 = st.columns(3)
        role = c1.text_input(t(f"{NS}.exercise.role"))
        goal = c2.text_input(t(f"{NS}.exercise.goal"))
        benefit = c3.text_input(t(f"{NS}.exercise.benefit"))
        given = st.text_input(t(f"{NS}.exercise.given"))
        when = st.text_input(t(f"{NS}.exercise.when"))
        then = st.text_input(t(f"{NS}.exercise.then"))
        sent = st.form_submit_button(t(f"{NS}.exercise.check"), icon=":material/fact_check:")
    if sent:
        text = " ".join([role, goal, benefit, given, when, then])
        checks = {                                          # each rule is one line of a reviewer's checklist
            "role": bool(role.strip()),
            "benefit": bool(benefit.strip()),
            "gwt": all(part.strip() for part in (given, when, then)),
            "measurable": any(ch.isdigit() for ch in then),   # a number makes the result checkable
            "no_tools": not re.search(TOOL_WORDS, text, re.I),
            "short": 0 < len(goal.split()) <= 20,
        }
        for key, ok in checks.items():
            icon = ":material/check_circle:" if ok else ":material/error:"
            st.markdown(f"{icon} {t(f'{NS}.exercise.checks.{key}')}")
        if all(checks.values()):
            st.success(t(f"{NS}.exercise.all_good"), icon=":material/celebration:")
        next_id = f"FR-{len(fr) + 1:02d}"                   # the next free ID in spec.md: IDs are never reused
        story = t(f"{NS}.exercise.story_line", role=role, goal=goal, benefit=benefit)
        gwt = t(f"{NS}.exercise.gwt_line", given=given, when=when, then=then)
        st.markdown(t(f"{NS}.exercise.preview"))
        st.code(f"| **{next_id}** | {story} | {gwt} |", language="markdown", wrap_lines=True)
    with st.expander(t(f"{NS}.exercise.model_title"), icon=":material/lightbulb:"):
        st.markdown(t(f"{NS}.exercise.model"))


# ============================================================================= the page
academy.header(t(f"{NS}.title"), t(f"{NS}.concept"), t(f"{NS}.lesson"))
learning.level_picker()

with st.container(border=True):                         # learning goals first: the reader knows where this goes
    st.markdown(f"**{t(f'{NS}.goals_title')}**")
    st.markdown("\n".join(f"- {goal}" for goal in tl(f"{NS}.goals")))
    st.caption(t(f"{NS}.time"))

learning.diagram(NS, "flow", height=220)

# 1-4: classic requirements engineering
learning.concept(NS, "requirements_basics")
learning.diagram(NS, "re_cycle", height=200)
learning.concept(NS, "user_stories")
learning.concept(NS, "nfr")
learning.table(NS, "fr_nfr")
sorter()
learning.concept(NS, "traceability")
learning.diagram(NS, "trace", height=200)

# 5-7: spec-driven development with AI agents
learning.concept(NS, "spec_driven")
learning.concept(NS, "spec_kit")
learning.table(NS, "speckit")
learning.concept(NS, "bmad")
learning.diagram(NS, "bmad", height=320)
learning.table(NS, "compare")

# 8: how this demo did it, everything read live from 1-specs/
learning.concept(NS, "specs_in_demo")
fr, nfr = spec_tables()
tasks = task_list()
trace = academy.md_tables("1-specs/traceability.md")
parts = [tb for k, tb in trace.items() if "requirements" in k.lower()]          # the FR table and the NFR table
# The two tables name their 'Proven by' column slightly differently: stack them by position under the FR headers.
matrix = pd.concat([tb.set_axis(parts[0].columns, axis=1) for tb in parts], ignore_index=True) if parts else pd.DataFrame()
principles = next(iter(academy.md_tables("1-specs/constitution.md").values()), pd.DataFrame())

c1, c2, c3, c4 = st.columns(4, border=True)
c1.metric(t(f"{NS}.demo.metrics.fr"), len(fr))
c2.metric(t(f"{NS}.demo.metrics.nfr"), len(nfr))
c3.metric(t(f"{NS}.demo.metrics.tasks"), f"{int(tasks.done.sum())} / {len(tasks)}")
c4.metric(t(f"{NS}.demo.metrics.principles"), len(principles))

with st.expander(t(f"{NS}.demo.files_title"), icon=":material/folder_open:"):
    files = next(iter(academy.md_tables("1-specs/README.md").values()), pd.DataFrame())
    st.dataframe(files.map(academy.plain), hide_index=True, width="stretch")
    source_caption("1-specs/README.md")
with st.expander(t(f"{NS}.demo.constitution_title"), icon=":material/gavel:"):
    for row in principles.itertuples(index=False):
        st.markdown(f"**{row[0]}. {academy.plain(row[1])}** {row[2]}  \n*{t(f'{NS}.demo.where')}* {row[3]}")
    source_caption("1-specs/constitution.md")

live_story(fr)
newest_feature(fr, tasks, matrix)
tasks_chart(tasks)
with st.expander(t(f"{NS}.demo.bmad_title"), icon=":material/groups:"):
    bmad = next(iter(academy.md_tables("1-specs/bmad-mapping.md").values()), pd.DataFrame())
    st.dataframe(bmad.map(academy.plain), hide_index=True, width="stretch")
    source_caption("1-specs/bmad-mapping.md")
explorer(fr, nfr, tasks, matrix)
with st.expander(t(f"{NS}.demo.matrix_title"), icon=":material/table_view:"):
    st.dataframe(matrix.map(academy.plain), hide_index=True, width="stretch")
    source_caption("1-specs/traceability.md")
with st.expander(t(f"{NS}.demo.gaps_title"), icon=":material/report:"):
    st.markdown(academy.excerpt("1-specs/traceability.md", "## Gaps", None, 8))

# Practice, mistakes, self-check
exercise(fr)
st.header(t(f"{NS}.mistakes_title"), anchor="mistakes", divider="red")
for text in tl(f"{NS}.mistakes"):
    st.warning(text, icon=":material/warning:")
st.header(t(f"{NS}.quiz_title"), anchor="quiz", divider="red")
questions = tl(f"{NS}.quiz")
score = academy.quiz("specs", questions)
st.caption(t(f"{NS}.score", score=score, total=len(questions)))
learning.page_link("academy_quiz", t(f"{NS}.next"), icon=":material/arrow_forward:")
