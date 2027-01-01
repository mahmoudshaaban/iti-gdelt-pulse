# Plan 001: how GDELT Pulse is built

> Spec Kit step: `/speckit-plan`. Input: [spec.md](spec.md) and [constitution.md](constitution.md).
>
> The spec said **what**. The plan says **how**: architecture, technology choices, and the risks we
> accept. Every decision points back to the requirement (FR / NFR) it serves.

## 1. Architecture

```text
                 GDELT (every 15 min, whole world)
                 ├── Events feed  *.export.CSV.zip   61 columns: who did what to whom (CAMEO codes)
                 └── GKG feed     *.gkg.csv.zip      27 columns: articles, themes, places, tone
                               │
        data/sample/ (committed) + data/online/ (--online) + data/faults/ (chaos lab)
                               │
  ┌────────────────────────────▼──────────────────────────────┐
  │ INGEST  src/pulse/pipelines/ingest.py                               │   bad file -> a row in meta.ingest_log
  │ BRONZE  bronze.events, bronze.gkg   (raw text + lineage)  │   (status + reason), never a crash
  └────────────────────────────┬──────────────────────────────┘
  ┌────────────────────────────▼──────────────────────────────┐   3-semantics/*.yaml
  │ SILVER  4-pipelines/duckdb/20_silver.sql                  │   ontology, domains, regions
  │   silver.events  silver.articles  silver.article_themes   │          │
  │   silver.article_countries  silver.country_centroids      │          ▼  ref.* tables
  └────────────────────────────┬──────────────────────────────┘
  ┌────────────────────────────▼──────────────────────────────┐
  │ GOLD    4-pipelines/duckdb/30_gold.sql   (star schema)    │
  │   dims:    dim_country  dim_domain  dim_cameo_root        │
  │   facts:   fct_articles  fct_events_daily  fct_event_sources
  │   bridges: bridge_article_domain  bridge_article_country  │
  └───────┬─────────────────────┬─────────────────────┬───────┘
          │                     │                     │
  2-contracts/*.yaml     5-agents + src/pulse     6-apps/newsroom (Streamlit News Hub)
  -> quality checks      analyst / briefing /     feed, filters, radar, health,
  -> meta.dq_results     pipeline-ops (READ,      agents, chaos lab
                         WRITE sandbox, EXTERNAL
                         with human approval)

  Same layers on Databricks (7-platforms/databricks/): Lakeflow pipeline -> Unity Catalog ->
  metric views -> AI/BI dashboard + Genie, Unity Ontology pages, OntoBricks knowledge graph.
```

## 2. Decisions

| # | Decision | Why | Alternatives we rejected | Serves |
|---|---|---|---|---|
| D1 | **DuckDB** as the laptop engine, one file `data/warehouse/gdelt.duckdb` | Runs in-process, no server, fast SQL, free. | PostgreSQL (needs a server), pandas only (no SQL lesson) | NFR-01, NFR-02, NFR-03 |
| D2 | **Databricks Lakeflow** (Spark Declarative Pipelines) for the cloud track | Streaming tables give "read each file once" for free; expectations enforce rules inside the pipeline; Unity Catalog governs tables. | Hand-written Spark jobs (more code, no lineage) | FR-18 |
| D3 | **Add the GKG feed** next to Events | Events only carry CAMEO action codes; GKG carries themes, places, titles and outlets, which domains and a news feed need. | Classify events by keyword in the URL (unreliable) | FR-01, FR-07, FR-10 |
| D4 | **Themes -> domains mapping** in `3-semantics/domains.yaml` (SQL `LIKE` patterns + `min_hits`) | Thousands of GDELT themes, seven human domains. A readable rule file anyone can edit; no model needed. | An ML classifier (opaque, hard to test), an LLM per article (slow, costs money) | FR-07, NFR-03 |
| D5 | **Bridge tables** for article x domain and article x country | An article is about several domains and mentions several countries: a many-to-many relationship. A bridge keeps facts at one row per article. | A list column in the fact (breaks first normal form, cannot join) | FR-07, FR-10 |
| D6 | **Additive daily event fact** (`events`, `articles`, `tone_sum`, `goldstein_sum`) | Sums roll up correctly to any level; averages are computed at query time from the sums. | Storing averages (wrong when re-aggregated) | FR-09, FR-11 |
| D7 | **ODCS-style YAML contracts** that generate SQL checks (`src/pulse/contracts/quality.py`) | A contract is readable by people and executable by machines. One check = one SQL returning `bad`. | Great Expectations / dbt tests (more setup for a one-hour lecture) | FR-06, NFR-08 |
| D8 | **One semantic source** (`3-semantics/`) generating OWL, Unity Ontology pages and **metric views** | Edit a formula once and every consumer gets it: agents, dashboard, Genie, OntoBricks. | Copying definitions into each tool (they drift apart) | FR-09, FR-17 |
| D9 | **A plain Python agent loop** (`src/pulse/agents/harness.py`) with risk-labelled tools | Learners can read the whole loop in one screen: model -> tool calls -> fenced results -> answer. | A large agent framework (hides the lesson) | FR-13, FR-14, FR-15 |
| D10 | **Scripted offline planner** by default, Claude with `--live` | The demo runs free and repeatable in class; the live model is a switch. | Live model only (costs money, needs an account) | NFR-03 |
| D11 | **Streamlit** News Hub on the laptop; **AI/BI dashboard + Genie** on Databricks | Streamlit is pure Python; AI/BI and Genie are the native Databricks way to browse and to ask questions. | A React front end (too much code for the lesson) | FR-10, FR-11, FR-12, FR-18 |
| D12 | **Thinned committed sample**: a fixed 1 in 2 of the rows, the same for every country (checksum of the row id); history as daily counts | Keeps the repository small while staying worldwide and reproducible. | Full files (about 44 MB), MENA only (no world view) | NFR-09, FR-01 |
| D13 | **Translations in YAML, one file per page and language** (`locales/<lang>/<page>.yaml`), read by a 100-line helper with English fallback; language and theme kept in the URL | Learners and translators edit text without Python; parallel work on pages never conflicts; a test checks that the three languages match. | gettext/.po files (tooling most learners don't know), a translation library, machine translation at run time (cost, quality) | FR-23, FR-24, NFR-10 |
| D14 | **One concept = three levelled tabs**, written as data (`sections`, `diagrams`, `tables`) and drawn by one helper (`learning.py`) | Same look on every Academy page; the roadmap and concept map are generated from the same data, so links never go stale. | Three separate pages per level (readers lose the thread), free-form page code (inconsistent) | FR-25 |
| D13 | **Full rebuild** of silver and gold on every run | The sample is small; a full rebuild is the simplest correct choice. | Incremental merge logic (clever, error-prone) | NFR-07, constitution rule 9 |
| D14 | **Date events by reported day** (`DATEADDED`), not by event day | A news hub tracks today's coverage; event days can be years old. | Event day (charts full of old dates) | FR-11 |

## 3. Data model in one picture

```text
dim_domain ──< bridge_article_domain >── fct_articles ──< bridge_article_country >── dim_country
                                          (1 per article:                              (region from
                                           primary_domain,                              regions.yaml)
                                           primary_country)                                 │
dim_cameo_root ──< fct_events_daily (day x country x event type, additive) >────────────────┤
dim_cameo_root ──< fct_event_sources (1 per event, with source_url for citations) >─────────┘
```

## 4. Risks and mitigations

| Risk | Effect | Mitigation | Check or file |
|---|---|---|---|
| GDELT publishes a corrupt, empty or drifted file | Missing or shifted data | The ledger records it; contracts fail loudly; pipeline-ops proposes a re-load with approval | `ingest.no_*`, [../8-ops/runbooks/](../8-ops/runbooks/) |
| The same rows arrive many times | Inflated counts | `ROW_NUMBER` de-duplication in silver; bronze warns | `bronze.*.no_duplicate_flood`, `*.unique` |
| Theme rules too broad (the "ICT theme bundle" lesson: recipe pages looked like Technology) | Wrong domains | Specific themes only for Technology, `min_hits`, human review of samples | `gold.fct_articles.domain_coverage` |
| YAML reads `NO` (Norway) as `false` (the "Norway problem") | A country lands in "Other" | Quote every code in `regions.yaml` | `gold.dim_country.few_unknown_regions` |
| A model invents numbers | Wrong answers that sound right | Gold-only SQL, citations required, ontology formulas | `guard_sql`, analyst prompt |
| Text inside a news article tries to instruct the model (prompt injection) | Agent misbehaves | Tool results fenced as untrusted data; `EXTERNAL` tools need a human | `harness.fence`, `Context.approve` |
| Live model costs money in class | Surprise bill | Offline planner by default; `--live` is explicit | `src/pulse/agents/planner.py` |
| DuckDB SQL and Spark SQL differ | The two tracks drift apart | Portable SQL in contracts; the same YAML runs on both | [../2-contracts/README.md](../2-contracts/README.md) |
| GDELT is machine-coded | Places and actors can be wrong | Every answer carries the caveat "coverage, not ground truth" | `ontology.yaml` `caveat` |
