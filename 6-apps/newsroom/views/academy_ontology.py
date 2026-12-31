"""Academy 3, ontologies and the semantic model: what the words mean, and how THIS demo uses them.

The page reads top to bottom like a lesson:
  overview diagram -> the ontology as an interactive graph ->
  seven concept sections (each at three levels: Beginner, Intermediate, Advanced) ->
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
import charts
import graph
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


# ----------------------------------------------------------------------------- live part 0: the ontology as a graph
# Three kinds of nodes, read from 3-semantics/ontology.yaml: classes (the things), metrics (the formulas) and the gold
# tables that implement both. Edges: the relationships between classes (named, with an arrow), "class -> its table"
# and "metric -> the table it is computed on". Hover = definition and formula; click = details and the columns behind it.
ONTO_KINDS = {"class": charts.PALETTE[1], "metric": charts.PALETTE[0], "table": charts.PALETTE[7]}


def onto_text(group: str, name: str, fallback: str) -> str:
    """A class or metric description in the reader's language; the YAML's English text when there is no translation."""
    text = t(f"graph.{group}.{name}")
    return fallback if text == f"{NS}.graph.{group}.{name}" else text


def onto_graph_option(onto: dict) -> dict:
    """ECharts option of the ontology: classes, metrics and tables as nodes; relationships as labelled arrows."""
    kinds = list(ONTO_KINDS)
    categories = [{"name": t(f"graph.kinds.{k}"), "itemStyle": {"color": c}} for k, c in ONTO_KINDS.items()]
    tables = sorted({c["table"] for c in onto["classes"].values()} | {m["table"] for m in onto["metrics"].values()})
    nodes = [{"id": f"class:{name}", "name": name, "category": kinds.index("class"), "symbolSize": 34,
              "tooltip": graph.tip(name, [t("graph.kinds.class"), onto_text("classes", name, c["description"]),
                                          t("graph.tip.table", table=c["table"], column=c["key"])])}
             for name, c in onto["classes"].items()]
    nodes += [{"id": f"metric:{name}", "name": name, "category": kinds.index("metric"), "symbolSize": 20,
               "symbol": "diamond",
               "tooltip": graph.tip(name, [t("graph.kinds.metric"), onto_text("metrics", name, m["description"]),
                                           t("graph.tip.formula", sql=m["sql"])])}
              for name, m in onto["metrics"].items()]
    nodes += [{"id": f"table:{tb}", "name": tb, "category": kinds.index("table"), "symbolSize": 16, "symbol": "rect",
               "tooltip": graph.tip(tb, [t("graph.kinds.table"), t("graph.tip.table_hint")])} for tb in tables]
    links = [{"source": f"class:{r['from']}", "target": f"class:{r['to']}", "name": r["name"],
              "label": {"show": True, "formatter": r["name"], "fontSize": 10},
              "lineStyle": {"width": 2, "opacity": 0.8},
              "tooltip": graph.tip(r["name"], [f"{r['from']} → {r['to']}", t("graph.tip.via", via=r["via"])])}
             for r in onto["relationships"]]
    links += [{"source": f"class:{name}", "target": f"table:{c['table']}", "lineStyle": {"type": "dashed", "opacity": 0.5},
               "tooltip": graph.tip(t("graph.edges.implemented_by"), [f"{name} → {c['table']}"])}
              for name, c in onto["classes"].items()]
    links += [{"source": f"metric:{name}", "target": f"table:{m['table']}", "lineStyle": {"type": "dotted", "opacity": 0.6},
               "tooltip": graph.tip(t("graph.edges.computed_on"), [f"{name} → {m['table']}"])}
              for name, m in onto["metrics"].items()]
    option = graph.option(nodes, links, categories, repulsion=380, edge_length=(70, 130), gravity=0.2)
    option["series"][0].update(edgeSymbol=["none", "arrow"], edgeSymbolSize=7, autoCurveness=True,
                               lineStyle={"color": "source", "opacity": 0.6})
    return option


def table_columns(table: str) -> pd.DataFrame:
    """The columns of a warehouse table (`gold.fct_articles`), from DuckDB's information_schema."""
    return queries.run("SELECT column_name, data_type FROM information_schema.columns "
                       "WHERE table_schema || '.' || table_name = ? ORDER BY ordinal_position", [table])


def show_table(table: str) -> None:
    """Rows and columns of one gold table: the physical side of a class or a metric."""
    cols = table_columns(table)
    if cols.empty:                                 # the name comes from the YAML: only query tables that exist
        st.caption(t("graph.details.no_table", table=table))
        return
    rows = int(queries.run(f"SELECT COUNT(*) AS n FROM {table}").n[0])
    st.markdown(t("graph.details.table_line", table=table, rows=f"{rows:,}", n=len(cols)))
    st.dataframe(cols.rename(columns={"column_name": t("graph.details.col_name"), "data_type": t("graph.details.col_type")}),
                 hide_index=True, width="stretch", height=min(36 * (len(cols) + 1), 260))


def onto_details(onto: dict, picked: dict) -> None:
    """Drill-through for a clicked node or relationship: definition, formula, live value, tables and columns."""
    data = picked.get("data") or {}
    if picked.get("dataType") == "edge":
        rel = next((r for r in onto["relationships"] if r["name"] == data.get("name")), None)
        if rel:
            st.markdown(f"**{rel['name']}** · {rel['from']} → {rel['to']}")
            st.markdown(t("graph.details.relation", a=rel["from"], rel=rel["name"], b=rel["to"], via=rel["via"]))
        return
    kind, _, name = str(data.get("id", "")).partition(":")
    st.markdown(f"#### {name}")
    st.markdown(f":gray-badge[{t(f'graph.kinds.{kind}')}]")
    if kind == "class":
        c = onto["classes"][name]
        st.markdown(onto_text("classes", name, c["description"]))
        rels = [r for r in onto["relationships"] if name in (r["from"], r["to"])]
        if rels:
            st.markdown(f"**{t('graph.details.relations')}**")
            st.markdown("\n".join(f"- {r['from']} —`{r['name']}`→ {r['to']} · `{r['via']}`" for r in rels))
        mets = [m for m, v in onto["metrics"].items() if v["table"] == c["table"]]
        if mets:
            st.markdown(t("graph.details.metrics_here", names=", ".join(f"`{m}`" for m in mets)))
        st.caption(t("graph.details.key", column=c["key"]))
        show_table(c["table"])
    elif kind == "metric":
        m = onto["metrics"][name]
        st.markdown(onto_text("metrics", name, m["description"]))
        st.code(f"SELECT {m['sql']}\nFROM {m['table']}", language="sql")
        if not table_columns(m["table"]).empty:
            value = queries.run(f"SELECT {m['sql']} AS v FROM {m['table']}").v[0]   # the formula, run on the warehouse now
            shown = "–" if pd.isna(value) else f"{value:,.3f}".rstrip("0").rstrip(".")
            st.metric(t("graph.details.value_now"), shown, help=t("graph.details.value_help"))
        st.caption(t("graph.details.synonyms", words=", ".join(m.get("synonyms", []))))
        show_table(m["table"])
    elif kind == "table":
        users = [f"`{c}`" for c, v in onto["classes"].items() if v["table"] == name]
        users += [f"`{m}`" for m, v in onto["metrics"].items() if v["table"] == name]
        st.markdown(t("graph.details.used_by", names=", ".join(users)))
        show_table(name)


def ontology_graph() -> None:
    """The ontology as an interactive node graph, with a details panel for the clicked node."""
    onto = semantics.load()
    st.markdown(f"**{t('graph.title')}**")
    st.caption(t("graph.intro"))
    epoch = st.session_state.get("_chart_epoch", 0)
    picked = charts.show(onto_graph_option(onto), key=f"onto_graph_{epoch}", height=560)
    picked = picked or {}
    if (picked.get("data") or {}).get("id") or picked.get("dataType") == "edge":
        with st.container(border=True):
            onto_details(onto, picked)
    else:
        st.caption(t("graph.hint"))
    if academy.read("3-semantics/generated/gdelt.ttl"):
        st.caption(t("graph.rdf", link=academy.file_link("3-semantics/generated/gdelt.ttl")))


# ============================================================================= the lesson, top to bottom
academy.header(t("title"), t("concept"), t("lesson"))
learning.level_picker()
academy.objectives(i18n.tl(f"{NS}.objectives"))
learning.diagram(NS, "overview")
ontology_graph()

learning.concept(NS, "what_is_ontology")
learning.concept(NS, "taxonomy_vs_ontology")
learning.table(NS, "four_words")

learning.diagram(NS, "semantic_stack")
learning.concept(NS, "semantic_stack")
learning.table(NS, "stack_compare")
learning.concept(NS, "same_data_four_ways")
learning.table(NS, "same_data_four_ways")
learning.concept(NS, "kg_vs_semantic_layer")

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

# ----------------------------------------------------------------------------- platforms: OntoBricks, Unity Ontology, NVIDIA
learning.concept(NS, "ontology_end_to_end")
learning.diagram(NS, "end_to_end")
learning.table(NS, "ontology_consumers")
learning.concept(NS, "ontology_databricks")
learning.diagram(NS, "databricks_map")
learning.table(NS, "ontology_platforms")
learning.concept(NS, "auto_ontology")
learning.diagram(NS, "auto_pipeline")
learning.table(NS, "hand_vs_auto")
learning.concept(NS, "ontology_agentic_de")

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
