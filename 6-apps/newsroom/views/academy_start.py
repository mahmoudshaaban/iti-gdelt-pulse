"""Academy, start here: what you will learn, the learning roadmap, and how GDELT Pulse was built end to end.

The lesson of this page: a data product is built in layers, and each layer is one folder of this repository
(1-specs -> 2-contracts -> 3-semantics -> 4-pipelines -> 5-agents -> 6-apps -> 7-platforms / 8-ops).
The page, top to bottom:
  1. what the reader will learn, and their level (Beginner / Intermediate / Advanced)
  2. the learning path: one card per Academy page, with its minutes, levels and a link
  3. the learning roadmap and the concept map, both GENERATED from the other pages' locale files
     (their `sections` and `see_also`), so they stay correct when a lesson changes
  4. three levelled sections: what this demo is, how we built it, where AI / ontology / semantics are used,
     with two diagrams whose blocks link to the lessons that explain them, and one table
  5. a step-by-step walk through the build, with a real excerpt read live from the repository files
  6. a short check for understanding

Every visible text comes from locales/<lang>/academy_start.yaml, so the page reads the same in English, Arabic and
German. Code excerpts, file paths and folder names are data and stay as they are.
"""
from __future__ import annotations

from collections import Counter
from typing import Any

import streamlit as st
import yaml

import academy
import i18n
import learning
import ui
from i18n import is_rtl, t, tl, tl_dict

NS = "academy_start"                               # this page's locale namespace

academy.header(t(f"{NS}.title"), t(f"{NS}.concept"), t(f"{NS}.lesson"))
learning.level_picker()

# ----------------------------------------------------------------------------- 1. what you will learn
st.markdown(t(f"{NS}.intro"))
academy.objectives(tl(f"{NS}.outcomes"))

# ----------------------------------------------------------------------------- 2. the learning path
# One tuple per stop: (page = views/<page>.py and its locale namespace, key under academy_start.path, minutes, icon).
# The order is the teaching order: concepts first, then this project's map, then the quiz.
PATH = [
    ("academy_foundations", "foundations", 20, ":material/layers:"),
    ("academy_ontology", "ontology", 20, ":material/hub:"),
    ("academy_contracts", "contracts", 15, ":material/handshake:"),
    ("academy_agents", "agents", 20, ":material/smart_toy:"),
    ("academy_specs", "specs", 20, ":material/checklist:"),
    ("learn", "map", 10, ":material/map:"),
    ("academy_quiz", "quiz", 10, ":material/quiz:"),
]


def sections_of(page: str) -> dict[str, Any]:
    """The levelled sections a page defines in its locale file ({} until that page is written), in reading order.

    The roadmap reads every lesson's file: a typo in one of them must not break this page, so it shows an empty column.
    """
    try:
        sections = tl_dict(f"{page}.sections")
    except yaml.YAMLError:                         # a broken locale file of another page: skip it here
        return {}
    return {key: value for key, value in sections.items() if isinstance(value, dict)}


def levels_of(sections: dict[str, Any]) -> list[str]:
    """Which levels (beginner, intermediate, advanced) the sections of a page cover."""
    return [lv for lv in learning.LEVELS if any(isinstance(s.get(lv), dict) for s in sections.values())]


def badge(number: int) -> str:
    """A round ITI-red badge with the step number. White on red reads well on light and dark pages."""
    return (f"<div style='width:2.4rem;height:2.4rem;border-radius:50%;background:#C3272E;color:white;"
            f"display:flex;align-items:center;justify-content:center;font-weight:700;font-size:1.1rem'>{number}</div>")


st.subheader(t(f"{NS}.path_title"))
st.caption(t(f"{NS}.path_caption", n=len(PATH), minutes=sum(minutes for _, _, minutes, _ in PATH)))
for number, (page, key, minutes, icon) in enumerate(PATH, 1):
    sections = sections_of(page)
    with st.container(border=True):
        # Three columns: the number, what the page teaches (with its level flags), and the link.
        num_col, text_col, link_col = st.columns([1, 7, 3], vertical_alignment="center")
        num_col.markdown(badge(number), unsafe_allow_html=True)
        flags = " ".join(learning.level_badge(lv) for lv in levels_of(sections))
        count = f" · {t(f'{NS}.sections_count', n=len(sections))}" if sections else ""
        text_col.markdown(f"**{t(f'{NS}.path.{key}.title')}**{count}  \n{t(f'{NS}.path.{key}.text')}  \n{flags}")
        with link_col:
            learning.page_link(page, t(f"{NS}.open", minutes=minutes), icon=icon)
learning.page_link("feed", t(f"{NS}.product_link"), icon=":material/newspaper:")

st.divider()

# ----------------------------------------------------------------------------- 3. the roadmap and the concept map
LESSONS = [stop for stop in PATH if stop[0] not in ("learn", "academy_quiz")]   # the pages that have sections


def mm(text: str) -> str:
    """Make a text safe inside a Mermaid label ["..."]: no double quotes, no line breaks."""
    return " ".join(str(text).replace('"', "'").split())


def roadmap_code() -> str:
    """A Mermaid flowchart: one column per lesson page, its sections stacked in reading order, pages in path order."""
    lines = ["flowchart LR"]
    for number, (page, key, _, _) in enumerate(LESSONS, 1):
        lines.append(f'  subgraph P{number}["{number} · {mm(t(f"{NS}.path.{key}.title"))}"]')
        lines.append("    direction TB")
        ids = [f"P{number}_{i}" for i in range(len(sections_of(page)))]   # short ids: section ids may clash with Mermaid words
        for node, section in zip(ids, sections_of(page).values(), strict=True):
            lines.append(f'    {node}["{mm(section.get("title", ""))}"]')
        lines += [f"    {a} --> {b}" for a, b in zip(ids, ids[1:], strict=False)]   # reading order inside the page
        if not ids:                                                               # page not written yet: one placeholder
            lines.append(f'    P{number}_0["{mm(t(f"{NS}.roadmap_empty"))}"]')
        lines.append("  end")
    lines.append(" --> ".join(f"P{n}" for n in range(1, len(LESSONS) + 1)))
    lines.append(f'  P{len(LESSONS)} --> MAP["{mm(t(f"{NS}.path.map.title"))}"] --> QUIZ["{mm(t(f"{NS}.path.quiz.title"))}"]')
    return "\n".join(lines)


def concept_map_code() -> str | None:
    """A Mermaid flowchart of the cross-references (see_also) between pages; arrow label = how many. None if no links."""
    pages = [NS] + [page for page, *_ in LESSONS]
    edges: Counter[tuple[str, str]] = Counter()
    for page in pages:
        for section in sections_of(page).values():
            for ref in section.get("see_also") or []:
                target = str(ref.get("page", page))
                if target != page and target in pages:                # links inside one page are not drawn
                    edges[(page, target)] += 1
    if not edges:
        return None
    nodes = [f'  {page}["{mm(t(f"common.nav.{page}"))}"]' for page in pages]
    arrows = [f'  {a} -->|"{n}"| {b}' for (a, b), n in sorted(edges.items())]   # sorted: the same diagram every run
    return "\n".join(["flowchart LR", *nodes, *arrows])


st.subheader(t(f"{NS}.roadmap_title"))
st.markdown(t(f"{NS}.roadmap_intro"))
ui.mermaid(roadmap_code(), height=640)

# Under the picture, the same roadmap as cards: every section is a link that opens the page at that section.
st.caption(t(f"{NS}.roadmap_cards"))
for number, (page, key, _, icon) in enumerate(LESSONS, 1):
    sections = sections_of(page)
    with st.expander(i18n.bidi(f"{number} · {t(f'{NS}.path.{key}.title')}"), icon=icon):
        if not sections:
            st.caption(t(f"{NS}.roadmap_empty"))
        cols = st.columns(2)
        for i, (section_id, section) in enumerate(sections.items()):
            with cols[i % 2]:
                learning.page_link(page, str(section.get("title", section_id)), section=section_id,
                                   icon=":material/arrow_outward:")

st.markdown(f"#### {t(f'{NS}.concept_map_title')}")
st.caption(t(f"{NS}.concept_map_intro"))
code = concept_map_code()
if code:
    ui.mermaid(code, height=420)
else:
    st.caption(t(f"{NS}.concept_map_empty"))

st.divider()

# ----------------------------------------------------------------------------- 4. the levelled sections
learning.concept(NS, "what_is_this_demo")
learning.concept(NS, "how_we_built_it")
learning.diagram(NS, "build_story")
learning.table(NS, "layers")
learning.concept(NS, "where_ai_ontology_semantics_used")
learning.diagram(NS, "article_journey")

st.divider()

# ----------------------------------------------------------------------------- 5. step by step, with live excerpts
# One tuple per step: (key under academy_start.steps, folder, files involved, excerpt, has an "AI / semantics" note).
# `excerpt` = (file, start marker, end marker or None, max lines): read live from disk by academy.show_excerpt,
# so the page never shows code that no longer exists.
STEPS = [
    ("specs", "1-specs", ["1-specs/constitution.md", "1-specs/spec.md", "1-specs/plan.md", "1-specs/tasks.md"],
     ("1-specs/spec.md", "| **FR-01**", None, 3), True),
    ("contracts", "2-contracts", ["2-contracts/silver.events.yaml", "src/pulse/contracts/quality.py"],
     ("2-contracts/silver.events.yaml", "schema:", None, 16), False),
    ("semantics", "3-semantics", ["3-semantics/ontology.yaml", "3-semantics/domains.yaml", "3-semantics/regions.yaml",
                                  "src/pulse/semantics/ontology.py"],
     ("3-semantics/domains.yaml", "  Economy:", None, 6), True),
    ("bronze", "src/pulse", ["src/pulse/pipelines/ingest.py", "src/pulse/core/gdelt.py", "2-contracts/meta.ingest_log.yaml"],
     ("src/pulse/pipelines/ingest.py", "def ingest_file", "return status", 25), False),
    ("silver", "4-pipelines", ["4-pipelines/duckdb/20_silver.sql"],
     ("4-pipelines/duckdb/20_silver.sql", "ranked AS (", "WHERE rn = 1", 12), False),
    ("gold", "4-pipelines", ["4-pipelines/duckdb/30_gold.sql"],
     ("4-pipelines/duckdb/30_gold.sql", "CREATE OR REPLACE TABLE gold.bridge_article_domain", "GROUP BY", 12), True),
    ("quality", "src/pulse", ["src/pulse/contracts/quality.py", "src/pulse/pipelines/build.py"],
     ("src/pulse/contracts/quality.py", "if p.get(\"required\"):", "\"The de-duplication step", 10), False),
    ("agents", "5-agents", ["src/pulse/agents/harness.py", "src/pulse/agents/team.py", "5-agents/prompts/analyst.md",
                            "5-agents/evals/cases.yaml"],
     ("src/pulse/agents/team.py", "Tool(\"lookup_ontology\"", None, 3), True),
    ("app", "6-apps", ["6-apps/newsroom/app.py", "6-apps/newsroom/queries.py", "6-apps/newsroom/filters.py"],
     ("6-apps/newsroom/queries.py", "def metric(name: str)", None, 3), True),
    ("databricks", "7-platforms", ["databricks.yml", "7-platforms/databricks/README.md", "3-semantics/build.py"],
     ("7-platforms/databricks/pipeline/02_silver.sql", "CONSTRAINT event_id_present", None, 4), True),
    ("ops", "8-ops", ["8-ops/README.md", "8-ops/runbooks/corrupt_file.md", "src/pulse/ops/chaos.py"],
     ("8-ops/runbooks/corrupt_file.md", "**Confirm**", None, 7), True),
]
NUMBERS = list(range(1, len(STEPS) + 1))      # the selector's options are numbers, so they do not change with the language


def step_name(number: int) -> str:
    return f"{number}. {t(f'{NS}.steps.{STEPS[number - 1][0]}.name')}"


# Previous / Next change the selector through session_state, in a callback, before the widget is drawn again.
if st.session_state.get("academy_step") not in NUMBERS:    # first visit, or the selected step was clicked off
    st.session_state["academy_step"] = 1


def go(delta: int) -> None:
    current = st.session_state["academy_step"]
    st.session_state["academy_step"] = (current - 1 + delta) % len(STEPS) + 1   # wraps around: after the last comes 1


st.subheader(t(f"{NS}.steps_title"))
st.caption(t(f"{NS}.steps_caption"))
st.segmented_control(t(f"{NS}.step_label"), NUMBERS, format_func=step_name, key="academy_step",
                     label_visibility="collapsed")
number = st.session_state["academy_step"]
key, folder, files, excerpt, has_ai = STEPS[number - 1]
st.progress(number / len(STEPS), text=t(f"{NS}.progress", n=number, total=len(STEPS), folder=folder))

with st.container(border=True):
    st.markdown(f"### {step_name(number)}")
    st.markdown(f"**{t(f'{NS}.goal')}** {t(f'{NS}.steps.{key}.goal')}")
    st.markdown(f"**{t(f'{NS}.files')}**  \n" + "  \n".join(academy.file_link(f) for f in files))
    if has_ai:                                 # only steps where the ontology, the semantic model or AI play a part
        st.info(f"**{t(f'{NS}.ai_here')}** {t(f'{NS}.steps.{key}.ai')}", icon=":material/auto_awesome:")
    academy.why(t(f"{NS}.steps.{key}.why"))
    st.markdown(f"**{t(f'{NS}.excerpt')}**")
    academy.show_excerpt(*excerpt)

# In Arabic the page reads right to left, so "previous" points right and "next" points left.
back, forward = ":material/arrow_back:", ":material/arrow_forward:"
if is_rtl():
    back, forward = forward, back
prev_col, _, next_col = st.columns([1, 3, 1])
prev_col.button(t(f"{NS}.prev"), on_click=go, args=(-1,), width="stretch", icon=back)
next_col.button(t(f"{NS}.next"), on_click=go, args=(1,), width="stretch", icon=forward)

st.divider()

# ----------------------------------------------------------------------------- 6. check your understanding
st.subheader(t(f"{NS}.check_title"))
questions = tl(f"{NS}.quiz")
score = academy.quiz("start", questions)
st.caption(t(f"{NS}.score", score=score, total=len(questions)))

academy.note(t(f"{NS}.note"))
learning.page_link(PATH[0][0], t(f"{NS}.begin"), icon=":material/play_arrow:")
