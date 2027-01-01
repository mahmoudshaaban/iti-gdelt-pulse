"""Academy 2, data engineering foundations: what data engineering is, taught with the real tables of this demo.

How the page is built (read it top to bottom, like the page itself):
  header -> "My level" picker -> learning goals -> overview diagram
  -> ten concept sections, each drawn by learning.concept() as three tabs (Beginner, Intermediate, Advanced)
     and followed by an expander "In this demo" with live numbers, live code excerpts and exercises
  -> key takeaways -> quiz (5 questions) -> link to the next lesson

All words live in locales/<en|ar|de>/academy_foundations.yaml (sections, diagrams, tables, quiz), so this file
holds only the logic. Every number is computed from the DuckDB warehouse (read-only queries through
queries.run) and every code box is read live from the repository, so the lesson cannot drift from the code.
"""
from __future__ import annotations

import time
from collections.abc import Callable

import altair as alt
import duckdb
import pandas as pd
import streamlit as st

import academy
import i18n
import learning
import queries
import ui
from i18n import t

NS = "academy_foundations"           # this page's locale namespace, and its id for learning.concept()


def k(key: str, **values: object) -> str:
    """Short form of t() for this page: k("ingest.mistake") == t("academy_foundations.ingest.mistake")."""
    return t(f"{NS}.{key}", **values)


def try_it(group: str) -> None:
    """The 'Try it yourself' exercises of one section, as a numbered list."""
    st.markdown(f"**:material/science: {k('try_it')}**")
    st.markdown("\n".join(f"{i}. {step}" for i, step in enumerate(i18n.tl(f"{NS}.{group}.try"), 1)))


def section(section_id: str, live: Callable[[], None] | None = None) -> None:
    """One concept: the three level tabs from the locale file, then (optionally) its live part in an expander."""
    learning.concept(NS, section_id)
    if live is not None:
        with st.expander(k("live"), icon=":material/database:"):
            live()


# ============================================================================= live parts, one function per section
def live_what() -> None:
    """The two GDELT feeds, with the real number of files and raw rows in bronze."""
    st.markdown(f"**{k('what.feeds_heading')}**")
    sizes = queries.run("""SELECT (SELECT COUNT(*) FROM bronze.events) AS ev, (SELECT COUNT(*) FROM bronze.gkg) AS gk,
                                  (SELECT COUNT(*) FROM meta.ingest_log WHERE feed = 'events') AS ev_files,
                                  (SELECT COUNT(*) FROM meta.ingest_log WHERE feed = 'gkg') AS gk_files""")
    left, right = st.columns(2, border=True)
    with left:
        st.markdown(f"**{k('what.events_title')}**  \n{k('what.events_text')}")
        st.metric(k("what.rows_bronze"), f"{int(sizes.ev[0]):,}", k("what.files", n=int(sizes.ev_files[0])),
                  delta_color="off")       # the delta line is used as a plain sub-label, not as a change
    with right:
        st.markdown(f"**{k('what.gkg_title')}**  \n{k('what.gkg_text')}")
        st.metric(k("what.rows_bronze"), f"{int(sizes.gk[0]):,}", k("what.files", n=int(sizes.gk_files[0])),
                  delta_color="off")
    academy.why(k("what.why"))
    try_it("what")


def live_sources() -> None:
    """The domain sources (3-semantics/sources.yaml): rows per source in gold, files and failures in their ledger."""
    st.markdown(f"**{k('multi.heading')}**")
    st.caption(k("multi.text"))
    try:
        df = queries.run("""
            SELECT a.source, MIN(s.label) AS label, COUNT(*) AS n, SUM(CASE WHEN a.in_focus THEN 1 ELSE 0 END) AS focus,
                   (SELECT COUNT(*) FROM meta.source_log l WHERE l.source = a.source) AS files,
                   (SELECT COUNT(*) FROM meta.source_log l WHERE l.source = a.source AND l.status NOT IN ('loaded', 'empty'))
                       AS bad
            FROM gold.fct_articles a LEFT JOIN ref.sources s ON s.source = a.source
            GROUP BY a.source ORDER BY MIN(s.priority)""")
    except duckdb.Error:                                    # a warehouse built before the sources existed
        df = pd.DataFrame()
    if df.empty or set(df.source) == {"gdelt_gkg"}:
        st.info(k("multi.none"))
    else:
        st.dataframe(pd.DataFrame({k("multi.col_source"): df.source, k("multi.col_label"): df.label,
                                   k("multi.col_rows"): df.n, k("multi.col_focus"): df.focus,
                                   k("multi.col_files"): df.files, k("multi.col_bad"): df.bad}),
                     hide_index=True, width="stretch")
    academy.show_excerpt("src/pulse/pipelines/sources.py", "def make_item", None, 18, note=k("multi.excerpt_note"))
    academy.why(k("multi.why"))
    academy.mistake(k("multi.mistake"))
    try_it("multi")


def live_ingest() -> None:
    """The ledger meta.ingest_log: file counts, status per feed, the code that skips, and a lineage explorer."""
    ledger = queries.run("SELECT file, feed, status, rows_loaded, reason FROM meta.ingest_log ORDER BY file")
    c1, c2, c3 = st.columns(3, border=True)
    c1.metric(k("ingest.files_total"), len(ledger))
    c2.metric(k("ingest.files_loaded"), int((ledger.status == "loaded").sum()))
    c3.metric(k("ingest.files_bad"), int((ledger.status != "loaded").sum()))

    # Files per feed and status. Status values (loaded, corrupt ...) are data, so they stay as stored.
    per_feed = ledger.groupby(["feed", "status"]).size().reset_index(name="files")
    st.altair_chart(alt.Chart(per_feed).mark_bar(cornerRadiusEnd=4).encode(
        x=alt.X("files:Q", title=k("ingest.axis_files")), y=alt.Y("feed:N", title=None),
        color=alt.Color("status:N", title=k("ingest.legend_status"), legend=alt.Legend(orient="bottom"),
                        scale=alt.Scale(domain=["loaded", "corrupt", "empty", "schema_drift"],
                                        range=["#0aac23", "#dc3c3d", "#f2a600", "#6a4ce2"])),
        tooltip=["feed", "status", "files"]).properties(height=alt.Step(34)))

    academy.show_excerpt("src/pulse/pipelines/ingest.py", "already = con.execute", "DELETE FROM bronze", 10,
                         note=k("ingest.excerpt_note"))

    # Lineage explorer: every bronze and silver row remembers the file it came from (_source_file).
    st.markdown(f"**{k('ingest.lineage_heading')}**  \n{k('ingest.lineage_text')}")
    pick = st.selectbox(k("ingest.lineage_pick"), ledger.file.tolist(), key="acad_lineage_file")
    if pick:
        feed = ledger.loc[ledger.file == pick, "feed"].iloc[0]
        silver = "silver.events" if feed == "events" else "silver.articles"
        # The table names come from our own two-value mapping, never from the reader; the file name is a parameter.
        lineage = queries.run(f"SELECT (SELECT COUNT(*) FROM bronze.{feed} WHERE _source_file = ?) AS bronze_rows, "
                              f"(SELECT COUNT(*) FROM {silver} WHERE _source_file = ?) AS silver_rows", [pick, pick])
        m1, m2, m3 = st.columns(3)
        m1.metric(k("ingest.lineage_status"), ledger.loc[ledger.file == pick, "status"].iloc[0])
        m2.metric(k("ingest.lineage_rows", table=f"bronze.{feed}"), f"{int(lineage.bronze_rows[0]):,}")
        m3.metric(k("ingest.lineage_rows", table=silver), f"{int(lineage.silver_rows[0]):,}",
                  help=k("ingest.lineage_help"))
    academy.mistake(k("ingest.mistake"))
    try_it("ingest")


def live_medallion() -> None:
    """Rows per layer and feed, and the column types that prove 'schema on read' in bronze."""
    # Rows per layer, per feed. The SQL counts real rows; nothing on this chart is typed by hand.
    counts = queries.run("""
        SELECT 'events' AS feed, 1 AS step, 'bronze.events' AS tbl, COUNT(*) AS rows FROM bronze.events
        UNION ALL SELECT 'events', 2, 'silver.events', COUNT(*) FROM silver.events
        UNION ALL SELECT 'events', 3, 'gold.fct_event_sources', COUNT(*) FROM gold.fct_event_sources
        UNION ALL SELECT 'gkg', 1, 'bronze.gkg', COUNT(*) FROM bronze.gkg
        UNION ALL SELECT 'gkg', 2, 'silver.articles', COUNT(*) FROM silver.articles
        UNION ALL SELECT 'gkg', 3, 'gold.fct_articles', COUNT(*) FROM gold.fct_articles""")
    counts["feed"] = counts.feed.map({"events": k("medallion.feed_events"), "gkg": k("medallion.feed_gkg")})
    chart = (alt.Chart(counts).mark_bar(cornerRadiusEnd=4)
             .encode(y=alt.Y("tbl:N", title=None, sort=list(counts.tbl), axis=alt.Axis(labelLimit=320)),
                     x=alt.X("rows:Q", title=k("medallion.axis_rows")),
                     color=alt.Color("feed:N", title=k("medallion.legend_feed"),
                                     scale=alt.Scale(range=["#C3272E", "#257de0"]), legend=alt.Legend(orient="bottom")),
                     tooltip=["tbl", alt.Tooltip("rows:Q", format=",")])
             .properties(height=alt.Step(30)))                      # 30 px per bar, so every label fits
    left, right = st.columns([3, 2])
    left.altair_chart(chart)
    with right:
        st.dataframe(counts[["tbl", "rows"]], hide_index=True, width="stretch",
                     column_config={"tbl": k("medallion.col_table"),
                                    "rows": st.column_config.NumberColumn(k("medallion.col_rows"), format="%d")})
        st.caption(k("medallion.shrink"))

    # Schema on read vs schema on write, measured: column types per table, from information_schema.
    st.markdown(f"**{k('medallion.types_heading')}**")
    types = queries.run("""SELECT table_schema || '.' || table_name AS tbl, data_type, COUNT(*) AS columns
                           FROM information_schema.columns
                           WHERE table_schema IN ('bronze', 'silver') AND table_name IN ('events', 'gkg', 'articles')
                           GROUP BY ALL ORDER BY 1, 3 DESC""")
    st.altair_chart(alt.Chart(types).mark_bar().encode(
        x=alt.X("columns:Q", title=k("medallion.axis_columns"), stack=True), y=alt.Y("tbl:N", title=None),
        color=alt.Color("data_type:N", title=k("medallion.legend_type"), legend=alt.Legend(orient="bottom", columns=4)),
        tooltip=["tbl", "data_type", "columns"]).properties(height=alt.Step(34)))
    st.caption(k("medallion.types_caption"))
    academy.show_excerpt("4-pipelines/duckdb/20_silver.sql", "TRY_CAST(GlobalEventID", None, 6,
                         note=k("medallion.excerpt_note"))
    academy.why(k("medallion.why"))
    academy.mistake(k("medallion.mistake"))
    try_it("medallion")


def er_diagram(gold: pd.DataFrame) -> str:
    """Mermaid erDiagram of every gold table, drawn from information_schema (so it follows the SQL, never a drawing)."""
    # A table that has a column with the same name as a dimension's key joins to that dimension.
    keys = {"dim_country": "country_fips", "dim_domain": "domain", "dim_cameo_root": "event_root_code",
            "fct_articles": "article_id"}
    lines = ["erDiagram"]
    for table, cols in gold.groupby("table_name", sort=True):
        # One line per column: "TYPE name", plus PK on the key. DECIMAL(18,3) -> DECIMAL (Mermaid wants one word).
        body = [f"    {typ.split('(')[0]} {col}{' PK' if keys.get(str(table)) == col else ''}"
                for col, typ in zip(cols.column_name, cols.data_type, strict=True)]
        lines += [f"  {table} {{", *body, "  }"]
    for parent, key in keys.items():
        for child in sorted(set(gold.table_name[(gold.column_name == key) & (gold.table_name != parent)])):
            lines.append(f'  {parent} ||--o{{ {child} : "{key}"')
    return "\n".join(lines)


def live_modelling() -> None:
    """Bridge sizes (how many domains and countries per article), the live ER diagram and an additive fact."""
    sizes = queries.run("SELECT (SELECT COUNT(*) FROM gold.bridge_article_domain) AS bd, "
                        "(SELECT COUNT(*) FROM gold.bridge_article_country) AS bc, "
                        "(SELECT COUNT(*) FROM gold.fct_articles) AS fa")
    articles = max(int(sizes.fa[0]), 1)                             # never divide by zero on an empty warehouse
    c1, c2, c3 = st.columns(3, border=True)
    c1.metric(k("model.m_articles"), f"{int(sizes.fa[0]):,}")
    c2.metric(k("model.m_domains"), f"{sizes.bd[0] / articles:.2f}", help=k("model.m_domains_help"))
    c3.metric(k("model.m_countries"), f"{sizes.bc[0] / articles:.2f}")
    st.markdown(f"**{k('model.er_heading')}**")
    gold = queries.run("""SELECT table_name, column_name, data_type FROM information_schema.columns
                          WHERE table_schema = 'gold' ORDER BY table_name, ordinal_position""")
    ui.mermaid(er_diagram(gold), height=640, source=False)   # no nested expander inside "In this demo"
    academy.show_excerpt("4-pipelines/duckdb/30_gold.sql", "CREATE OR REPLACE TABLE gold.fct_events_daily", "GROUP BY ALL",
                         16, note=k("model.excerpt_note"))
    academy.mistake(k("model.mistake"))
    try_it("model")


def live_batch() -> None:
    """The one line of Databricks SQL that makes bronze a streaming (incremental) load."""
    academy.show_excerpt("7-platforms/databricks/pipeline/01_bronze.sql", "STREAMING TABLE + STREAM read_files", None, 1)
    academy.show_excerpt("7-platforms/databricks/pipeline/01_bronze.sql", "FROM STREAM read_files(:events_landing_path",
                         None, 1, note=k("batch.excerpt_note"))
    academy.why(k("batch.why"))
    academy.mistake(k("batch.mistake"))
    try_it("batch")


def live_quality() -> None:
    """The latest check results (meta.dq_results) per layer, and Databricks expectations next to them."""
    dq = queries.run("SELECT layer, severity, passed FROM meta.dq_results")
    by = dq.groupby(["layer", "severity"]).size().reset_index(name="checks")
    st.altair_chart(alt.Chart(by).mark_bar(cornerRadiusEnd=4).encode(
        x=alt.X("checks:Q", title=k("quality.axis_checks")),
        y=alt.Y("layer:N", sort=["ingest", "bronze", "silver", "gold"], title=None),
        color=alt.Color("severity:N", title=k("quality.legend_severity"),
                        scale=alt.Scale(domain=["error", "warn"], range=["#C3272E", "#f2a600"]),
                        legend=alt.Legend(orient="bottom")),
        tooltip=["layer", "severity", "checks"]).properties(height=alt.Step(34)))
    st.caption(k("quality.passing", ok=int(dq.passed.sum()), total=len(dq)))
    academy.show_excerpt("7-platforms/databricks/pipeline/02_silver.sql", "CREATE OR REFRESH MATERIALIZED VIEW silver.events",
                         "source_url_present", 9, note=k("quality.excerpt_note"))
    left, right = st.columns(2)
    with left:
        learning.page_link("academy_contracts", t("common.nav.academy_contracts"), section="checks",
                           icon=":material/arrow_forward:")
    with right:
        learning.page_link("data_trust", t("common.nav.data_trust"), icon=":material/verified:")
    try_it("quality")


def live_orchestration() -> None:
    """The run order, read live from build.py (laptop) and job.yml (Databricks)."""
    left, right = st.columns(2)
    with left:
        academy.show_excerpt("src/pulse/pipelines/build.py", "reset_if_inputs_changed(con, inputs)", "counts = row_counts",
                             10, note=k("orchestration.laptop_note"))
    with right:
        academy.show_excerpt("7-platforms/databricks/resources/job.yml", "      tasks:", "task_key: agents", 26,
                             note=k("orchestration.cloud_note"))
    academy.why(k("orchestration.why"))
    academy.mistake(k("orchestration.mistake"))
    try_it("orchestration")


def live_platforms() -> None:
    """The same silver step in the two SQL dialects, side by side."""
    left, right = st.columns(2)
    with left:
        st.markdown(f"**{k('platforms.duckdb_label')}**")
        academy.show_excerpt("4-pipelines/duckdb/20_silver.sql", "CREATE OR REPLACE TABLE silver.events", None, 6)
    with right:
        st.markdown(f"**{k('platforms.databricks_label')}**")
        academy.show_excerpt("7-platforms/databricks/pipeline/02_silver.sql",
                             "CREATE OR REFRESH MATERIALIZED VIEW silver.events", None, 6)
    st.info(k("platforms.tested"), icon=":material/cloud_done:")
    try_it("platforms")


def live_trends() -> None:
    """Count vs share per category per day (why trends use shares), the trend SQL, Holt's code and today's outlook."""
    daily = queries.run("""SELECT day, domain, articles, share, source FROM gold.fct_topic_daily
                           WHERE subtopic = 'All' AND domain <> 'All' ORDER BY day""")
    if not daily.empty:
        days = daily.drop_duplicates("day")
        st.caption(k("trends.source_days", live=int((days.source == "live").sum()),
                     history=int((days.source == "history").sum()),
                     first=i18n.date(days.day.min(), "full"), last=i18n.date(days.day.max(), "full")))
        st.markdown(f"**{k('trends.chart_heading')}**")
        labels = {"share": k("trends.measure_share"), "articles": k("trends.measure_count")}   # value -> shown text
        measure = st.segmented_control(k("trends.measure"), list(labels), default="share", key="acad_trend_measure",
                                       format_func=labels.get)
        measure = measure or "share"                                # clicking the active option again clears it
        daily["category"] = [i18n.name("domain", d) for d in daily.domain]   # translated category names
        axis_format = ".0%" if measure == "share" else ","
        st.altair_chart(alt.Chart(daily).mark_line(point=True).encode(
            x=alt.X("day:T", title=k("trends.axis_day")),
            y=alt.Y(f"{measure}:Q", title=labels[measure],
                    axis=alt.Axis(format=axis_format)),
            color=alt.Color("category:N", title=k("trends.legend_domain"), legend=alt.Legend(orient="bottom", columns=4)),
            tooltip=["day:T", "category", alt.Tooltip("share:Q", format=".1%"), alt.Tooltip("articles:Q", format=",")],
        ).properties(height=320))
    academy.show_excerpt("4-pipelines/duckdb/40_trends.sql", "CREATE OR REPLACE TABLE gold.fct_topic_daily", "JOIN unioned t",
                         14, note=k("trends.excerpt_trends"))
    academy.show_excerpt("src/pulse/pipelines/forecast.py", "def holt(", "return out, sigma", 20, note=k("trends.excerpt_holt"))

    # The forecast as the build wrote it: how many topics are rising, steady or cooling.
    st.markdown(f"**{k('trends.outlook_heading')}**")
    outlook = queries.run("SELECT trend, COUNT(*) AS topics FROM gold.topic_outlook GROUP BY trend")
    if outlook.empty:
        st.info(k("trends.no_outlook"), icon=":material/hourglass_empty:")
    else:
        found = dict(zip(outlook.trend, outlook.topics, strict=True))
        cols = st.columns(3, border=True)
        for col, trend in zip(cols, ("rising", "steady", "cooling"), strict=True):
            col.metric(k(f"trends.{trend}"), int(found.get(trend, 0)))
    left, right = st.columns(2)
    with left:
        learning.page_link("trends", k("trends.open_trends"), icon=":material/trending_up:")
    with right:
        learning.page_link("outlook", k("trends.open_outlook"), icon=":material/insights:")
    academy.mistake(k("trends.mistake"))
    try_it("trends")


# ----------------------------------------------------------------------------- full vs incremental race
USD_PER_TB = 5.0                     # notional on-demand price per TB scanned (the order of magnitude of cloud SQL engines)
RUNS_PER_YEAR = 96 * 365             # one run per GDELT slot: every 15 minutes, all year


@st.cache_data(show_spinner=False)
def race_sample(stamp: tuple[int, int]) -> pd.DataFrame:
    """The columns the race needs from silver.articles (read once, then copied into a private in-memory DuckDB)."""
    return queries.run("SELECT article_id, published_date, source_name, tone, themes FROM silver.articles "
                       "WHERE published_date IS NOT NULL ORDER BY article_id")


def race(sample: pd.DataFrame, n: int) -> tuple[pd.DataFrame, dict[str, int]]:
    """Load one new slot two ways in a throw-away in-memory DuckDB, and measure both.

    The warehouse already holds n articles; a new 15-minute slot brings 10% more, and the landing folder also
    re-delivers a file we loaded before (5% old rows), as real feeds do.
      (a) full rebuild:  CREATE OR REPLACE the aggregate from ALL rows (old + new);
      (b) incremental:   INSERT only staging rows whose article_id is NOT IN the ledger, then add them to the ledger.
    Both must give the same totals; (b) is run twice to show that a re-run adds nothing (idempotent).
    """
    new = max(n // 10, 1)
    df = sample.head(n + new)
    con = duckdb.connect(":memory:")                         # private: never touches the real warehouse
    try:
        con.register("src", df)
        con.execute("CREATE TABLE articles AS SELECT * FROM src")                     # everything that exists now
        con.execute(f"CREATE TABLE staging AS (SELECT * FROM src LIMIT {new} OFFSET {n}) "  # the new slot ...
                    f"UNION ALL (SELECT * FROM src LIMIT {max(n // 20, 1)})")           # ... plus a re-delivered file
        # Yesterday's state: the aggregate and the ledger already cover the first n articles.
        con.execute(f"CREATE TABLE agg AS SELECT published_date, source_name, COUNT(*) AS articles, SUM(tone) AS tone_sum "
                    f"FROM (SELECT * FROM src LIMIT {n}) GROUP BY ALL")
        con.execute(f"CREATE TABLE ledger AS SELECT article_id FROM src LIMIT {n}")

        start = time.perf_counter()                          # (a) full rebuild: read every article again
        con.execute("CREATE OR REPLACE TABLE agg_full AS SELECT published_date, source_name, COUNT(*) AS articles, "
                    "SUM(tone) AS tone_sum FROM articles GROUP BY ALL")
        full_ms = (time.perf_counter() - start) * 1000

        incremental = """
            INSERT INTO agg SELECT published_date, source_name, COUNT(*), SUM(tone)
                FROM staging WHERE article_id NOT IN (SELECT article_id FROM ledger) GROUP BY ALL;
            INSERT INTO ledger SELECT DISTINCT article_id FROM staging
                WHERE article_id NOT IN (SELECT article_id FROM ledger);"""
        start = time.perf_counter()                          # (b) incremental: read only the staging rows
        con.execute(incremental)
        inc_ms = (time.perf_counter() - start) * 1000
        before = con.execute("SELECT SUM(articles) FROM agg").fetchone()[0]
        con.execute(incremental)                             # run it again: the ledger makes it a no-op
        after, full_total = con.execute("SELECT (SELECT SUM(articles) FROM agg), "
                                        "(SELECT SUM(articles) FROM agg_full)").fetchone()
        row_bytes = float(df.memory_usage(deep=True).sum()) / max(len(df), 1)
        staged = con.execute("SELECT COUNT(*) FROM staging").fetchone()[0]
    finally:
        con.close()
    scanned = {"full": n + new, "incremental": int(staged)}
    result = pd.DataFrame({"way": ["full", "incremental"], "ms": [full_ms, inc_ms],
                           "rows": [scanned["full"], scanned["incremental"]]})
    result["usd_year"] = result.rows * row_bytes / 1e12 * USD_PER_TB * RUNS_PER_YEAR
    return result, {"new": new, "same": int(before == full_total), "rerun_added": int(after - before)}


def live_incremental() -> None:
    """The race: a slider for the warehouse size, three bars (time, rows scanned, notional cost) per way of loading."""
    sample = race_sample(queries.warehouse_stamp())
    if len(sample) < 100:
        st.info(k("incremental.race_empty"), icon=":material/hourglass_empty:")
        return
    st.markdown(f"**{k('incremental.race_heading')}**  \n{k('incremental.race_text')}")
    top = len(sample) * 10 // 11                                 # leave room for the 10% new slot
    n = st.slider(k("incremental.race_n"), min_value=100, max_value=top, value=min(5000, top), step=100,
                  key="acad_race_n", help=k("incremental.race_n_help"))
    result, facts = race(sample, n)
    labels = {"full": k("incremental.way_full"), "incremental": k("incremental.way_incremental")}
    result["way_label"] = result.way.map(labels)
    measures = [("ms", k("incremental.m_time"), ",.1f"), ("rows", k("incremental.m_rows"), ","),
                ("usd_year", k("incremental.m_cost", price=f"{USD_PER_TB:g}"), ",.4f")]
    for col, (field, title, fmt) in zip(st.columns(3), measures, strict=True):
        with col:
            st.altair_chart(alt.Chart(result).mark_bar(cornerRadiusEnd=4).encode(
                x=alt.X("way_label:N", title=None, sort=list(labels.values()), axis=alt.Axis(labelAngle=0)),
                y=alt.Y(f"{field}:Q", title=title, axis=alt.Axis(format=fmt.replace(".4f", ".2f"))),
                color=alt.Color("way_label:N", legend=None, scale=alt.Scale(range=["#C3272E", "#1E9E6A"])),
                tooltip=[alt.Tooltip("way_label:N", title=k("incremental.m_way")),
                         alt.Tooltip(f"{field}:Q", title=title, format=fmt)]).properties(height=220))
    ratio = result.rows[0] / max(result.rows[1], 1)
    st.caption(k("incremental.race_result", new=f"{facts['new']:,}", ratio=f"{ratio:.0f}",
                 same=k("incremental.same_yes") if facts["same"] else k("incremental.same_no"),
                 rerun=facts["rerun_added"]))
    academy.show_excerpt("src/pulse/pipelines/ingest.py", "already = con.execute", None, 4,
                         note=k("incremental.excerpt_note"))
    academy.why(k("incremental.why"))
    academy.mistake(k("incremental.mistake"))
    try_it("incremental")


# ============================================================================= the page
academy.header(k("title"), k("concept"), k("lead"))
learning.level_picker()
academy.objectives(i18n.tl(f"{NS}.objectives"))
learning.diagram(NS, "pipeline")                    # the overview: each block links to its section below

section("what_is_de", live_what)
section("sources_ingestion", live_ingest)
learning.diagram(NS, "ingest_states")
section("multi_source", live_sources)               # blogs, Hacker News, arXiv, HF papers, GDELT DOC next to GDELT
section("medallion", live_medallion)
learning.diagram(NS, "layers")
learning.table(NS, "layers")
section("modelling", live_modelling)
learning.table(NS, "grain")
section("batch_streaming", live_batch)
learning.table(NS, "batch_stream")
section("incremental", live_incremental)          # full vs incremental race: idempotency, ledgers, cost
section("quality", live_quality)
learning.table(NS, "quality_dims")
section("orchestration", live_orchestration)
learning.diagram(NS, "orchestration")
section("platforms", live_platforms)
learning.table(NS, "platforms")
section("history_forecast", live_trends)
learning.diagram(NS, "forecast")

st.divider()
academy.takeaways(i18n.tl(f"{NS}.takeaways"))
st.caption(k("exercises_note"))

st.header(k("quiz_heading"), anchor="quiz", divider="red")
questions = i18n.tl(f"{NS}.quiz")
score = academy.quiz("foundations", questions)
st.progress(score / max(len(questions), 1), text=k("quiz_score", score=score, total=len(questions)))
learning.page_link("academy_ontology", k("next"), section="what_is_ontology", icon=":material/arrow_forward:")
