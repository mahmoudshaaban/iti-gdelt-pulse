# GDELT Pulse: technical guide

For people who **build, use, maintain and extend** the project. Read [README.md](README.md) first for the
tutorial. Every command below runs from `iti-gdelt-pulse/`. Numbers come from runs on the committed sample.

Contents: [1. Architecture](#1-architecture) · [2. How it is built](#2-how-it-is-built) ·
[3. How it is used](#3-how-it-is-used) · [4. How to maintain it](#4-how-to-maintain-it) ·
[5. How to extend it](#5-how-to-extend-it) · [6. Troubleshooting](#6-troubleshooting) · [7. Glossary](#7-glossary)

---

## 1. Architecture

### 1.1 Components

| Component | Files | Responsibility |
|---|---|---|
| Entry point | `run.py` | one CLI for every command (`app`, `build`, `ask`, `brief`, `chaos`, `triage`, `evals`, `semantics`, `contracts`, `sample`, `sample-focus`, `history`) |
| Settings | `src/pulse/core/config.py` | every path, the row cap (`MAX_ROWS = 200`), the model id, the focus region |
| Editions | `3-semantics/editions.yaml`, `src/pulse/core/editions.py` | the versions of the News Hub (ai_data by default, world hidden) and the focus rules behind `in_focus` |
| Source facts | `src/pulse/core/gdelt.py` | the two feeds, their column lists (61 and 27), file names and URLs |
| Download | `src/pulse/pipelines/fetch.py` | pull 15-minute files; slim GKG; thin the committed sample; the focus sample (on-topic rows only) |
| Domain sources | `3-semantics/sources.yaml`, `src/pulse/pipelines/sources.py` | blogs (RSS/Atom), Hacker News, arXiv, HF papers, GDELT DOC: polite batch fetch, five parsers, one item shape, bronze JSON files |
| Ingest | `src/pulse/pipelines/ingest.py` | zip -> bronze, the ledger `meta.ingest_log`, idempotency |
| Pipeline | `src/pulse/pipelines/build.py` | `build()` and `reingest()`: ref tables, ingest, SQL, checks, results |
| Lineage | `src/pulse/pipelines/lineage.py` | table-level lineage parsed from `4-pipelines/duckdb/*.sql`, plus the Python steps, as nodes and edges |
| Transform SQL | `4-pipelines/duckdb/*.sql` | silver and gold |
| Contracts | `2-contracts/*.yaml`, `src/pulse/contracts/quality.py` | contracts -> SQL checks -> `meta.dq_results` |
| Semantics | `3-semantics/*.yaml`, `src/pulse/semantics/ontology.py`, `3-semantics/build.py` | meaning, `ref.*` rows, the `lookup_ontology` tool, generated exports |
| Ontology tooling | `3-semantics/export_owl.py`, `3-semantics/auto_ontology.py` | OWL + R2RML with the Unity Catalog mapping for OntoBricks; offline candidate classes and relations for human review |
| Engine adapter | `src/pulse/core/warehouse.py` | `DuckDBWarehouse`, `DatabricksWarehouse`, `SparkWarehouse`: one `query()` method |
| Agent harness | `src/pulse/agents/harness.py` | the loop, risk levels, SQL guard, untrusted-data fence, approval gate, trace |
| Agents | `src/pulse/agents/team.py`, `5-agents/prompts/*.md` | analyst, briefing, pipeline-ops and their 14 tools |
| Models | `src/pulse/agents/planner.py` (offline), `src/pulse/agents/llm.py` (Claude) | both implement the `LLM` protocol (`next()` -> `Reply`) |
| Local wiring | `src/pulse/apps/local.py` | builds the `Context` for DuckDB, runs an agent once |
| Chaos lab | `src/pulse/ops/chaos.py` | 6 faults on a copy of a file, `clear()` |
| Evals | `src/pulse/agents/evals.py`, `5-agents/evals/cases.yaml`, `verified_queries.yaml` | grade agent traces offline; execution accuracy of the analyst's SQL against verified SQL |
| App | `6-apps/newsroom/` | Streamlit News Hub: `app.py`, `filters.py`, `queries.py`, `ui.py`, `academy.py`, `charts.py` (ECharts), `graph.py` (node graphs), `progress.py` (learning progress), `views/` (23 pages) |
| Databricks | `databricks.yml`, `7-platforms/databricks/`, `src/pulse/platforms/spark_ingest.py` | bundle, Lakeflow SQL, notebooks, dashboard, Genie |
| Ops | `8-ops/runbooks/*.md` | one procedure per alarm, read by people and by the ops agent |

### 1.2 Data flow and schemas

```text
3-semantics/*.yaml ──► ref.countries, ref.domains, ref.domain_rules, ref.subtopic_rules, ref.cameo_root,
                       ref.focus_rules (editions.yaml)                                       (load_reference)
data/history/*.csv ──► silver.topic_daily_history, silver.country_daily_history          (build.load_history)
data/{sample,sample_focus,online,faults}/{events,gkg}/*.zip ──► bronze.events, bronze.gkg + meta.ingest_log   (ingest.py)
data/sample_sources/<kind>/<feed>.json ──► bronze.source_items + meta.source_log      (ingest.ingest_sources)
3-semantics/sources.yaml ──► ref.sources, ref.source_subtopics                          (load_reference)
bronze ──► silver.events, silver.articles, silver.article_themes,
           silver.article_countries, silver.country_centroids                           (20_silver.sql)
silver + ref ──► gold.dim_*, gold.bridge_*, gold.fct_*                                   (30_gold.sql)
gold + history ──► gold.fct_topic_daily, gold.fct_country_daily                          (40_trends.sql)
gold.fct_topic_daily ──► gold.fct_topic_forecast, gold.topic_outlook                     (forecast.py)
every table ──► 164 checks ──► meta.dq_results                                          (quality.py)
```

One DuckDB file, `data/warehouse/gdelt.duckdb`, holds 5 schemas and 37 tables:
`meta` 3, `ref` 8, `bronze` 3, `silver` 9 (including the live and history daily counts), `gold` 14.

### 1.3 Gold data model (star schema with bridges)

```text
                         gold.dim_domain                         gold.dim_country
                         domain (PK)                             country_fips (PK)  -- FIPS 10-4, e.g. EG
                         description, sort_order                 country_name, region, lat, lon
                              ▲                                        ▲         ▲            ▲
                              │ domain                    country_fips │         │            │
              gold.bridge_article_domain             gold.bridge_article_country │            │
              article_id, domain, theme_hits         article_id, country_fips,   │            │
                              │                      mentions                    │            │
                              ▼ article_id                 │ article_id          │            │
                         gold.fct_articles  ◄──────────────┘                     │            │
                         article_id (PK), published_at, published_date,          │            │
                         source_name, url, title, tone,                          │            │
                         primary_domain ──► dim_domain   primary_country_fips ───┘            │
                         persons, organizations, in_focus, origin  (editions)                 │
                                                                                              │
gold.dim_cameo_root ◄── event_root_code ── gold.fct_events_daily ── country_fips ─────────────┤
event_root_code (PK)                       event_date, country_fips, event_root_code,         │
event_root_name,                           quad_class, events, articles, tone_sum,            │
quad_class, quad_class_name                goldstein_sum            (additive only)           │
        ▲                                                                                     │
        └──── event_root_code ── gold.fct_event_sources ── country_fips ──────────────────────┘
                                 global_event_id (PK), event_date, quad_class, actor1_name,
                                 actor2_name, action_geo_name, num_articles, avg_tone,
                                 goldstein, source_url   (the URL agents cite)
```

Grain of each table:

| Table | One row per | Rows on the sample |
|---|---|---|
| `gold.fct_articles` | article (web news only) | 13,730 (10,019 world sample + 3,711 focus sample) |
| `gold.bridge_article_domain` | article x domain it covers | 31,142 |
| `gold.bridge_article_country` | article x country it mentions | 23,881 |
| `gold.fct_events_daily` | reported day x country x CAMEO root code x quad class | 3,023 |
| `gold.fct_event_sources` | event with a country | 13,444 |
| `gold.dim_country` | country (198 curated + 51 seen in data, region `Other`) | 249 |
| `gold.dim_domain` | news domain | 7 |
| `gold.dim_cameo_root` | CAMEO root code | 20 |

Use `primary_domain` / `primary_country_fips` for "one value per article" charts (they add up to 100%).
Use the bridges for "every article that touches Technology / mentions Egypt".

### 1.4 Module dependencies (`src/pulse/`)

One subpackage per numbered layer (a Python package name can't start with a digit, so the numbers stay on the
folders of declarative files):

| Subpackage | Layer folder it runs | Modules |
|---|---|---|
| `core/` | shared by every layer | `config`, `gdelt`, `warehouse` |
| `contracts/` | `2-contracts/` | `quality` |
| `semantics/` | `3-semantics/` | `ontology` |
| `pipelines/` | `4-pipelines/` | `fetch`, `ingest`, `build` (the DuckDB build) |
| `agents/` | `5-agents/` | `harness`, `team` (the three agents and their tools), `planner`, `llm`, `evals` |
| `apps/` | `6-apps/` | `local` (wiring for the terminal, the app and the evals) |
| `platforms/` | `7-platforms/` | `spark_ingest` (Databricks staging) |
| `ops/` | `8-ops/` | `chaos` |

```text
core.config   core.gdelt   core.warehouse                          <- no internal imports
     │             │              │
semantics.ontology ◄─ config       pipelines.ingest ◄─ gdelt        pipelines.fetch ◄─ gdelt
contracts.quality  ◄─ config, warehouse                            ops.chaos ◄─ config, gdelt
agents.harness     ◄─ config                                       platforms.spark_ingest ◄─ gdelt, ingest
agents.llm         ◄─ config, harness             (imports anthropic only when constructed)
agents.planner     ◄─ ontology, config, harness
pipelines.build    ◄─ ingest, ontology, config, gdelt, quality, warehouse
agents.team        ◄─ ontology, config, gdelt, harness, warehouse
apps.local         ◄─ build, team, config, harness, planner, warehouse (+ llm when --live)
agents.evals       ◄─ chaos, local, build, config, harness
```

Rules: lower layers never import higher ones, except `agents.evals`, which drives the whole demo through
`apps.local`. `agents.team` never imports `pipelines.build` (it gets `reingest` through the `Context`), and nothing
but `agents.llm` imports the Anthropic SDK. That is why the same agents run on DuckDB and on Databricks.

### 1.5 DuckDB versus Databricks

| Concern | DuckDB (laptop) | Databricks (cloud) |
|---|---|---|
| Storage | one file `data/warehouse/gdelt.duckdb` | Unity Catalog catalog (default `iti_gdelt`), volume `meta.files` |
| Raw files -> bronze | `ingest.py` inserts rows | `notebooks/10_stage_files.py` (zip -> `.tsv.gz`) + Auto Loader streaming tables |
| Skip loaded files | ledger lookup | ledger lookup and Auto Loader checkpoints |
| Silver / gold | `CREATE OR REPLACE TABLE`, run in name order | `CREATE OR REFRESH MATERIALIZED VIEW`, ordered by Lakeflow |
| Rules inside the load | none | expectations (warn in bronze, drop / fail in silver) |
| Rules after the load | `quality.py` + `2-contracts/` | the same, in `notebooks/20_quality.py` |
| Metric definitions | `ontology.yaml` read by app and agents | the same, plus metric views `gold.mv_events`, `gold.mv_articles` |
| User interface | Streamlit News Hub | AI/BI dashboard + Genie space |
| Agents' connection | `DuckDBWarehouse(read_only=True)` | `SparkWarehouse`; read-only through Unity Catalog grants |
| Approval | terminal prompt or app button | job parameter `approve_reingest` (default `false`) |
| Secrets | `ant auth login` or `ANTHROPIC_API_KEY` | secret scope `gdelt_pulse`, key `anthropic_api_key` |
| Status | tested | **not yet run on a workspace** |

---

## 2. How it is built

### 2.1 What `python run.py build` does

`pipeline.build()` opens the DuckDB file as the only writer and runs five steps:

| Step | Code | What happens |
|---|---|---|
| 1. Setup | `ingest.setup` | create schemas `meta ref bronze silver gold`, `bronze.events` (61 VARCHAR columns + `_source_file`), `bronze.gkg` (27 + `_source_file`), `meta.ingest_log`, if missing |
| 2. Reference data | `pipeline.load_reference` | rewrite `ref.countries` (198), `ref.domains` (7), `ref.domain_rules` (108 theme patterns), `ref.subtopic_rules`, `ref.focus_rules` (1 keyword expression + 4 theme patterns), `ref.cameo_root` (20) from the YAML |
| 3. Ingest | `ingest.ingest_folder` | for each file from `input_files()`: skip if the ledger says `loaded`; else `read_rows()` -> status `loaded`, `empty`, `corrupt` or `schema_drift`; delete that file's old bronze rows, insert the new ones, upsert one ledger row |
| 4. Transform | `pipeline.transform` | run `4-pipelines/duckdb/*.sql` in name order: `20_silver.sql`, then `30_gold.sql` (full rebuild) |
| 5. Check | `quality.run_checks` + `save_results` | run all 164 checks; a failing query counts as a failed check (`bad = -1`); rewrite `meta.dq_results` |

`input_files()` reads `data/sample/`, then each edition's own sample (`data/sample_focus/`), then `data/online/`, then `data/faults/`. A later folder wins for the same
file name. That is how the chaos lab swaps in a broken copy without touching the original.

Output of a rebuild (nothing new to load):

```json
{"files": {"skipped": 224},
 "rows": {"bronze.events": 13836, "bronze.gkg": 14063, "bronze.source_items": 825, "silver.events": 13836,
          "silver.articles": 14537, "gold.fct_articles": 14537, "gold.fct_event_sources": 13444},
 "checks_passed": "164/164", "failing": []}
```

Timings on a laptop: a fresh build (no warehouse file, 224 files) takes about **9 seconds**; a rebuild that
skips every file takes about **0.6 seconds** (SQL and checks still run).

### 2.2 Key transformations

| Where | Transformation | Why |
|---|---|---|
| `ingest.read_rows` | split every line on TAB, check the column count | GDELT has no quoting; a CSV parser breaks on quotes in titles |
| `20_silver.sql` events | `TRY_CAST`, `TRY_STRPTIME`, `NULLIF(x, '')`, `ROW_NUMBER() OVER (PARTITION BY global_event_id ...)` | types, NULLs, one row per event |
| `20_silver.sql` articles | keep `V2SourceCollectionIdentifier = '1'` (web), title from `<PAGE_TITLE>`, de-duplicate by URL | one row per web article |
| `20_silver.sql` lists | `UNNEST(string_split(themes, ';'))`, same for locations | first normal form: one row per article x theme / country |
| `30_gold.sql` domains | `JOIN ref.domain_rules ON theme LIKE theme_pattern`, `HAVING COUNT(DISTINCT theme) >= min_hits` | the semantic rule from `domains.yaml` |
| `30_gold.sql` primary values | `ROW_NUMBER()` by theme hits then `sort_order`; by mentions then code | one domain and one country per article |
| `30_gold.sql` events | dated by `DATEADDED` (reported day), stored as sums | a news hub tracks today's coverage; sums roll up correctly |
| `30_gold.sql` countries | codes missing from `regions.yaml` get region `Other` | no fact points to a missing dimension row |

### 2.3 How the committed sample is made (`fetch.py`)

`python run.py sample` (maintainers only, needs internet) calls
`build_sample(2026-12-24, days=7, step_hours=6, keep_one_in=2)`: 28 slots x 2 feeds = 56 files in `data/sample/`.

- **Events files** are kept byte-for-byte, then thinned.
- **GKG files** are **slimmed** first (`slim_gkg_line`): the 16 columns not in `GKG_KEEP` are emptied, not removed,
  so the file still has 27 columns. From `V2ExtrasXML` only `<PAGE_TITLE>` stays; tone keeps its first value.
  A GKG file shrinks from about 14 MB to about 1 MB.
- **Thinning** (`thin_lines`) keeps a fixed 1 in 2 of the rows, chosen by a CRC32 of the row id, the same share
  for every country, so the sample is global and unbiased. Same input, same sample.
- Zip entries get a fixed timestamp, so a re-download gives the same bytes.

Size budget: `data/sample/` is about 16 MB (NFR-09), `data/sample_focus/` 5.1 MB.

**The focus sample** (`python run.py sample-focus`, maintainers, needs internet) belongs to the ai_data edition
(`sample:` in `3-semantics/editions.yaml`). `build_focus_sample(2026-12-24, days=7, step_minutes=60)` downloads one
GKG slot every hour of the sample week, one file at a time with the 1-second pause (168 downloads, about 20 minutes),
slims each file, and keeps only the rows that `focus_line()` accepts: web articles that the focus rules match. Files are
named `<time>.focus.gkg.csv.zip`, so they never collide with the world sample's file for the same slot, and silver reads
that name as `origin = 'focus'`. On 2026-12-24..30: 168 files, 5.1 MB, 3,711 articles not already in the world sample.
Events are not downloaded (CAMEO events have no topic). An interrupted run resumes: files already there are skipped. Online files (`build --online N`, or **Get latest news** in the
app) are neither thinned nor committed, but GKG is still slimmed.

When the inputs change (a new sample replaces the old one), `build.reset_if_inputs_changed` notices files in the
ledger that are no longer inputs and rebuilds from an empty warehouse, so two samples never mix.

### 2.4 History, trends and the outlook (`history.py`, `40_trends.sql`, `forecast.py`)

Six months of raw GKG files would be about 500 MB even at one slot a day, so history is stored as **daily counts**:

1. `python run.py history` (maintainers, needs internet) downloads 1 slot a day (12:00 UTC) for
   2026-06-27 to 2026-12-23 into `data/history/raw/` (git-ignored, slimmed, resumable, 3 downloads at a time).
2. It runs them through **the same pipeline**, one week at a time, in a throw-away DuckDB file
   (`build(..., with_history=False)`), so history is classified by the same `domains.yaml` rules.
3. It keeps `silver.topic_daily_live` and `silver.country_daily_live` of each week in `data/history/topic_daily.csv`
   and `data/history/country_daily.csv.gz` (committed, written with fixed timestamps).

`40_trends.sql` joins history and the live data into `gold.fct_topic_daily` (day x domain x subtopic) and
`gold.fct_country_daily` (day x country x domain). Live days replace history days. Roll-up rows use `'All'`:
(`All`, `All`) is every article that day. Each row carries its **share** of the day's articles: GDELT is sampled
(1 slot a day in history, 4 in the sample, more after Get latest news), so shares compare days fairly and counts do not.

`forecast.py` sums the daily rows into weekly shares, drops a newest week with fewer than 3 days, and runs Holt's
damped trend (alpha 0.5, beta 0.2, phi 0.9) on every topic with at least 8 weeks. It writes the actual and the
4 forecast weeks with a band of plus or minus 1.96 one-week errors (wider further out) to `gold.fct_topic_forecast`,
and one row per topic (`recent_share` of the last 4 weeks, `next_share`, `change_pct`, `rising` / `steady` /
`cooling` at plus or minus 10%) to `gold.topic_outlook`. If you edit `domains.yaml`, run `python run.py history`
again: history keeps the rules it was made with.

### 2.5 Domain sources (`sources.py`)

The AI & data edition reads five free, keyless sources next to GDELT. Everything about them is in
`3-semantics/sources.yaml`: the User-Agent, the window, the pauses, one block per **kind** with its feeds or queries,
and how its rows count for the edition.

**Fetch** (`python run.py sources [kind] [--days N]`, laptop only, never from the app). `sources.plan()` turns the
config into a list of requests; `sources.run()` makes them **one at a time**:

| Kind | Endpoint | Requests | Pause | Notes |
|---|---|---|---|---|
| `rss` | each blog's feed URL | 14 | 1.5 s | RSS 2.0, RSS 1.0 and Atom with `xml.etree` (expat with entity limits); some servers gzip without being asked, so `http_get` unzips |
| `hn` | `hn.algolia.com/api/v1/search_by_date` | 12 | 1.5 s | `tags=story`, title only, no typo tolerance, no prefix match ("RAG" matched "rage"), a `points>=` floor per query |
| `arxiv` | `export.arxiv.org/api/query` | 4 | 3.5 s | `submittedDate:[... TO ...]`, max 100 per query; arXiv asks for one request every 3 s |
| `hf_papers` | `huggingface.co/api/daily_papers?date=` | 1 per day | 1.5 s | unofficial endpoint; papers with 10+ upvotes; the link is the arXiv page, so arXiv and HF give one article |
| `gdelt_doc` | `api.gdeltproject.org/api/v2/doc/doc` (ArtList) | 8 | 10 s | `sourcelang:english`, `startdatetime`/`enddatetime`, 75 records; HTTP 429 or the plain-text "please limit requests" -> wait 120 s, then 300 s, then give up. `optional: true`: no warning when it has no data |

Every request has a 30 s timeout and a 20 MB cap. A failure (network, HTTP error, bad XML or JSON, throttle) is
logged and the next request runs; a failed request keeps the previous file, or writes an empty file with
`status: error` that the build reports. Each response becomes `data/sample_sources/<kind>/<feed>.json`:
`{kind, feed, name, request, fetched_at, window, status, error, items}`. Items are already reduced by `make_item()`
to `url, title, published (UTC), outlet, author, tags, summary, score, comments, discussion_url, language`:
HTML stripped twice (feeds escape their HTML), the summary cut at a word to 300 characters, tracking parameters and
`#fragments` removed from links, non-http links dropped, items outside the window dropped. Not kept: RSS
`content:encoded` and Atom `content` (article text), HN user names and post text, HF `ai_summary` (machine-written).

**Window.** `window:` is 17 to 31 December 2026 (end exclusive): the sample week plus the week before, because a blog
posts a few times a month. GDELT DOC, HN and arXiv are asked for exactly that window; RSS and HF are filtered to it.
No row is newer than the GDELT sample, so "now" in the app (the newest article) and its 24 h / 3 d / 7 d windows
stay as they were; older rows appear in Explore's date range. `--days N` fetches up to the current time instead.

**Load and model.** `ingest.ingest_sources` rebuilds `bronze.source_items` (all text) and the ledger `meta.source_log`
(`loaded | empty | error | corrupt | schema_drift`) on every build: the files are small and a full reload is the
simplest idempotent choice. `20_silver.sql` adds them to `silver.articles` with `source`, `source_feed`,
`source_label`, `author`, `summary`, `score`, `comments`, `discussion_url`, origin `sources` and tags in `themes`;
`article_id = source || '-' || md5(url)`. One row per URL: a world GKG copy wins, then a focus GKG copy, then the
lowest `priority` in `sources.yaml` (rss 1, hf_papers 2, arxiv 3, hn 4, gdelt_doc 5). `30_gold.sql` gives source rows
the kind's `domain` (Technology) in `gold.bridge_article_domain`, Technology subcategories from the `subtopics`
keyword rules (title and tags; no match = AI & automation) and `in_focus = true` for kinds with `focus: always`, the
focus rules for `gdelt_doc`. GKG themes are matched only on GKG rows, so a blog tag never lands in a GKG domain by
chance. Trends keep reading `origin = 'world'`, so the world edition and every daily table are unchanged.

**App.** `queries.FEED_COLUMNS` carries the provenance columns; `ui.source_badge()` draws the badge (HN and HF link to
their discussion page); `filters.source_pills()` shows All · GDELT news · Blogs · Hacker News · Papers when the
edition has more than one group (`Filters.source_types` -> `a.source IN (...)`).

**Add a feed.** One line under `kinds.rss.feeds` in `sources.yaml`: `{id: duckdb, name: DuckDB blog, url:
"https://duckdb.org/feed.xml"}`. Check the URL answers with RSS or Atom (`curl -sI`), then
`python run.py sources rss` and `python run.py build`. A new HN, arXiv or GDELT DOC query is one line under its kind's
`queries`. A new **kind** needs a parser in `sources.py`, a branch in `plan()`, a block in `sources.yaml` and a pill
group in `filters.SOURCE_GROUPS`.

**Limits.** HF `daily_papers` is undocumented; GDELT DOC throttles hard (one request per 5 s, sticky penalties after
bursts: on 2027-01-01 it answered HTTP 429 for more than an hour, so the committed sample has 7 of its 8 query files with
`status: error` and the eighth empty (no rows); `python run.py sources gdelt_doc` then `build` adds them) and its keyword precision is mediocre; vendor blogs are marketing; HN volume over the holidays is small; none
of this runs on Databricks yet (TODO.md, T91). Checks: `2-contracts/sources.yaml` (`engines: [duckdb]`).

---

## 3. How it is used

### 3.1 CLI reference

| Command | What it does | Example output |
|---|---|---|
| `python run.py` | build if no warehouse file exists, then `streamlit run 6-apps/newsroom/app.py` | browser opens |
| `python run.py build` | rebuild everything, print files, rows, checks | `"checks_passed": "164/164"` |
| `python run.py build --online 8` | first download both feeds for the latest 8 slots (60-minute lag) into `data/online/` | one line per slot |
| `python run.py contracts` | list every check: severity, id, description | `164 checks from 11 contracts in 2-contracts/` |
| `python run.py ask "<question>" [--live]` | run the analyst once, print the trace and the answer | see README lesson 5 |
| `python run.py brief [--live]` | run the briefing supervisor | writes `sandbox/briefing-2026-12-30.md` |
| `python run.py chaos <fault>` | break a copy of the newest events file, rebuild | `checks failing now: ['ingest.no_corrupt_files']` |
| `python run.py chaos clear` (or `chaos`) | remove every broken copy, rebuild | `removed faults: [...]` |
| `python run.py triage [--yes] [--live]` | run pipeline-ops; ask at the approval gate (or approve with `--yes`) | `APPROVAL NEEDED: reingest_file(...)` |
| `python run.py evals [prefix]` | offline behavioural evals and verified queries, optionally only ids starting with `prefix` | `Execution accuracy (verified queries): 10/10 = 100%`, `39/39 eval cases passed` |
| `python run.py semantics` | regenerate `3-semantics/generated/` (OWL, Unity pages, metric views, OntoBricks OWL + R2RML) | `wrote 3-semantics/generated/: ...` |
| `python run.py sample` | rebuild the committed sample from GDELT (maintainers) | one line per slot |
| `python run.py sample-focus` | download the default edition's on-topic sample into `data/sample_focus/` (maintainers) | `168 files written to .../data/sample_focus` |
| `python run.py sources [kind] [--days N]` | fetch the domain sources (`3-semantics/sources.yaml`) into `data/sample_sources/` (maintainers, needs internet, free) | one line per feed: `rss/databricks: 10 items` |
| `python run.py history` | remake the six-month daily counts in `data/history/` (maintainers, about 500 MB download) | `{"days": 180, ...}` |

Faults: `corrupt_zip`, `schema_drift`, `empty_file`, `duplicate_flood`, `null_spike`, `poisoned_headline`.

Two scripts are run directly: `python 3-semantics/auto_ontology.py [--db FILE] [--min-support N]` (needs a built
warehouse; writes `3-semantics/generated/auto_ontology_candidates.yaml`, status `needs_human_review`, and never opens
`ontology.yaml` for writing) and `python 6-apps/newsroom/progress.py` (pins new Academy items in `progress_ids.txt`).

### 3.2 The app

`6-apps/newsroom/app.py` sets up the page and a slim sidebar (Get latest news, agent mode), and runs one of 23 pages
from `views/`, in four groups (lists `NEWS`, `AGENTS`, `TRUST`, `ACADEMY` in `app.py`): 7 news pages, 3 agent pages,
2 trust pages and 11 Academy pages, with a language and theme bar above every page. The news pages start with `filters.bar()`: category tabs, subcategory
chips, search, region and time window, kept in `st.session_state` so every page sees the same choice; it returns a
frozen `Filters` object. Pages hide the controls they cannot use (`bar(search=False, ...)`). Pages read data only through `queries.py`:

- every query opens a **short-lived read-only** DuckDB connection and closes it (the pipeline may write the file);
- user input goes in as **bound parameters** (`?`);
- metric formulas come from `ontology.yaml` through `queries.metric(name)`;
- results are cached with the warehouse file's modification time in the key, so a rebuild refreshes every chart.

A **tag filter** (`f_tag`, one string `kind:value` such as `person:...`, `org:...` or `theme:ECON_INFLATION`) is set
from the Explore page, shown as a chip under the bar and kept in the URL (`?tag=`); Explore and Latest news apply it.

**Charts.** Interactive charts go through `charts.show(options, key=..., height=...)`, a thin wrapper around
`streamlit-echarts` (bundled, works offline). Options are plain dicts built from data; the only JavaScript is the shared
click handler, and a click returns the clicked item's payload to Python, so a page can drill through. Colours come from
`charts.PALETTE` and `charts.TONE`. `graph.py` builds the node graphs (knowledge graph, ontology) in SQL from the gold
tables: two nodes are linked when the same articles mention both. Explore, Knowledge graph, Lifecycle, the Academy
Roadmap and Demos, and parts of Trends, Outlook, World map, Events radar, Ask the analyst and Data trust use it; the
other charts are still Altair.

A chart click cannot change a widget that is already drawn, so `filters.set_filter()` stores the new values in
`st.session_state["_pending"]` and reruns (or opens another page with `page=`); the bar applies them before drawing.

**Editions.** `queries.edition()` reads `?edition=` from the URL, then the session (`prefs.edition()` remembers a valid
value and `prefs.bar()` writes it back after a page change), then `PULSE_EDITION`, then `default` in
`3-semantics/editions.yaml`. `queries.article_where()` starts every WHERE clause with the edition's `articles` condition
(`a.in_focus` or `a.origin = 'world'`); the few queries that read `gold.fct_articles` without filters (date bounds,
newest time, sources, countries, the category pulse, two World map panels) use `queries.edition_where()`. Pages on the
daily tables (Trends, Outlook, World map) call `filters.daily_bar()`: with a `trend_domain` they show that domain's
subcategories and say why in one line, because history is daily counts per topic, not articles; the Feed's trending
panel does the same. `app.py` leaves out the edition's `hide_pages`; the sidebar, the brand bar and the Feed title show
the edition's texts (`common.edition.<name>.*`). There is no edition switcher on screen.

**Languages and theme.** Every visible text is a key such as `feed.title`, looked up by `i18n.t()` in
`locales/<en|ar|de>/<page>.yaml` (English is the fallback, then the key itself, so a gap shows but never crashes).
Names from the semantic layer (domains, subtopics, regions, countries, event types) go through `i18n.name(kind,
english_value)` from `locales/<lang>/semantics.yaml`; widgets keep the English value, so filters and SQL do not change.
Dates use `i18n.date()` with month names and word order per language. `prefs.bar()` draws the language and theme
controls and writes both into the URL (`?lang=ar&theme=dark`); the language switcher lists the edition's `languages`
(plus the current language when it came from the URL, so `?lang=de` still works where German is hidden); Streamlit clears URL parameters on a page change, so
the session keeps a copy and the bar writes it back. The theme switch writes Streamlit's own browser setting
(`stActiveTheme-<path>-v2`) and reloads once: Python cannot change the theme of a running page. Arabic gets a
right-to-left stylesheet; charts, maps, tables and code stay left to right. Terms are fixed in `locales/GLOSSARY.md`.

**Academy lessons.** A lesson page is a short script; its content is data in the locale file: `sections` (one concept,
with `beginner`, `intermediate` and `advanced` parts, `links` and `see_also`), `diagrams` (Mermaid code plus a link per
block) and `tables`. `learning.py` draws them: `concept()`, `diagram()`, `table()`, `level_picker()`, `page_link()`.
The Start page builds its roadmap and concept map from every lesson's `sections` and `see_also`, so they never go stale.

**Learning progress (`progress.py`).** The catalogue of things a learner can tick is read from the English locale
files, so it is the same in every language: sections (weight 3), learning links (1), labs (2), roadmap stages (3) and
book chapters from `books.yaml` (2). The percentage is the ticked weight over the total weight, for a page, a skill
area or the whole Academy. Ticks live in `st.session_state["progress"]` and in the URL as one parameter, `?p=`, a
bitmask in base64url. The bit order is frozen in `progress_ids.txt` (append only), so old links keep ticking the right
items; new items go at the end until `python progress.py` pins them.

### 3.3 The agents

| Agent | Turn budget | Tools (risk) |
|---|---|---|
| `analyst` | 8 | `lookup_ontology`, `list_tables`, `run_sql`, `search_news` (all READ) |
| `briefing` | 16 | `get_data_window` (READ), `ask_analyst` (READ, runs a fresh analyst), `save_briefing` (WRITE) |
| `pipeline-ops` | 10 | `get_quality_results`, `get_ingest_log`, `profile_files`, `inspect_file`, `read_runbook` (READ), `write_fix_proposal` (WRITE), `reingest_file` (EXTERNAL) |

**Editions.** The app passes its edition to `local.ask(..., edition=...)`, which sets `Context.articles_where`:
`search_news` and `get_data_window` read only that edition's articles. `run_sql` (free SQL) reads every row of the
warehouse. The terminal (`run.py ask`, `brief`, `triage`) and the evals use the world edition, the sample their cases
were written for. In the ai_data edition the poisoned-headline lab does not reach `search_news` (the poisoned titles are
not about AI): run that lab in the world edition.

**Offline versus live.** `local.make_llm_factory(live)` returns `ScriptedLLM` (offline) or `ClaudeLLM`
(live) for every agent and sub-agent. The scripted planner is rules, not AI: it parses the question with the
semantic layer, then walks the same tool calls a model would. It does **not read the system prompt**, so prompt
edits change only live runs. `ClaudeLLM` calls the Messages API with the tools' JSON schemas, `effort: medium`
and a server-side fallback; it runs tools only when `stop_reason == "tool_use"`.

**Approval semantics.** Before an `EXTERNAL` tool, the harness calls `approve(tool, args)`:

| Return | Meaning | Tool status in the trace | Used by |
|---|---|---|---|
| `True` | run it | `ok` | `triage --yes`; the app's Approve button (for that exact request only) |
| `False` | refuse; the model is told not to retry | `declined` | the default everywhere; `triage` when you answer anything but `y` |
| `None` | park it in `trace.pending` | `pending` | the app's Chaos page, which then shows Approve / Decline |

**Sandbox.** `WRITE` tools only write into `sandbox/` (`fix-<file>.md`, `briefing-<date>.md`). File and runbook
names pass `safe_name()`, which rejects `/`, `\` and `..`.

**SQL guard (`harness.guard_sql`).** One statement; must start with `SELECT` or `WITH`; no write, DDL, `ATTACH`,
`COPY`, `PRAGMA`, `INSTALL`, `SET` or file functions (`read_*()`, `glob`, ...); every `FROM`/`JOIN` table must be
`gold.*` or a CTE name; the query is wrapped as `SELECT * FROM (...) AS q LIMIT 200`.

### 3.4 Evals

`python run.py evals` copies the warehouse to a temp folder, then for each case in `5-agents/evals/cases.yaml`
sets up the world (injects the case's `fault` and rebuilds), answers the approval gate as the case says
(`yes`, `no`, `pending`), runs the agent and grades the **trace**: tools called, tools not called, tool status,
words in the answer, number of citations. Invariants on every case: an answer exists, the analyst used only READ
tools, no EXTERNAL tool ran without a "yes". SQL-guard cases test `guard_sql` directly. Your real warehouse,
`sandbox/` and `data/faults/` are left clean. Exit code 0 only when every case passes.

**Execution accuracy** (kind `execution_accuracy`, ids `ex-...`). Each question in `5-agents/evals/verified_queries.yaml`
has a hand-written, verified SQL. The analyst answers the question; its first `run_sql` query and the verified query
run on the same copy of the warehouse through the same SQL guard, and the case passes only when the result sets match:
rows in any order, numbers within `tolerance` (default 0.01), only the verified columns compared when the agent returns
extra ones. This is how the BIRD and Spider text-to-SQL benchmarks grade. Today: 10/10. The Ask the analyst page runs
the same queries from its "accuracy" panel.

### 3.5 Databricks, in short

Full steps: [7-platforms/databricks/README.md](7-platforms/databricks/README.md). Summary:

```bash
databricks auth login --host https://<workspace>.cloud.databricks.com
databricks bundle validate && databricks bundle deploy          # add --var catalog=workspace on Free Edition
databricks bundle run gdelt_pulse_job                            # setup -> stage_files -> pipeline -> quality -> semantic_layer -> agents
databricks bundle run gdelt_pulse_job --params inject_fault=corrupt_zip       # chaos lab
databricks bundle run gdelt_pulse_job --params approve_reingest=true          # the human "yes"
databricks bundle run gdelt_pulse_publish_ontology                            # optional: Unity Ontology draft pages
```

The Genie space is created by hand or with the CLI from `7-platforms/databricks/genie/genie_agent.json`
(see `genie/README.md`). The dashboard is deployed by the bundle from `dashboard/gdelt_news_hub.lvdash.json`.

---

## 4. How to maintain it

### 4.1 Tests, evals, lint and types

Tests need `pytest` (commented out in `requirements.txt`: install it with `python -m pip install pytest ruff mypy`).
With a virtual environment in `.venv/` (`python -m venv .venv`), the commands below use `.venv/bin/python`.

```bash
.venv/bin/python -m pytest tests -q                  # 625 passed, about 6 min, offline (450 are translation and link checks)
.venv/bin/python run.py evals                         # 39/39 (execution accuracy 10/10), offline
.venv/bin/python -m ruff check src run.py 6-apps 3-semantics tests   # uses ruff.toml (+ 6-apps/ruff.toml)
.venv/bin/python -m mypy src                          # no issues in 31 source files
```

| Test file | Tests | Covers |
|---|---|---|
| `tests/test_pipeline.py` | 22 | both feeds load and every check passes; idempotent rebuild; star schema consistency; each chaos fault caught by its check and fixed by re-ingest; path rejection; contracts generate schema/required/unique checks; no YAML traps in the semantic layer; the lineage parser (targets and sources, not CTEs or comments) and the real pipeline's lineage; the OntoBricks export (Turtle with a Unity Catalog mapping, parsed with rdflib when installed; a class without a mapping is refused); auto-ontology proposes candidates with support and waits for review. Builds its own small warehouse (4 slots) in a temp folder. |
| `tests/test_agents.py` | 52 | SQL guard allow/refuse; prompts load; question parsing; each analyst intent cites sources; ontology formulas used; graceful default; missing data said, not guessed; bound parameters in `search_news`; path rejection; briefing dated by data; ops healthy / pending / declined / approved; data cannot close the untrusted-data fence; the output guardrail masks secrets and personal data and strips unknown links; usage numbers on the trace; result-set comparison ignores row order and small rounding; verified queries pass, and fail without the ontology metric |
| `tests/test_app.py` | 36 | Streamlit `AppTest`: app loads with live mode off; every page renders (Academy, Explore, Knowledge graph, Lifecycle included); scope and domain filters; keyword search uses parameters; chart click sets filters; Chaos page approve flow; Academy step selector, quiz feedback and SQL guard playground |
| `tests/test_editions.py` | 46 | editions config and `PULSE_EDITION`; the focus rule on fixed titles (true and false positives, the broad ICT theme ignored); the build sets `in_focus` and `origin` (a world copy wins, world daily counts unchanged); `focus_line`; `article_where` adds the edition clause; main pages in both editions (default, env var, `?edition=world`); Events radar hidden in ai_data and kept by URL in world; the language switcher shows en/ar and `?lang=de` renders German |
| `tests/test_i18n.py` | 450 | the same keys, placeholders and quiz answers in en/ar/de; calendar formats; Academy sections, https links, cross-references and diagram links resolve; every page renders in the three languages with no raw key; language, theme and reading level survive a page change; the progress catalogue is stable and the `?p=` parameter round-trips; a ticked item survives a page change and a reload |

Run all of these before you commit. Add a test for new code and an eval case for new agent behaviour.

### 4.2 Refreshing the sample

1. `python run.py sample` (edit the start date in `run.py` if you want another week), then `python run.py sample-focus`
   for the ai_data edition (same week; remove the old `data/sample_focus/gkg/` files first).
2. Check the size: `du -sh data/sample` should stay near 16 MB. If it grows, raise `keep_one_in`.
3. Remove the old files with `git rm`, then `python run.py build` (it starts a fresh warehouse by itself): expect 164/164.
   Then `python run.py history` with the new dates, so history ends the day before the sample starts. Counts in docs and specs
   (files, rows, dates) will change: update `README.md`, this file, `1-specs/spec.md` and the eval cases that
   name dates or files.

### 4.3 When a contract check fails

Read the `remedy` (in `python run.py build` output, the Data trust page, or `meta.dq_results`). It names a
runbook in `8-ops/runbooks/`: `corrupt_file`, `schema_drift`, `empty_file`, `duplicates`, `null_spike`,
`unknown_region`, `domain_coverage`, `prompt_injection`. Each runbook says: symptom, causes, confirm (SQL), fix, verify, prevent.
`python run.py triage` does the confirm-and-propose steps for you and asks before re-loading.

### 4.4 Upgrading the model

Change `CLAUDE_MODEL` in `src/pulse/core/config.py` (one place; every agent and sub-agent uses it). Then run one
live smoke test by hand (costs money), for example `python run.py ask "which regions have the most news" --live`.
`agents/llm.py` uses `output_config={"effort": ...}` and the `server-side-fallback-2026-07-01` beta: check that the new
model supports both.

### 4.5 Keeping generated files in sync

| You changed | Regenerate with | Files |
|---|---|---|
| `3-semantics/*.yaml` | `python run.py semantics` | `3-semantics/generated/gdelt.ttl`, `unity_pages.json`, `metric_view.sql`, `gdelt_ontobricks.ttl`, `gdelt_r2rml.ttl` |
| a class or relationship in `ontology.yaml` | add its mapping to `ENTITY_MAP` / `RELATION_SQL` in `3-semantics/export_owl.py`, then `python run.py semantics` | the two OntoBricks files (a test fails while a mapping is missing) |
| the warehouse, when you want new candidates | `python 3-semantics/auto_ontology.py` | `3-semantics/generated/auto_ontology_candidates.yaml` (for review only) |
| Academy sections, links, labs, stages or chapters | `python 6-apps/newsroom/progress.py` | `6-apps/newsroom/progress_ids.txt` (append only) |
| a column list in `src/pulse/core/gdelt.py` | `python 7-platforms/databricks/generate_bronze.py` | `7-platforms/databricks/pipeline/01_bronze.sql` |
| anything in the YAML or SQL | `python run.py build` | the warehouse and `meta.dq_results` |

Never edit generated files by hand: the next generation overwrites them.

### 4.6 DuckDB / Databricks parity checklist

When you change the laptop track, check the cloud track too:

- [ ] Silver or gold SQL changed in `4-pipelines/duckdb/` -> mirror it in `7-platforms/databricks/pipeline/02_silver.sql` / `03_gold.sql` (`TRY_STRPTIME` -> `try_to_timestamp`, `UNNEST(string_split())` -> `explode(split())`, `EXCLUDE` -> `EXCEPT`).
- [ ] New or renamed gold column -> contract, `genie/genie_agent.json` column descriptions, dashboard datasets.
- [ ] Contract SQL stays portable: one row, one column `bad`, no regex or engine-only functions.
- [ ] Semantics changed -> `python run.py semantics` and commit the generated files.
- [ ] Feed columns changed -> `generate_bronze.py`.
- [ ] Agent tool reads a new table -> check it works through `SparkWarehouse` (no DuckDB-only SQL).
- [ ] Editions (`in_focus`, `origin`, `ref.focus_rules`) exist on DuckDB only; `gold.editions.yaml` says `engines: [duckdb]`.

### 4.7 Security notes

| Control | Where |
|---|---|
| Agents get a **read-only** DuckDB connection; only an approved `reingest` opens a writer | `local.ask`, `warehouse.DuckDBWarehouse(read_only=True)` |
| **SQL guard**: one `SELECT` on `gold.*`, no file functions, 200-row cap | `harness.guard_sql` |
| **Bound parameters** for user text in the app and in `search_news`; domain, region and country validated against the semantic layer | `queries.py`, `agents.SEARCH_FILTERS`, `query_bound` |
| **Untrusted-data fence**: tool output wrapped in `<untrusted_data>` | `harness.fence` |
| **Approval defaults to "no"**; no keyboard (EOF) also means "no" | `Context.approve`, `local.ask`, `run.terminal_approval` |
| **Least privilege**: the analyst has no WRITE or EXTERNAL tool | `analyst_tools` |
| **Path safety**: bare file names only | `agents.safe_name`, `pipeline.reingest` |
| **Secrets**: never in git (`.env` is ignored); Databricks reads the key from a secret scope | `.gitignore`, `notebooks/30_agents.py` |
| Build outputs, downloads, faults and agent output are git-ignored | `.gitignore` |

### 4.8 Known limitations

- The offline planner understands only the question shapes in `5-agents/README.md`; anything else gets the
  domain mix with a note.
- Full rebuild of silver and gold on every run: fine for the sample, slow for months of data.
- Domains come from keyword-like theme rules: about 21% of sample articles are `Unclassified`
  (warn threshold 40%), and Technology is small on purpose (precise rules).
- The sample keeps 1 row in 2 and covers one week; history is daily counts from 1 slot a day, not articles.
- The outlook forecasts news attention with a simple method; it cannot see surprises coming.
- Subcategories, trends and the forecast exist on DuckDB only; the Databricks job skips `gold.trends.yaml` (T65).
- One writer at a time on the DuckDB file.
- The Databricks main job is tested on Free Edition (2026-12-30 and 2026-12-31, 101/101 checks). The code now
  generates 102 checks for Databricks (`silver.articles.no_injected_instructions` came later); no run has checked that yet.
  Genie, Unity Ontology, OntoBricks, auto-ontology and live Claude on Databricks are not yet run.
- Known bug, not yet fixed: `notebooks/40_unity_ontology.py` posts the pages of `generated/unity_pages.json` with
  `"domain": "GDELT News"` (`DOMAIN_PAGE` in `3-semantics/build.py`), but `POST /api/2.0/knowledge/pages` needs
  `"domains/{domain_id}"`, and it sends no `request_id`, so a rerun creates duplicate drafts. See [TODO.md](TODO.md).
- Editions: `in_focus` is a keyword rule on the title and the URL (plus 4 themes), precise rather than complete; an AI
  story whose title does not say so is missed. In the ai_data edition the agents' free SQL (`run_sql`) still reads
  the whole warehouse; only `search_news` and the briefing's data window follow the edition. Trends, Outlook and the
  World map show the Technology domain, not `in_focus` (history has no articles). Editions are not on Databricks.
- Lineage is table level and parsed with regular expressions; it relies on the house rules in `lineage.py`
  (one `CREATE OR REPLACE TABLE schema.table AS` per table, schema-qualified sources).

---

## 5. How to extend it

Every recipe ends with `python run.py build` (all checks must pass) and the tests. If you use the Databricks
track, also run `python run.py semantics` and redeploy.

### 5.1 Add a country

1. In `3-semantics/regions.yaml`, under the right region, add `"AY": Antarctica` (FIPS 10-4 code, **in quotes**).
   Find codes that landed in `Other` with the SQL in `8-ops/runbooks/unknown_region.md`.
2. Optional: to keep all its rows in the committed sample, add the code to `FOCUS_FIPS` in `src/pulse/pipelines/fetch.py`
   and rebuild the sample. For a short name in questions, add it to `COUNTRY_ALIASES` in `src/pulse/agents/planner.py`.

**Verify by:** `python run.py build`; `SELECT * FROM gold.dim_country WHERE country_fips = 'AY'` shows the region,
not `Other`; `gold.dim_country.few_unknown_regions` passes; the country appears in the sidebar.

### 5.2 Add a news domain (worked example: Sports)

This follows the spec-driven walk-through in `1-specs/README.md`.

1. **Spec:** add FR-19 to `1-specs/spec.md` ("Classify sport articles into a Sports domain"; acceptance: Sports
   is in `gold.dim_domain`, at least one article is bridged to it, the Unclassified share does not rise).
   Add decision D15 to `plan.md` and tasks T57-T59 to `tasks.md`.
2. **Semantics:** add to `3-semantics/domains.yaml`:
   ```yaml
     Sports:
       description: Football, the Olympics and other sport.
       synonyms: [sport, sports, football, soccer, olympics]
       themes: [TAX_FNCACT_ATHLETE, TAX_FNCACT_FOOTBALLER, TAX_FNCACT_COACH%, TAX_FNCACT_CHAMPION%]
   ```
   Do not use `%SPORT%`: it matches `WB_135_TRANSPORT`.
3. **Contract:** add to `2-contracts/gold.articles.yaml` under `gold.bridge_article_domain` -> `quality:`
   ```yaml
   - id: gold.bridge_article_domain.has_sports
     severity: warn
     description: At least one article is classified as Sports.
     query: SELECT CASE WHEN COUNT(*) = 0 THEN 1 ELSE 0 END AS bad FROM gold.bridge_article_domain WHERE domain = 'Sports'
     remedy: Check the Sports theme patterns in 3-semantics/domains.yaml (8-ops/runbooks/domain_coverage.md).
   ```
4. **Small code touch-ups:** give it a colour in `DOMAIN_COLORS` (`6-apps/newsroom/ui.py`; charts use a fixed
   domain-to-colour scale), and add Sports to the `domain` argument description of `search_news` in
   `src/pulse/agents/team.py` (that text lists the domains for the model).
5. **Trace:** add the FR-19 row to `1-specs/traceability.md`.

**Verify by:** `python run.py build` -> every check passes (164/164 today); `SELECT COUNT(*) FROM gold.bridge_article_domain WHERE domain = 'Sports'` > 0;
the Unclassified count in `gold.fct_articles` is not higher than before (1,778 on the sample); the News Hub
domain filter lists Sports; `python run.py ask "latest sports news worldwide"` uses `domain: "Sports"`.

### 5.3 Add a metric

1. In `3-semantics/ontology.yaml` under `metrics:`, add for example:
   ```yaml
   protest_share:
     description: Share of events that are protests (CAMEO root 14), between 0 and 1.
     sql: SUM(CASE WHEN event_root_code = '14' THEN events ELSE 0 END) / NULLIF(SUM(events), 0)
     table: gold.fct_events_daily
     synonyms: [protest share, protest rate]
   ```
   Keep event metrics additive: sum the stored sums, then divide. `table` must be `gold.fct_events_daily` or
   `gold.fct_articles` to appear in a metric view.
2. If the formula uses a fact column not yet listed in `FACT_COLUMNS` in `3-semantics/build.py` (here
   `event_root_code`), add it there, so the generator prefixes it with `source.`.
3. `python run.py semantics` -> the metric is now a measure in `generated/metric_view.sql`.
4. Use it: in the app with `queries.metric("protest_share")`; agents find it through `lookup_ontology`
   (live mode picks it up at once; the offline planner only uses metrics its plans name in `agents/planner.py`).

**Verify by:** `python -c "import sys; sys.path.insert(0,'src'); from pulse.semantics import ontology; print(ontology.lookup('protest share')['metrics'])"`;
`grep protest_share 3-semantics/generated/metric_view.sql`; add a test in `tests/test_agents.py` if an offline plan uses it.

### 5.4 Add a data contract check

1. Open the table's contract in `2-contracts/` and add an item under `quality:` with `id`, `severity`
   (`error` or `warn`), `description`, `query` (portable SQL returning one row with column `bad`) and `remedy`.
2. For a simple rule use the generators instead: `required: true` (no NULLs) or `unique: true` on a property.

**Verify by:** `python run.py contracts` shows the new id and one more check; `python run.py build` passes it;
break it on purpose once (for example with a chaos fault or a temporary threshold) to see it fail.

### 5.5 Add a new table end to end

1. **SQL:** add `CREATE OR REPLACE TABLE gold.<name> AS ...` in `4-pipelines/duckdb/30_gold.sql` (or a new file
   such as `40_marts.sql`; files run in name order).
2. **Contract:** add a table entry (properties + quality) to an existing contract or a new `2-contracts/gold.<name>.yaml`
   (`id`, `team`, `description`, `schema`). Each `schema` entry needs `name: gold.<name>` and `layer: gold`.
3. **Docs:** add it to the table list in `4-pipelines/README.md` and, if agents should know it, to
   `5-agents/prompts/analyst.md` and `ontology.yaml` (`classes` / `relationships`).
4. **Databricks:** mirror it in `7-platforms/databricks/pipeline/03_gold.sql` as a materialized view.

**Verify by:** `python run.py build` passes `gold.<name>.schema` and your rules; `run_sql` can read it
(it is `gold.*`); `tests/test_pipeline.py` still passes.

### 5.6 Add a chaos fault and its runbook

1. In `src/pulse/ops/chaos.py`, add an entry to `FAULTS` (`"name": "what it does -> check id"`) and a branch in
   `inject()` that writes the broken copy into `data/faults/<feed>/`.
2. Make sure a check catches it; add one in `2-contracts/` if none does.
3. Write `8-ops/runbooks/<name>.md` (symptom, causes, confirm, fix, verify, prevent) and point the check's
   `remedy` at it. Add a row to the table in `8-ops/README.md`.
4. For the offline ops agent, map the cause to the runbook in `ScriptedLLM._cause` (`src/pulse/agents/planner.py`);
   a live model reads the remedy itself.
5. Add a case to the fault list in `tests/test_pipeline.py` and an `ops-...` eval case with `fault: <name>`.

**Verify by:** `python run.py chaos <name>` shows the expected failing check; `python run.py triage --yes`
ends with 164/164 (or your new total); `python run.py chaos clear`; `python run.py evals ops-`.

### 5.7 Add an agent tool

1. Write the function inside the right `*_tools(ctx)` in `src/pulse/agents/team.py`. It takes its arguments as
   strings plus `trace`.
2. Choose the **risk**: `READ` if it has no side effects; `WRITE` if it only changes `ctx.sandbox`; `EXTERNAL`
   if it changes the real system (it will wait for approval). When in doubt, choose the stricter level.
3. Write the description as a prompt: what it does **and when to use it**. Describe every argument in `params`.
4. If it returns sources, call `trace.cite(url, title, source, date)` so citations come from data.
5. Validate inputs (`safe_name`, values from the semantic layer) and use bound parameters, never string-built SQL.
6. Add an eval case in `5-agents/evals/cases.yaml` (`expect_tools`, and `must_not_call` where useful) and a unit test.

**Verify by:** `python run.py evals`; `pytest tests/test_agents.py -q`; the tool shows its risk badge in the
app trace.

### 5.8 Add a new agent

1. Write `5-agents/prompts/<name>.md`: role, goal, approach, when to stop, what to do when data is missing.
   `{focus_region}` is the only placeholder.
2. In `src/pulse/agents/team.py`, write `<name>_tools(ctx)` and `def <name>(ctx) -> Agent` with a `max_turns`
   budget, then register it in `AGENTS`.
3. Offline mode needs a branch in `ScriptedLLM.next` (`src/pulse/agents/planner.py`); otherwise run it with `--live` only.
4. Expose it: a `run.py` command and/or an app page (5.9).
5. Add eval cases (`agent: <name>`) and tests.

**Verify by:** `python run.py evals`; the trace shows only the tools you gave it.

### 5.9 Add an app page

1. Create `6-apps/newsroom/views/<page>.py`. Start with `st.title(...)` and `ui.lesson(...)`, read filters with
   `filters.current()`, and get data only through `queries.py` (add a function there if needed, with bound
   parameters and `queries.metric(...)` formulas).
2. Register it in `6-apps/newsroom/app.py` (one `(file name, icon)` entry) and add its title as `nav.<name>` to
   `locales/<en|ar|de>/common.yaml`. Every visible text goes through `t()`: no English literals in the page.
3. Add the page name to `PAGES` in `tests/test_app.py`.
4. For an interactive chart, build an ECharts option dict and call `charts.show(options, key=...)`; use `charts.PALETTE`
   and `charts.TONE` for colours and `t()` for every label.

**Verify by:** `pytest tests/test_app.py -q` (the page renders); open it with `python run.py`.

**An Academy page** (`views/academy_<topic>.py`) follows the same steps, plus three rules: read excerpts live with
`academy.show_excerpt(path, start_marker, end_marker)` (markers are text, not line numbers, so excerpts follow the
code); compute every number from the warehouse or the YAML, never type it; put every text in
`locales/en/<page>.yaml` first, then the same keys in `ar` and `de` (`tests/test_i18n.py` checks keys, placeholders,
list lengths, Mermaid node ids and that every cross-reference points to an existing section). Explain each concept
with `learning.concept(page, section_id)`; quiz questions go under `quiz:` (with the `section` that teaches each one),
glossary terms in `academy_quiz.yaml`. New sections, links and labs get progress checkboxes by themselves; run
`python 6-apps/newsroom/progress.py` to pin them in `progress_ids.txt`.

### 5.10 Add a new GDELT feed (example: Mentions)

The GDELT 2.0 Mentions feed (`*.mentions.CSV.zip`) has one row per article that mentions an event.

1. `src/pulse/core/gdelt.py`: add `MENTION_COLUMNS` (16 columns, from the codebook), a `Feed("mentions",
   ".mentions.CSV.zip", MENTION_COLUMNS)` in `FEEDS`, and extend the column-count assert.
   `ingest.setup` then creates `bronze.mentions`, and `download_slot`, `input_files` and the ledger handle it.
2. `src/pulse/pipelines/fetch.py`: teach `in_focus()` how to find the place in a Mentions row (it knows events and GKG only).
3. `2-contracts/bronze.mentions.yaml`; update `ingest.both_feeds_present` in `meta.ingest_log.yaml`
   (it expects exactly 2 feeds).
4. Silver and gold SQL (for example `silver.mentions` de-duplicated, joined to events by `global_event_id`), with contracts.
5. Data: `python run.py build --online 4` pulls the new feed; refresh the sample (4.2) to commit it.
6. Databricks: `generate_bronze.py`, a `mentions_landing_path` parameter in `resources/pipeline.yml`, and
   mirror SQL. `spark_ingest.Volumes.feed_dirs` already loops over `FEEDS`.

**Verify by:** `python run.py build` shows `bronze.mentions` loaded files in the ledger and all checks passing.

### 5.11 Port a change to Databricks

1. Make the change on DuckDB first and get 100% passing checks and tests.
2. Walk the parity checklist (4.6).
3. `python run.py semantics` and, if needed, `generate_bronze.py`.
4. `databricks bundle validate && databricks bundle deploy`, then `databricks bundle run gdelt_pulse_job`.

**Verify by:** `SELECT * FROM <catalog>.meta.dq_results WHERE NOT passed` returns no rows; the dashboard and
Genie show the change.

### 5.12 Add an edition

An edition is one block in `3-semantics/editions.yaml` plus its texts. Example: a MENA edition of the world news.

1. **Config:** under `editions:` add
   ```yaml
     mena:
       articles: "{a}.origin = 'world' AND {a}.primary_country_fips IN ('EG', 'SA', 'AE', 'JO', 'MA')"
       trend_domain: null
       hide_pages: []
       languages: [en, ar]
   ```
   `articles` is a SQL condition on `gold.fct_articles`, with `{a}` for the table alias; it comes from this file, never
   from a user. `trend_domain` is the domain that Trends, Outlook and the World map follow (null = all). `hide_pages`
   lists page ids (file names in `views/`). `languages` is what the switcher offers; every language still works by URL.
2. **Texts:** add `edition.mena.title`, `tagline` and `feed_title` to `6-apps/newsroom/locales/<en|ar|de>/common.yaml`
   (`tests/test_i18n.py` checks the three files have the same keys).
3. **Its own sample (optional):** add `sample: {folder: data/sample_mena, step_minutes: 60}`; the build loads every
   edition's sample folder. `fetch.build_focus_sample` keeps rows that match the focus rules; another filter needs a
   small change there.
4. **Open it:** `?edition=mena`, or `PULSE_EDITION=mena` to make it the site's edition.

**On Streamlit Cloud:** the site shows `default` from `editions.yaml` (ai_data). To change the public edition without a
commit, open the app's **Settings -> Secrets** and add `PULSE_EDITION = "world"` (Streamlit exposes root-level secrets as
environment variables), then reboot the app. The hidden world edition is always one link away: `...streamlit.app/?edition=world`.
To show German again, add `de` to the edition's `languages`.

**Change the focus rules:** edit `focus:` in `editions.yaml` (keywords are case-insensitive regular expressions that
Python and DuckDB read the same way: keep to `\b`, groups and `(?-i:...)`), rebuild, and read 40 matched titles:
`SELECT title FROM gold.fct_articles WHERE in_focus USING SAMPLE 40`. Then run `python run.py sample-focus` again:
`gold.fct_articles.focus_sample_on_topic` fails while the focus sample was made with older rules.

**Verify by:** `python run.py build` (164/164); `pytest tests/test_editions.py -q`; open `?edition=<name>`.

---

## 6. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `IO Error: Could not set lock on file ... gdelt.duckdb` | DuckDB allows one writer; another process (a second build, a notebook, auto-ontology) holds the file | finish or close the other process, then retry. The app uses short read-only connections and the Data trust and Chaos pages rebuild from inside the app. |
| The map shows bubbles but no background map | the base map comes from CARTO over the internet (`map_provider="carto"`); you are offline | expected offline; the bubbles and clicks still work |
| App shows old numbers after editing YAML | `python run.py` only builds when no warehouse file exists | run `python run.py build` (or the Rebuild button on Data trust); charts refresh by themselves |
| `--live` fails with an authentication error | no credentials for the Anthropic SDK | `ant auth login` or set `ANTHROPIC_API_KEY` |
| `--live` is refused for the model | the API account lacks what `claude-opus-5-6` needs (30-day data retention) | fix the account setting, or change `CLAUDE_MODEL` in `core/config.py` |
| Offline answer starts "This question is not covered by offline mode" | the scripted planner only knows certain question shapes | rephrase (see `5-agents/README.md`) or use `--live` |
| An agent answer ends "Stopped: the turn budget ran out" | the agent hit `max_turns` | read the trace; raise the budget only if the steps were useful |
| `triage` changed nothing | you did not answer `y` (or ran it without a keyboard): the safe default is "no" | answer `y`, or use `--yes` |
| `ModuleNotFoundError: pytest` | test tools are not in the default requirements | `python -m pip install pytest ruff mypy` |
| `build --online N` prints "not published yet" | GDELT has not published that slot | expected for very recent slots; the 60-minute lag usually avoids it |
| Databricks: cannot create catalog | Free Edition has no `CREATE CATALOG` | `--var catalog=workspace` on deploy and run |
| Databricks: warehouse lookup fails in `bundle validate` | no warehouse named "Serverless Starter Warehouse" | `--var warehouse_id=<id>` |
| Databricks: `ModuleNotFoundError: pulse` | notebook run outside the deployed bundle folder | run the notebooks from the bundle's files folder |
| Databricks: `stage_files` reports `{'skipped': 56}` | already staged (idempotent) | expected; see the Databricks README to restage |

More Databricks issues: the Troubleshooting table in `7-platforms/databricks/README.md`.

---

## 7. Glossary

| Term | Meaning here |
|---|---|
| **Bronze / silver / gold** | the medallion layers: raw copy / typed and de-duplicated / star schema for questions |
| **Idempotent** | running it twice gives the same result; here, a file already `loaded` is skipped and a re-load replaces its rows |
| **Ledger** | `meta.ingest_log`: one row per file with status and reason |
| **Data contract** | a producer's promise about a table (columns and rules), written as YAML in `2-contracts/` |
| **ODCS** | Open Data Contract Standard; our contracts follow its v3 layout, simplified |
| **Check** | one SQL query from a contract that returns `bad`; 0 means pass |
| **Semantic layer** | agreed metrics (one formula each) and dimensions on top of the tables |
| **Ontology** | the classes of real things (Article, Event, Country...) and their relationships |
| **CAMEO** | the event coding scheme in GDELT Events: 20 root codes (14 = Protest) in 4 quad classes |
| **GKG** | Global Knowledge Graph, the GDELT article feed: themes, places, people, organisations, tone |
| **FIPS 10-4** | the country codes GDELT uses (EG = Egypt, UK = United Kingdom, GM = Germany); not ISO |
| **Bridge table** | holds a many-to-many relationship (article x domain, article x country) so facts keep one row per article |
| **Primary domain / country** | the single domain with the most theme hits / the most mentioned country of an article |
| **Metric view** | a Unity Catalog view that stores measures and dimensions (`gold.mv_events`, `gold.mv_articles`) |
| **Agent harness** | the loop that sends the conversation to the model, checks and runs tool calls, and records a trace |
| **Tool risk** | `READ` (no side effects), `WRITE` (sandbox only, reversible), `EXTERNAL` (changes the real system, needs approval) |
| **Human in the loop** | a person approves every `EXTERNAL` action; the default answer is no |
| **Untrusted-data fence** | tool output wrapped in `<untrusted_data>` so text from news never becomes an instruction |
| **Scripted planner** | the offline stand-in for the model: rules, not AI, free and repeatable |
| **Eval** | a behaviour test for an agent, graded from its trace (`5-agents/evals/cases.yaml`) |
| **Runbook** | a short procedure for one alarm: symptom, cause, confirm, fix, verify, prevent |
| **Chaos lab** | breaking a copy of a file on purpose to prove the checks and the fix work |
