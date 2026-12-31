# GDELT Pulse on Databricks: the same data product, a managed platform

> **Status: tested on Databricks Free Edition (serverless), 2026-12-30.** `gdelt_pulse_job` passed end to end: 56 files staged,
> 101/101 contract checks, row counts and metric-view numbers equal to DuckDB, offline agents ran on Spark.
> The code now generates **102** checks for Databricks (`silver.articles.no_injected_instructions` was added after
> those runs); no run has confirmed 102/102 yet.
> Not yet run: live Claude, Genie, Unity Ontology, OntoBricks; the dashboard is deployed but not checked by eye.
> Details at the end ([What is tested](#what-is-tested-and-what-is-not)).
> If a step fails, the [Troubleshooting](#troubleshooting) table is the first place to look.

The DuckDB track runs on a laptop. This track runs the **same** data product on Databricks: the same data
contracts, the same semantic layer, the same agents, the same sample files. Only the engine changes. That is the
point of the lesson: **if your specs, contracts and semantics are files, the platform is a detail.**

```
data/sample/{events,gkg}/*.zip
      │  10_stage_files  (Python: same read_rows() as DuckDB; bad files -> meta.ingest_log)
      ▼
/Volumes/<catalog>/meta/files/landing/{events,gkg}/*.tsv.gz
      │  Lakeflow pipeline  (SQL: pipeline/01_bronze.sql -> 02_silver.sql -> 03_gold.sql, with expectations)
      ▼
bronze.events, bronze.gkg ─► silver.* ─► gold.* (star schema, identical to DuckDB)
      │                                     │
      │  20_quality: 2-contracts/*.yaml ─► meta.dq_results        25_semantic_layer: gold.mv_events, gold.mv_articles
      ▼                                     ▼
30_agents (analyst, briefing, pipeline-ops)      AI/BI dashboard "News Hub"  ·  Genie space  ·  Unity Ontology  ·  OntoBricks
```

## 1. Where everything is

The bundle root is `iti-gdelt-pulse/` (`databricks.yml`), so `bundle deploy` uploads the shared folders too.

| Path | What it is | Shared with DuckDB? |
|---|---|---|
| `databricks.yml` | the bundle: variables (`catalog`, `secret_scope`, `warehouse_id`), includes, sync excludes | |
| `7-platforms/databricks/resources/` | `pipeline.yml`, `job.yml`, `dashboard.yml`: the Databricks resources | |
| `7-platforms/databricks/pipeline/` | the Lakeflow SQL: bronze (generated), silver, gold | mirrors `4-pipelines/duckdb/` |
| `7-platforms/databricks/notebooks/` | one notebook per job task, one lesson each | |
| `7-platforms/databricks/dashboard/` | the AI/BI dashboard as code (`gdelt_news_hub.lvdash.json`) | plays the role of `6-apps/` |
| `7-platforms/databricks/genie/` | the Genie space: instructions, example SQL, `genie_agent.json` | |
| `7-platforms/databricks/ontobricks/` | optional knowledge-graph lab | |
| `7-platforms/databricks/generate_bronze.py` | writes `pipeline/01_bronze.sql` from `src/pulse/core/gdelt.py` | |
| `src/pulse/` | the Python package, one subpackage per layer: `core/`, `contracts/`, `semantics/`, `pipelines/`, `agents/`; plus `platforms/spark_ingest.py` and `SparkWarehouse` for Databricks | **yes** |
| `2-contracts/*.yaml` | one data contract per table: checks are generated from them | **yes, unchanged** |
| `3-semantics/` | ontology, domains, regions; `build.py` generates OWL, Unity pages, metric views | **yes** |
| `data/sample/` | 28 events + 28 gkg files (7 days, every 6 hours) | **yes** |

## 2. Prerequisites

1. A Databricks workspace. **Free Edition** works in principle (serverless only, which is all this bundle uses):
   sign up at https://www.databricks.com/learn/free-edition.
2. The Databricks CLI, version **0.281.0 or newer** (the dashboard uses `dataset_catalog`):
   `brew tap databricks/tap && brew install databricks` (macOS) or see the CLI docs; check with `databricks --version`.
3. Optional, only for live agents: an Anthropic API key (costs money). The default run needs no key.

## 3. Log in and deploy

```bash
cd iti-gdelt-pulse
databricks auth login --host https://<your-workspace>.cloud.databricks.com   # opens the browser, saves a profile
databricks bundle validate                                                    # checks the YAML and resolves variables
databricks bundle deploy                                                      # uploads files, creates pipeline, jobs, dashboard
```

`mode: development` prefixes every resource with `[dev <your name>]`, so several students can share a workspace.

**Can't create a catalog?** (common on Free Edition) Use the catalog you already have:
`databricks bundle deploy --var catalog=workspace`, and pass the same `--var` to `bundle run`.

## 4. Run the whole demo

```bash
databricks bundle run gdelt_pulse_job
```

One job, six tasks, one lesson each (Workflows → Jobs → `gdelt_pulse_job` shows them as a graph):

| Task | Notebook / resource | What it does | What it teaches |
|---|---|---|---|
| `setup` | `00_setup.py` | catalog, schemas `meta ref bronze silver gold`, volume `meta.files` with `landing/raw/faults` per feed, `ref.*` from `3-semantics/*.yaml` | Unity Catalog namespaces; reference data comes from the semantic layer, not from code |
| `stage_files` | `10_stage_files.py` | checks every zip with `read_rows()`, stages good ones as `.tsv.gz`, writes the ledger `meta.ingest_log` | Spark can't read zip; **a bad file is a ledger row, not a crash**; idempotency |
| `pipeline` | `pipeline/**` (the 3 `.sql` files) | Auto Loader streaming tables `bronze.events` / `bronze.gkg`, then materialized views for silver and gold | declarative pipelines; exactly-once file ingestion; **expectations** (warn / drop / fail) |
| `quality` | `20_quality.py` | runs every check generated from `2-contracts/*.yaml`, writes `meta.dq_results` | **one contract, two engines**: expectations prevent, checks detect |
| `semantic_layer` | `25_semantic_layer.py` | creates `gold.mv_events` and `gold.mv_articles` from `3-semantics/generated/metric_view.sql` | metric views: one formula for dashboard, Genie and agents; why a bridge is not a metric-view join |
| `agents` | `30_agents.py` | analyst, briefing supervisor and pipeline-ops on `SparkWarehouse` | the agent code doesn't know the engine; least privilege; human approval |

Job parameters (Run now with different parameters, or `--params`):

| Parameter | Default | Meaning |
|---|---|---|
| `catalog` | `iti_gdelt` | where every table goes |
| `online_files` | `0` | `> 0` also pulls the latest N x 15-minute slots from GDELT (both feeds, worldwide); needs internet from serverless |
| `inject_fault` | `none` | chaos lab: `corrupt_zip` or `schema_drift` breaks the newest events file |
| `live_agents` | `false` | `true` = Claude plans the tool calls (needs the secret below, costs money) |
| `approve_reingest` | `false` | the human "yes" for the pipeline-ops agent's re-load |

### The DuckDB → Databricks mapping (the slide in one table)

| Concept | DuckDB track | Databricks track |
|---|---|---|
| Raw files → bronze | `src/pulse/pipelines/ingest.py` inserts rows | `10_stage_files` + Auto Loader streaming tables |
| "Skip files already loaded" | ledger lookup | ledger lookup **and** Auto Loader checkpoints |
| Silver / gold | `4-pipelines/duckdb/*.sql`, `CREATE OR REPLACE TABLE` | `pipeline/*.sql`, `CREATE OR REFRESH MATERIALIZED VIEW` |
| `TRY_STRPTIME`, `UNNEST(string_split())`, `* EXCLUDE` | DuckDB | `try_to_timestamp`, `explode(split())`, `* EXCEPT` |
| Data quality | contract checks after the build | **expectations inside** the pipeline + the same contract checks after |
| Semantic layer | `src/pulse/semantics/ontology.py` + the agents' `lookup_ontology` tool | the same, plus UC metric views, Unity Ontology pages |
| "Talk to the data" | Streamlit app + agents | AI/BI dashboard + Genie + the same agents |
| Read-only agents | `duckdb.connect(read_only=True)` | Unity Catalog `GRANT SELECT` to the job's principal |

## 5. Look at the results

- **Data**: Catalog → `<catalog>` → `gold`. Open `fct_articles`; check the lineage tab (bronze → silver → gold).
- **Pipeline**: Pipelines → `gdelt_pulse_pipeline` → the graph, and each table's *Data quality* tab (expectation counts).
- **Checks**: `SELECT * FROM <catalog>.meta.dq_results ORDER BY passed, severity` (all should pass on the sample).
- **Dashboard**: Dashboards → *GDELT Pulse - News Hub* → check the pages → **Publish**. Details: `dashboard/README.md`.
- **Agent output**: the briefing is saved in `/Volumes/<catalog>/meta/files/sandbox/`.

## 6. Genie: ask the news in plain English

Genie spaces have no bundle resource, so `genie/README.md` gives the click steps (about 10 minutes) and a CLI
command that creates the space from `genie/genie_agent.json`. Try "latest technology news in Egypt" and
"which domains dominate MENA coverage", then ask the analyst agent the same question: both must agree, because
both use the same semantic layer.

## 7. Chaos lab on Databricks

```bash
databricks bundle run gdelt_pulse_job --params inject_fault=corrupt_zip
```

1. `stage_files` records the broken copy as `corrupt` in `meta.ingest_log` and stages nothing.
2. `quality` turns `ingest.no_corrupt_files` red (the bronze rows from earlier runs stay: Auto Loader never re-reads a file).
3. `agents`: pipeline-ops reads the failing check and the ledger, inspects the file, writes a fix proposal to the
   sandbox, and **asks** to re-load. With `approve_reingest=false` the answer is no.
4. Approve and fix: `databricks bundle run gdelt_pulse_job --params approve_reingest=true`, or open `30_agents`
   interactively and set the widget. The broken copy is removed, the clean file is staged, the next run is green.

## 8. Live agents (optional, costs money)

```bash
databricks secrets create-scope gdelt_pulse
databricks secrets put-secret gdelt_pulse anthropic_api_key       # paste the key when asked
databricks bundle run gdelt_pulse_job --params live_agents=true
```

The key never appears in code or in the job definition: the notebook reads it with `dbutils.secrets.get`.

## 9. Unity Ontology and OntoBricks (optional)

- **Unity Ontology**: `databricks bundle run gdelt_pulse_publish_ontology` posts one DRAFT page per metric, news
  domain, CAMEO event type and region (`3-semantics/generated/unity_pages.json`). A domain expert reviews and
  publishes them. It may not be enabled on your workspace.
- **OntoBricks**: import `3-semantics/generated/gdelt.ttl` and map it to the gold tables: `ontobricks/README.md`.

## 10. Change something (the real lesson)

| You change | Then run | Everything that follows it |
|---|---|---|
| `3-semantics/domains.yaml` (a theme pattern) | `python 3-semantics/build.py`, deploy, run the job | `ref.domain_rules` → bridge → `primary_domain` → dashboard, Genie, Unity pages, OWL |
| `3-semantics/ontology.yaml` (a metric formula) | `python 3-semantics/build.py`, deploy, run the job | both metric views, Unity pages; agents read it directly |
| `2-contracts/*.yaml` (a quality rule) | deploy, run the job | the next `quality` task, on Databricks and on DuckDB |
| `src/pulse/core/gdelt.py` (a column list) | `python 7-platforms/databricks/generate_bronze.py`, deploy | `pipeline/01_bronze.sql` |

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `bundle validate`: warehouse lookup fails | no warehouse named *Serverless Starter Warehouse* | `--var warehouse_id=<id>` (`databricks warehouses list`) |
| `setup`: cannot create catalog | Free Edition / no `CREATE CATALOG` | deploy and run with `--var catalog=workspace` |
| `bundle validate`: unknown field `parameters` / Terraform `openpgp: key expired` | CLI too old (0.267) | install Databricks CLI 1.x |
| `catalogs create`: *Metastore storage root URL does not exist* | Free Edition: catalogs only from the UI (Default Storage) | use `--var catalog=workspace`, or create the catalog in the UI |
| pipeline create: *Single asterisk glob pattern is not supported* | `*.sql` glob | use `../pipeline/**` (already fixed) |
| `stage_files`: `OSError: [Errno 5] Input/output error` on `/Volumes` | a library seeks back while writing | build the file in memory, then one `write_bytes()` (already fixed) |
| job succeeds but every table is empty | the workspace unpacked the sample zips | `repack_sample()` (already fixed); staging now fails loudly if it finds no files |
| `ModuleNotFoundError: pulse` | notebook not in `7-platforms/databricks/notebooks/` of the deployed bundle | run notebooks from the bundle folder (`.bundle/gdelt_pulse/dev/files/...`), not a copy |
| `stage_files`: `{'skipped': 56}` and nothing new | already staged (idempotency) | expected; to restage everything, `DELETE FROM meta.ingest_log` and remove `landing/` |
| pipeline: `UNBOUND_SQL_PARAMETER` / unknown `:events_landing_path` | pipeline parameters not applied or old runtime | check `parameters` in `resources/pipeline.yml`; keep `channel: CURRENT` |
| pipeline: no rows in bronze | landing folders empty or wrong path | list `/Volumes/<catalog>/meta/files/landing/events/` in Catalog Explorer |
| `quality`: schema checks fail with `bad = 10` | `information_schema` not resolved in your catalog | `SparkWarehouse` runs `USE CATALOG`; make sure the `catalog` parameter matches |
| `semantic_layer`: metric view error | runtime too old, or a YAML detail | needs YAML version 1.1 (DBR 17.2+); read the error, then `3-semantics/build.py` |
| dashboard: "table not found" | job not run yet, or deployed with another catalog | run the job; deploy and run with the same `--var catalog` |
| agents: `live_agents=true` fails on the secret | scope or key missing | section 8 |

## What is tested and what is not

Verified **offline** (no workspace, no credentials):

- every `.py` compiles; every `.yml`/`.yaml` loads; the dashboard and Genie JSON load;
- `3-semantics/build.py` and `generate_bronze.py` run and regenerate their files;
- the silver and gold SQL, translated mechanically back to DuckDB (`try_to_timestamp` → `TRY_STRPTIME`, `explode(split())`
  → `UNNEST(string_split())`, `EXCEPT` → `EXCLUDE`) and run on the local bronze, produce **row-for-row the DuckDB gold**
  (only floating-point sums differ in the last digits, from summation order);
- every gold table and column named in `2-contracts/*.yaml` exists in `pipeline/03_gold.sql`;
- every dashboard dataset and widget query runs on the local DuckDB warehouse; the Genie example SQL without `MEASURE()` too.

**Tested on a live workspace** (Databricks Free Edition, serverless, 2026-12-30, CLI 1.34.0, `--var catalog=workspace`):
`bundle validate` and `deploy`; the whole `gdelt_pulse_job` (setup, staging, pipeline, quality, semantic layer, agents);
Auto Loader with `format => 'text'` and the bronze `split()` projection; pipeline parameters; expectations; `information_schema`
on streaming tables and materialized views; both metric views with `MEASURE()`; `%pip` on serverless; the offline agents on
Spark SQL. Result: 56 files staged, **101/101** contract checks, every row count and metric equal to DuckDB.
Today `quality.load_checks("databricks")` returns 102 checks (one prompt-injection check added later); the next run
should report 102/102.

Fixed on the way (each is a lesson): pipelines accept only `**` globs; the workspace **unpacks .zip files** on upload
(`spark_ingest.repack_sample` zips them again); volumes take whole-file writes only (zips are built in memory);
Spark rejects `IN (subquery)` inside `ORDER BY` (moved into `SELECT`); Spark binds `?` with `spark.sql(sql, args=...)`.

**Not tested yet:** the dashboard rendering by eye (it is deployed); the Genie space; the Unity Ontology job;
OntoBricks; internet access for `online_files`; live Claude on Databricks.
