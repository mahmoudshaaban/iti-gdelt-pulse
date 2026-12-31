"""Academy 3, ontologies and the semantic model: what the words mean, and how THIS demo uses them.

The page reads top to bottom like a lesson:
  overview diagram -> seven concept sections (each at three levels: Beginner, Intermediate, Advanced) ->
  comparison tables -> exercises -> common mistakes -> quiz.
All the teaching text lives in locales/<lang>/academy_ontology.yaml (sections, diagrams, tables), drawn by the shared
helpers in learning.py. This file adds the LIVE parts that make the ideas concrete:
  - explore a domain: its subtopics and theme patterns, read from pulse.semantics.ontology, with article counts
  - classify themes yourself, with the same rule the SQL uses to fill gold.bridge_article_domain / _subtopic
  - the metric table (one formula per metric) and the agent's `lookup_ontology` tool
Numbers, patterns and formulas are read from the YAML files and the warehouse, so the page cannot drift from the code.
"""
from __future__ import annotations

import html
import re

import pandas as pd
import streamlit as st

import academy
import i18n
import learning
import queries
import ui
from pulse.semantics import ontology as semantics

NS = "academy_ontology"                       # the locale namespace of this page: locales/<lang>/academy_ontology.yaml


def t(key: str, **values: object) -> str:
    """Shortcut: t("live.explore.pick") reads academy_ontology.live.explore.pick in the chosen language."""
    return i18n.t(f"{NS}.{key}", **values)


# ----------------------------------------------------------------------------- the rule of the pipeline, in Python
def like(pattern: str, theme: str) -> bool:
    """SQL LIKE in Python, exactly as DuckDB applies it in 30_gold.sql: % = any text, _ = any ONE character."""
    regex = "".join(".*" if ch == "%" else "." if ch == "_" else re.escape(ch) for ch in pattern)
    return re.fullmatch(regex, theme) is not None


def classify(themes: list[str]) -> pd.DataFrame:
    """Which domains and subtopics a list of GKG themes gets, with the same rule as gold.bridge_article_domain.

    A domain needs at least `min_hits` matching themes; a subtopic of that domain needs ONE matching theme.
    Only domains with at least one matching theme are returned (the others are not worth a row).
    """
    spec = semantics.domains()
    rows = []
    for domain, info in spec["domains"].items():
        hits = sorted({th for th in themes for p in info["themes"] if like(p, th)})
        if not hits:
            continue
        need = int(info.get("min_hits", spec["min_hits"]))           # a domain may override the global min_hits
        member = len(hits) >= need
        subs = [sub for sub, patterns in info.get("subtopics", {}).items()
                if member and any(like(p, th) for th in themes for p in patterns)]
        rows.append({"domain": domain, "hits": len(hits), "need": need, "member": member,
                     "matched": ", ".join(hits), "subtopics": subs})
    return pd.DataFrame(rows)


# ----------------------------------------------------------------------------- live part 1: explore a domain
def explore_domain() -> None:
    """Pick a domain -> see its subtopics, their theme patterns and how many articles each holds right now."""
    spec = semantics.domains()
    st.markdown(f"#### {t('live.explore.title')}")
    st.caption(t("live.explore.intro"))
    pick = st.selectbox(t("live.explore.pick"), semantics.domain_names(), format_func=lambda v: i18n.name("domain", v),
                        key="acad_onto_domain")
    info = spec["domains"][pick]
    color = ui.DOMAIN_COLORS.get(pick, ui.NEUTRAL)
    # A coloured bar on the inline-start side (the right in Arabic); text colour is inherited, so light and dark both work.
    st.markdown(f"<div style='border-inline-start:6px solid {color};padding-inline-start:12px;margin-bottom:8px'>"
                f"<b>{html.escape(i18n.name('domain', pick))}</b> · <code>{html.escape(pick)}</code><br>"
                f"<span style='opacity:.75'>{html.escape(t('live.explore.min_hits', n=info.get('min_hits', spec['min_hits'])))}"
                "</span></div>", unsafe_allow_html=True)
    # Articles per subtopic in the gold bridge that these very patterns produced at the last build.
    counts = queries.run("SELECT subtopic, COUNT(DISTINCT article_id) AS n FROM gold.bridge_article_subtopic "
                         "WHERE domain = ? GROUP BY subtopic", [pick])
    per_sub = dict(zip(counts.subtopic, counts.n, strict=True))
    rows = [{t("live.explore.col_subtopic"): i18n.name("subtopic", sub),
             t("live.explore.col_patterns"): ", ".join(patterns),          # data: GKG theme patterns stay as written
             t("live.explore.col_articles"): int(per_sub.get(sub, 0))}
            for sub, patterns in info.get("subtopics", {}).items()]
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    with st.expander(t("live.explore.domain_patterns", n=len(info["themes"]))):
        st.code(", ".join(info["themes"]), language="text", wrap_lines=True)
        st.caption(t("live.explore.synonyms", words=", ".join(info.get("synonyms", []))))
    st.caption(t("live.explore.like_hint"))


# ----------------------------------------------------------------------------- live part 2: classify it yourself
def classify_playground() -> None:
    """Type GKG themes and see the domains and subtopics an article with these themes would get."""
    st.markdown(f"#### {t('live.try.title')}")
    st.caption(t("live.try.intro"))
    # Start from the themes of a real article, so the first result is never empty.
    sample = queries.run("""SELECT theme FROM silver.article_themes
                            WHERE article_id = (SELECT MAX(article_id) FROM gold.bridge_article_subtopic)
                            ORDER BY theme LIMIT 12""")
    default = "\n".join(sample.theme) if not sample.empty else "ECON_INFLATION\nTAX_ECON_PRICE\nPROTEST"
    typed = st.text_area(t("live.try.input"), default, height=150, key="acad_onto_themes", help=t("live.try.input_help"))
    themes = sorted({part.strip().upper() for part in re.split(r"[\n,]", typed) if part.strip()})
    result = classify(themes)
    if result.empty:
        st.info(t("live.try.none"), icon=":material/help:")
        return
    for row in result.itertuples():
        verdict, badge = (t("live.try.member"), "green") if row.member else (t("live.try.not_member"), "gray")
        subs = ", ".join(i18n.name("subtopic", s) for s in row.subtopics) or t("live.try.no_subtopic")
        st.markdown(f":{badge}-badge[{verdict}] **{i18n.name('domain', row.domain)}** · "
                    f"{t('live.try.hits', hits=row.hits, need=row.need)} · {t('live.try.subtopics', names=subs)}")
        st.caption(f"`{row.matched}`")


# ----------------------------------------------------------------------------- live part 3: metrics and lookup
def metric_table() -> None:
    """Every metric of the semantic layer with its one formula (3-semantics/ontology.yaml, `metrics:`)."""
    metrics = semantics.load()["metrics"]
    st.markdown(f"#### {t('live.metrics.title', n=len(metrics))}")
    st.dataframe(pd.DataFrame([{t("live.metrics.col_metric"): k, t("live.metrics.col_formula"): v["sql"],
                                t("live.metrics.col_table"): v["table"]} for k, v in metrics.items()]),
                 hide_index=True, width="stretch")
    academy.show_excerpt("6-apps/newsroom/queries.py", "def metric(name: str)", "return str(", 3,
                         note=t("live.metrics.note_app"))
    academy.show_excerpt("3-semantics/generated/metric_view.sql", "CREATE OR REPLACE VIEW", None, 10,
                         note=t("live.metrics.note_dbx"))


def lookup_playground() -> None:
    """The exact function behind the analyst agent's `lookup_ontology` tool (src/pulse/agents/team.py)."""
    st.markdown(f"#### {t('live.lookup.title')}")
    term = st.text_input(t("live.lookup.input"), "protest", key="acad_onto_lookup")
    if not term.strip():
        return
    hits = {k: v for k, v in semantics.lookup(term).items() if isinstance(v, dict) and v}
    if hits:
        st.json(hits, expanded=1)
    else:
        st.caption(t("live.lookup.not_found"))


# ============================================================================= the lesson, top to bottom
academy.header(t("title"), t("concept"), t("lesson"))
learning.level_picker()
academy.objectives(i18n.tl(f"{NS}.objectives"))
learning.diagram(NS, "overview")

learning.concept(NS, "what_is_ontology")
learning.concept(NS, "taxonomy_vs_ontology")
learning.table(NS, "four_words")

learning.concept(NS, "semantic_layer")

learning.concept(NS, "ontology_in_demo")
learning.diagram(NS, "flow")
academy.show_excerpt("3-semantics/domains.yaml", "  Economy:", "    subtopics:", 12, note=t("live.excerpt_note"))
explore_domain()
classify_playground()
academy.note(t("live.try.note"))

learning.concept(NS, "metrics")
metric_table()

learning.concept(NS, "knowledge_graph")

learning.concept(NS, "grounding_agents")
learning.diagram(NS, "grounding")
lookup_playground()
learning.table(NS, "industry")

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
academy.quiz("ontology", i18n.tl(f"{NS}.quiz"))
st.caption(" · ".join(academy.file_link(p) for p in ("3-semantics/domains.yaml", "3-semantics/ontology.yaml",
                                                     "src/pulse/semantics/ontology.py", "4-pipelines/duckdb/30_gold.sql")))
