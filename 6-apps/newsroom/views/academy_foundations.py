"""Academy 2, data engineering foundations: medallion layers, idempotency, schemas, batch vs streaming, modelling, quality.

Every number on this page is computed from the DuckDB warehouse (read-only queries through queries.run),
so what students see is what the pipeline really produced from the committed sample.
"""
from __future__ import annotations

import altair as alt
import pandas as pd
import streamlit as st

import academy
import queries
import ui

academy.header("Data engineering foundations", "Data engineering",
               "The classic ideas every data product stands on, shown with the real tables of this demo.")

tabs = st.tabs(["Medallion layers", "Idempotency + ledger", "Schema on read / write", "Batch vs streaming",
                "Dimensional model", "Data quality"])

# ----------------------------------------------------------------------------- 1. medallion
with tabs[0]:
    st.markdown("Data moves through three layers. Each layer does **one** job you can test: **bronze** keeps the raw "
                "copy, **silver** cleans it, **gold** shapes it for questions.")
    # Rows per layer, per feed. The SQL counts real rows; nothing on this chart is typed by hand.
    counts = queries.run("""
        SELECT 'Events' AS feed, '1 bronze' AS layer, 'bronze.events' AS tbl, COUNT(*) AS rows FROM bronze.events
        UNION ALL SELECT 'Events', '2 silver', 'silver.events', COUNT(*) FROM silver.events
        UNION ALL SELECT 'Events', '3 gold', 'gold.fct_event_sources', COUNT(*) FROM gold.fct_event_sources
        UNION ALL SELECT 'Articles (GKG)', '1 bronze', 'bronze.gkg', COUNT(*) FROM bronze.gkg
        UNION ALL SELECT 'Articles (GKG)', '2 silver', 'silver.articles', COUNT(*) FROM silver.articles
        UNION ALL SELECT 'Articles (GKG)', '3 gold', 'gold.fct_articles', COUNT(*) FROM gold.fct_articles""")
    counts["label"] = counts.layer.str[2:] + " · " + counts.tbl          # e.g. "silver · silver.events"
    chart = (alt.Chart(counts).mark_bar(cornerRadiusEnd=4)
             .encode(y=alt.Y("label:N", title=None, sort=list(counts.label), axis=alt.Axis(labelLimit=320)),
                     x=alt.X("rows:Q", title="Rows"),
                     color=alt.Color("feed:N", title="Feed", scale=alt.Scale(range=["#C3272E", "#257de0"]),
                                     legend=alt.Legend(orient="bottom")),
                     tooltip=["tbl", alt.Tooltip("rows:Q", format=",")])
             .properties(height=alt.Step(30)))                      # 30 px per bar, so every label fits
    left, right = st.columns([3, 2])
    left.altair_chart(chart)
    with right:
        st.dataframe(counts[["tbl", "rows"]], hide_index=True, width="stretch",
                     column_config={"tbl": "table", "rows": st.column_config.NumberColumn(format="%d")})
        st.caption("Why do events shrink between silver and gold? `gold.fct_event_sources` keeps only events GDELT could "
                   "place in a country (`WHERE country_fips IS NOT NULL`).")
    academy.why("When a number looks wrong you can walk back one layer at a time, and bronze lets you rebuild without "
                "downloading again.")
    academy.mistake("Building the dashboard straight from raw files. Every chart then repeats its own cleaning, slightly "
                    "differently.")

# ----------------------------------------------------------------------------- 2. idempotency
with tabs[1]:
    st.markdown("**Idempotent** = running it twice gives the same result as running it once. The ingest step keeps a "
                "**ledger** (`meta.ingest_log`): one row per file with a status. A file already `loaded` is skipped.")
    ledger = queries.run("SELECT file, feed, status, rows_loaded, reason FROM meta.ingest_log ORDER BY file")
    k1, k2, k3 = st.columns(3, border=True)
    k1.metric("Files in the ledger", len(ledger))
    k2.metric("Loaded", int((ledger.status == "loaded").sum()))
    k3.metric("Bad files (corrupt, empty, drift)", int((ledger.status != "loaded").sum()))
    left, right = st.columns([3, 2])
    with left:
        ui.mermaid("""stateDiagram-v2
  direction LR
  [*] --> read_rows: new zip file
  read_rows --> loaded: rows OK
  read_rows --> corrupt: cannot open zip
  read_rows --> empty: no rows
  read_rows --> schema_drift: wrong column count
  loaded --> skipped: build again
  corrupt --> loaded: re-ingest (human approved)
  empty --> loaded: re-ingest
  schema_drift --> loaded: re-ingest""", height=330)
        st.caption("`skipped` is not stored: it is what `ingest_file` returns when the ledger already says `loaded`.")
    with right:
        per_feed = ledger.groupby(["feed", "status"]).size().reset_index(name="files")
        st.altair_chart(alt.Chart(per_feed).mark_bar(cornerRadiusEnd=4)
                        .encode(x=alt.X("files:Q", title="Files"), y=alt.Y("feed:N", title=None),
                                color=alt.Color("status:N", title="Status", legend=alt.Legend(orient="bottom"),
                                                scale=alt.Scale(domain=["loaded", "corrupt", "empty", "schema_drift"],
                                                                range=["#0aac23", "#dc3c3d", "#f2a600", "#6a4ce2"])),
                                tooltip=["feed", "status", "files"]).properties(height=alt.Step(34)))
    st.markdown("**Lineage explorer.** Pick a file and follow its rows through the layers (every row keeps `_source_file`).")
    pick = st.selectbox("File", ledger.file.tolist(), key="acad_lineage_file")
    feed = ledger.loc[ledger.file == pick, "feed"].iloc[0]
    silver = "silver.events" if feed == "events" else "silver.articles"
    lineage = queries.run(f"SELECT (SELECT COUNT(*) FROM bronze.{feed} WHERE _source_file = ?) AS bronze_rows, "
                          f"(SELECT COUNT(*) FROM {silver} WHERE _source_file = ?) AS silver_rows", [pick, pick])
    c1, c2, c3 = st.columns(3)
    c1.metric("Ledger status", ledger.loc[ledger.file == pick, "status"].iloc[0])
    c2.metric(f"bronze.{feed} rows", f"{int(lineage.bronze_rows[0]):,}")
    c3.metric(f"{silver} rows", f"{int(lineage.silver_rows[0]):,}",
              help="Silver can be smaller: a duplicate kept from a newer file belongs to that file.")
    academy.show_excerpt("src/pulse/pipelines/ingest.py", "already = con.execute", "return \"skipped\"", 4,
                         note="The two lines that make re-runs safe")
    academy.note("Run `python run.py build` twice in class. The second run reports every file as skipped and the "
                 "same row counts.")

# ----------------------------------------------------------------------------- 3. schema on read vs write
with tabs[2]:
    types = queries.run("""SELECT table_schema || '.' || table_name AS tbl, data_type, COUNT(*) AS columns
                           FROM information_schema.columns
                           WHERE table_schema IN ('bronze', 'silver') AND table_name IN ('events', 'gkg', 'articles')
                           GROUP BY ALL ORDER BY 1, 3 DESC""")
    left, right = st.columns([2, 3])
    with left:
        st.markdown("- **Schema on read:** store first, decide the types when you read. Bronze keeps every column as "
                    "text (`VARCHAR`), so a strange value never stops a load.\n"
                    "- **Schema on write:** the table enforces types when data is written. Silver turns text into "
                    "numbers and dates with `TRY_CAST`, which gives NULL instead of failing; contracts count those NULLs.")
        academy.why("Bronze accepts anything and silver promises types. You get both robustness and safety.")
    with right:
        st.altair_chart(alt.Chart(types).mark_bar().encode(
            x=alt.X("columns:Q", title="Columns", stack=True), y=alt.Y("tbl:N", title=None),
            color=alt.Color("data_type:N", title="Type", legend=alt.Legend(orient="bottom", columns=4)),
            tooltip=["tbl", "data_type", "columns"]).properties(height=alt.Step(34)))
        st.caption("Computed from information_schema: bronze is all VARCHAR, silver has real types.")
    academy.show_excerpt("4-pipelines/duckdb/20_silver.sql", "TRY_CAST(GlobalEventID", None, 6)

# ----------------------------------------------------------------------------- 4. batch vs streaming
with tabs[3]:
    st.markdown("GDELT publishes a new file every 15 minutes. Two ways to load them:")
    st.dataframe(pd.DataFrame([
        ("When it runs", "you start it (python run.py build)", "continuously or on a trigger"),
        ("Read each file once", "our ledger meta.ingest_log", "Auto Loader checkpoint (STREAM read_files)"),
        ("Where in this repo", "src/pulse/pipelines/ingest.py", "7-platforms/databricks/pipeline/01_bronze.sql"),
        ("Good for", "a laptop, a small sample, teaching", "a lakehouse with new files arriving all day"),
    ], columns=["", "Batch (DuckDB track)", "Streaming (Databricks Auto Loader)"]), hide_index=True, width="stretch")
    academy.show_excerpt("7-platforms/databricks/pipeline/01_bronze.sql", "STREAMING TABLE + STREAM read_files", None, 2)
    academy.show_excerpt("7-platforms/databricks/pipeline/01_bronze.sql", "FROM STREAM read_files(:events_landing_path", None, 1)
    academy.why("Both give exactly-once loading. The ledger shows the idea in 10 lines; Auto Loader does it at scale.")

# ----------------------------------------------------------------------------- 5. dimensional model
with tabs[4]:
    gold = queries.run("""SELECT table_name, column_name, data_type FROM information_schema.columns
                          WHERE table_schema = 'gold' ORDER BY table_name, ordinal_position""")
    # Keys: a table whose column has the same name as a dimension's key joins to it. Derived, not drawn by hand.
    KEYS = {"dim_country": "country_fips", "dim_domain": "domain", "dim_cameo_root": "event_root_code",
            "fct_articles": "article_id"}
    lines = ["erDiagram"]
    for table, cols in gold.groupby("table_name", sort=True):
        # One line per column: "TYPE name", plus PK on the key. DECIMAL(18,3) -> DECIMAL (Mermaid wants one word).
        body = [f"    {t.split('(')[0]} {c}{' PK' if KEYS.get(str(table)) == c else ''}"
                for c, t in zip(cols.column_name, cols.data_type, strict=True)]
        lines += [f"  {table} {{", *body, "  }"]
    for parent, key in KEYS.items():
        for child in sorted(set(gold.table_name[(gold.column_name == key) & (gold.table_name != parent)])):
            lines.append(f'  {parent} ||--o{{ {child} : "{key}"')
    ui.mermaid("\n".join(lines), height=640)
    sizes = queries.run("SELECT (SELECT COUNT(*) FROM gold.bridge_article_domain) AS bd, "
                        "(SELECT COUNT(*) FROM gold.bridge_article_country) AS bc, "
                        "(SELECT COUNT(*) FROM gold.fct_articles) AS fa")
    c1, c2, c3 = st.columns(3, border=True)
    c1.metric("Articles (fact rows)", f"{int(sizes.fa[0]):,}")
    c2.metric("Domains per article (avg)", f"{sizes.bd[0] / max(sizes.fa[0], 1):.2f}", help="bridge rows / article rows")
    c3.metric("Countries per article (avg)", f"{sizes.bc[0] / max(sizes.fa[0], 1):.2f}")
    st.markdown("- **Fact**: one row per thing that happened (an article, a day x country x event type).\n"
                "- **Dimension**: the vocabulary you slice by (country, domain, event type).\n"
                "- **Bridge**: many-to-many. An article covers several domains, so `bridge_article_domain` holds one "
                "row per pair and the fact stays at one row per article.")
    academy.mistake("Joining facts to a bridge and then summing: an article in two domains is counted twice. Count "
                    "`DISTINCT article_id` (that is why the `article_count` metric is written that way).")

# ----------------------------------------------------------------------------- 6. data quality
with tabs[5]:
    dq = queries.run("SELECT layer, severity, passed FROM meta.dq_results")
    by = dq.assign(result=dq.passed.map({True: "pass", False: "fail"})).groupby(["layer", "severity", "result"]).size()
    by = by.reset_index(name="checks")
    st.altair_chart(alt.Chart(by).mark_bar(cornerRadiusEnd=4).encode(
        x=alt.X("checks:Q", title="Checks"), y=alt.Y("layer:N", sort=["ingest", "bronze", "silver", "gold"], title=None),
        color=alt.Color("severity:N", scale=alt.Scale(domain=["error", "warn"], range=["#C3272E", "#f2a600"]),
                        legend=alt.Legend(orient="bottom")),
        tooltip=["layer", "severity", "result", "checks"]).properties(height=alt.Step(34)))
    st.caption(f"{int(dq.passed.sum())} of {len(dq)} checks pass right now (meta.dq_results, written by the last build).")
    st.markdown("Six dimensions people usually check: **completeness** (required), **uniqueness** (unique), **validity** "
                "(ranges, known codes), **consistency** (gold reconciles with silver), **timeliness** (no future dates), "
                "**volume** (has rows, no duplicate flood). The Data contracts page shows how each check is generated.")
    st.page_link("views/academy_contracts.py", label="Next: Data contracts", icon=":material/arrow_forward:")
