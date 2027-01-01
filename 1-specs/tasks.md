# Tasks 001: GDELT Pulse, step by step

> Spec Kit step: `/speckit-tasks`. Input: [plan.md](plan.md).
>
> One task = one small, checkable step. Each names the requirement it serves (FR / NFR from
> [spec.md](spec.md)) and the file that implements it. `[x]` = exists in the repository today,
> `[ ]` = still open. A phase is an epic; it is done when all its tasks are ticked and its checks pass.

## Phase 0: Requirements

- [x] **T01** Write the constitution (10 principles). -> `1-specs/constitution.md`
- [x] **T02** Write the spec: problem, users, stories, FR/NFR with acceptance tests. -> `1-specs/spec.md`
- [x] **T03** Write the plan: architecture, decisions D1-D14, risks. -> `1-specs/plan.md`
- [x] **T04** Write this task list and the traceability matrix. -> `1-specs/tasks.md`, `1-specs/traceability.md`
- [x] **T05** Map the project to BMAD personas. -> `1-specs/bmad-mapping.md`

## Phase 1: Sources and bronze (ingest)

- [x] **T06** [FR-01] Describe both feeds: file suffix and all columns (61 events, 27 GKG). -> `src/pulse/core/gdelt.py`
- [x] **T07** [FR-01, NFR-09] Build the committed sample: 28 slots per feed, 1 row in 2 for every country (2026-12-24 to 2026-12-30). -> `src/pulse/pipelines/fetch.py` (`build_sample`), `data/sample/`
- [x] **T08** [FR-01] Pull the latest N 15-minute files on request, both feeds, whole world. -> `src/pulse/pipelines/fetch.py`, `run.py build --online N`
- [x] **T09** [FR-02] Create bronze tables: every raw column as text plus `_source_file`. -> `src/pulse/pipelines/ingest.py` (`setup`)
- [x] **T10** [FR-03, FR-04] Keep a ledger, skip loaded files, record bad files with a reason. -> `src/pulse/pipelines/ingest.py`, `meta.ingest_log`

## Phase 2: Data contracts

- [x] **T11** [FR-06] One ODCS-style contract per table (8 files). -> `2-contracts/*.yaml`
- [x] **T12** [FR-06, NFR-08] Generate checks from contracts (schema, required, unique, quality SQL). -> `src/pulse/contracts/quality.py`
- [x] **T13** [FR-06] Store results in `meta.dq_results`; list checks with `python run.py contracts`. -> `src/pulse/pipelines/build.py`, `run.py`
- [x] **T14** [FR-06] Explain contracts for students. -> `2-contracts/README.md`

## Phase 3: Semantic layer and ontology

- [x] **T15** [FR-08] Countries and world regions, FIPS codes in quotes (the Norway problem). -> `3-semantics/regions.yaml`
- [x] **T16** [FR-07] Seven news domains from GKG theme patterns, `min_hits` (the ICT theme bundle lesson). -> `3-semantics/domains.yaml`
- [x] **T17** [FR-09] Classes, relationships, CAMEO codes with synonyms, metrics with one formula, caveat. -> `3-semantics/ontology.yaml`
- [x] **T18** [FR-07, FR-08, FR-09] Load the YAML into `ref.*` tables; `lookup()` for agents. -> `src/pulse/semantics/ontology.py`, `src/pulse/pipelines/build.py`
- [x] **T19** [FR-17] Generate OWL, Unity Ontology pages and metric views. -> `3-semantics/build.py`, `3-semantics/generated/`
- [x] **T20** [FR-17] Make `build.py` write every output into `3-semantics/generated/` (done: TTL, Unity pages and both metric views). -> `3-semantics/build.py`
- [x] **T21** [FR-17] NVIDIA auto-ontology instructions and comparison script. -> `3-semantics/auto-ontology/`
- [ ] **T22** [FR-17] Run auto-ontology against a live stack and record the comparison. -> `3-semantics/auto-ontology/`
- [x] **T23** Explain the semantic layer for students. -> `3-semantics/README.md`

## Phase 4: Silver and gold (DuckDB)

- [x] **T24** [FR-02, FR-05] Silver events and articles: typing, `NULLIF`, `ROW_NUMBER` de-duplication, web news only. -> `4-pipelines/duckdb/20_silver.sql`
- [x] **T25** [FR-07, FR-08] Unnest themes and locations into `silver.article_themes`, `silver.article_countries`. -> `4-pipelines/duckdb/20_silver.sql`
- [x] **T26** [FR-07, FR-08, FR-11] Gold dims, bridges and facts (additive daily events, reported date). -> `4-pipelines/duckdb/30_gold.sql`
- [x] **T27** [FR-02, NFR-01, NFR-02] Orchestrate ingest -> ref -> SQL -> checks in one call. -> `src/pulse/pipelines/build.py`
- [x] **T28** Explain the medallion pipeline for students. -> `4-pipelines/README.md`

## Phase 5: Agents

- [x] **T29** [FR-13, NFR-04, NFR-05, NFR-06] Agent loop: risk-labelled tools, `guard_sql`, fenced results, approvals, turn budget. -> `src/pulse/agents/harness.py`
- [x] **T30** [FR-13] Analyst: ontology lookup, gold-only SQL, news search, citations. -> `src/pulse/agents/team.py`
- [x] **T31** [FR-14] Briefing supervisor: delegates to the analyst, saves to `sandbox/`. -> `src/pulse/agents/team.py`
- [x] **T32** [FR-15] Pipeline-ops: results, ledger, profile, inspect, runbook, proposal, re-ingest with approval. -> `src/pulse/agents/team.py`, `src/pulse/pipelines/build.py` (`reingest`)
- [x] **T33** [FR-13, NFR-03] Scripted offline planner; Claude with `--live`. -> `src/pulse/agents/planner.py`, `src/pulse/agents/llm.py`
- [x] **T34** [FR-13, FR-14, FR-15] System prompts as markdown, one per agent. -> `5-agents/prompts/`
- [x] **T35** [FR-13, FR-14, FR-15] Behavioural eval cases per agent (cites sources, refuses to write, waits for approval). -> `5-agents/evals/cases.yaml` (26 cases, `python run.py evals`)

## Phase 6: News Hub app

- [x] **T36** [FR-10] Sidebar filters: region, country, domain, dates, keyword, source, tone. -> `6-apps/newsroom/filters.py`
- [x] **T37** [FR-10] News Hub and Domain explorer pages. -> `6-apps/newsroom/views/news_hub.py`, `domain_explorer.py`
- [x] **T38** [FR-11] Events radar page. -> `6-apps/newsroom/views/events_radar.py`
- [x] **T39** [FR-12] Data trust page: contract results and ingest ledger. -> `6-apps/newsroom/views/data_trust.py`
- [x] **T40** [FR-13, FR-14, FR-15, FR-16] Agent pages and the chaos lab with an Approve button. -> `6-apps/newsroom/views/ask_analyst.py`, `daily_briefing.py`, `chaos_ops.py`
- [x] **T41** [FR-10, FR-15] UI tests with Streamlit AppTest (filters, keyword, approve flow). -> `tests/test_app.py`

## Phase 7: Operations

- [x] **T42** [FR-16] Chaos lab: six faults on a copy, `chaos clear`. -> `src/pulse/ops/chaos.py`
- [x] **T43** [FR-15, FR-16] One runbook per alarm, readable by people and by the ops agent. -> `8-ops/runbooks/`
- [x] **T44** [FR-16] Operations lesson: fault -> check -> runbook -> who acts. -> `8-ops/README.md`
- [x] **T45** [FR-03, FR-04, FR-05, FR-16] Unit tests for the pipeline: idempotent re-run, each fault caught by its check. -> `tests/test_pipeline.py`

## Phase 8: Databricks parity

- [x] **T46** [FR-18] Bundle, job and pipeline resources. -> `databricks.yml`, `7-platforms/databricks/resources/`
- [x] **T47** [FR-18] Notebooks: setup, stage files, quality, semantic layer, agents, Unity Ontology. -> `7-platforms/databricks/notebooks/`
- [x] **T48** [FR-18] Lakeflow pipeline for the Events feed with expectations. -> `7-platforms/databricks/pipeline/`
- [x] **T49** [FR-18, FR-07] Add the GKG feed to Lakeflow: `bronze.gkg`, `silver.articles`, bridges, `gold.fct_articles`. -> `7-platforms/databricks/pipeline/`
- [x] **T50** [FR-18] Genie space definition, instructions and example queries. -> `7-platforms/databricks/genie/`
- [x] **T51** [FR-18, FR-10] AI/BI dashboard with domain, region and country filters (exported definition, not only a README). -> `7-platforms/databricks/dashboard/`
- [x] **T52** [FR-18] Run the whole job on a live workspace and record the result (`meta.dq_results` all passing).
  Done 2026-12-30 on Free Edition: 101/101 checks, counts equal to DuckDB (see `7-platforms/databricks/README.md`).
- [ ] **T53** [FR-01, FR-18] Schedule the job every 15 minutes with `online_files` > 0. -> `7-platforms/databricks/resources/job.yml`

## Phase 9: Packaging

- [x] **T54** [NFR-01, NFR-03] Pinned minimum dependencies. -> `requirements.txt`
- [x] **T55** Keep build outputs, downloads, faults, agent output and secrets out of git. -> `.gitignore`, `sandbox/.gitkeep`
- [x] **T56** Project README and technical guide. -> `README.md`, `TECHNICAL.md`

## Phase 10: Global reader, trends and outlook (spec v3.0)

- [x] **T57** [FR-19] Subcategories per domain in the semantic layer, bridged to articles. -> `3-semantics/domains.yaml`, `4-pipelines/duckdb/30_gold.sql`
- [x] **T58** [FR-10] Reader-first feed: category tabs, subcategory chips, one card per story, Load more. -> `6-apps/newsroom/views/feed.py`, `filters.py`
- [x] **T59** [FR-01, NFR-09] Global, unbiased sample of the latest week. -> `src/pulse/pipelines/fetch.py`, `data/sample/`
- [x] **T60** [FR-20] Six months of daily topic and country counts, made once by the pipeline itself. -> `src/pulse/pipelines/history.py`, `data/history/`, `40_trends.sql`
- [x] **T61** [FR-20] Trends and World map pages (7 days, 30 days, 6 months). -> `views/trends.py`, `views/world_map.py`
- [x] **T62** [FR-21] Explainable forecast and Outlook page. -> `src/pulse/pipelines/forecast.py`, `views/outlook.py`
- [x] **T63** [FR-22] "Get latest news" in the app. -> `src/pulse/apps/local.py` (`refresh_latest`)
- [x] **T64** [FR-06] Contract for the new tables, DuckDB only until Databricks builds them. -> `2-contracts/gold.trends.yaml` (`engines`)
- [ ] **T65** [FR-18, FR-19..21] Databricks parity: subtopics, trends and forecast in the Lakeflow pipeline and the AI/BI dashboard.

## Phase 11: Three languages, themes and a levelled Academy (spec v3.1)

- [x] **T66** [FR-23, NFR-10] Translation layer: one YAML file per page and language, English fallback, glossary. -> `6-apps/newsroom/i18n.py`, `locales/`
- [x] **T67** [FR-23, FR-24] Language and theme bar on every page, kept in the URL; right-to-left layout for Arabic. -> `6-apps/newsroom/prefs.py`, `.streamlit/config.toml`
- [x] **T68** [FR-23] Every page and every ontology name (domains, subtopics, regions, countries, event types) translated. -> `views/*.py`, `locales/<lang>/semantics.yaml`
- [x] **T69** [FR-25] Levelled lessons: three tabs per concept, level flags, cross-references, diagrams with linked blocks, tables. -> `6-apps/newsroom/learning.py`, `views/academy_*.py`
- [x] **T70** [FR-25] Learning roadmap and concept map generated from the lesson files. -> `views/academy_start.py`
- [x] **T71** [FR-23..25, NFR-10] Translation and link checks. -> `tests/test_i18n.py`
- [x] **T72** [FR-26] Fence escaping, output guardrail, usage card, poisoned-headline fault + check + runbook + evals. -> `src/pulse/agents/guardrails.py`, `harness.py`, `ops/chaos.py`, `8-ops/runbooks/prompt_injection.md`
- [x] **T73** [FR-26] Academy page "Harness and guardrails" (Rule-of-Two board, guardrail playground, incidents, OWASP map, lab). -> `views/academy_harness.py`

## Phase 12: Visual analytics and Academy content

- [x] **T74** [FR-27] Shared interactive chart helper (ECharts), one palette for light and dark. -> `6-apps/newsroom/charts.py`, `requirements.txt` (`streamlit-echarts`)
- [x] **T75** [FR-27] Explore page: drill-down treemap, tag bubbles with trends, tag filter shared with the feed, related stories. -> `views/explore.py`, `filters.py`
- [x] **T76** [FR-27] Knowledge graph page, built in SQL from the gold tables. -> `views/knowledge_graph.py`, `6-apps/newsroom/graph.py`
- [x] **T77** [FR-27] Interactive charts on Trends, Outlook, World map and Events radar; ontology graph in the Academy. -> `views/trends.py`, `outlook.py`, `world_map.py`, `events_radar.py`, `academy_ontology.py`
- [x] **T78** [FR-28] Lifecycle page: data lifecycle Sankey, agentic development ring, the bridge matrix. -> `views/lifecycle.py`
- [x] **T79** [FR-28] Academy roadmap: nine stages, self-check, skills radar, "Two books, one demo", labs. -> `views/academy_roadmap.py`, `locales/<lang>/books.yaml`
- [x] **T80** [FR-29] Learning progress: checkboxes, weighted percentage, gauge and page bars, `?p=` in the URL, frozen bit order. -> `6-apps/newsroom/progress.py`, `progress_ids.txt`, `learning.py`
- [x] **T81** [FR-28] Academy page "The two technical demos", with the status of every step. -> `views/academy_demos.py`
- [x] **T82** [FR-30] Verified queries and execution accuracy; context inspector and accuracy panel on Ask the analyst. -> `5-agents/evals/verified_queries.yaml`, `src/pulse/agents/evals.py`, `views/ask_analyst.py`
- [x] **T83** [FR-31] Lineage parsed from the SQL; lineage graph, trace a failure and freshness on Data trust; idempotent and incremental loads lesson. -> `src/pulse/pipelines/lineage.py`, `views/data_trust.py`, `views/academy_foundations.py`
- [x] **T84** [FR-32, FR-17] OWL + R2RML export for OntoBricks, offline auto-ontology candidates with a review gate, ontology lessons (semantic stack, same data four ways, knowledge graph vs semantic layer, tools). -> `3-semantics/export_owl.py`, `auto_ontology.py`, `build.py`, `views/academy_ontology.py`
- [ ] **T85** [FR-18, FR-32] Run on Databricks: OntoBricks import, Unity Ontology job (fix the page `domain` id and add `request_id` first), 102/102 checks. -> `7-platforms/databricks/ontobricks/README.md`, `notebooks/40_unity_ontology.py`

## Phase 13: Editions

- [x] **T86** [FR-33] Editions config and focus rules, `in_focus` and `origin` on `gold.fct_articles`, the edition clause in `queries.article_where()`, daily-table pages follow the edition's domain, hidden pages, edition texts, visible languages per edition, edition checks. -> `3-semantics/editions.yaml`, `src/pulse/core/editions.py`, `4-pipelines/duckdb/20_silver.sql`, `30_gold.sql`, `40_trends.sql`, `2-contracts/gold.editions.yaml`, `6-apps/newsroom/queries.py`, `filters.py`, `prefs.py`, `app.py`, `tests/test_editions.py`
- [x] **T87** [FR-33, NFR-09] The focus edition's own sample: GKG only, one slot an hour for the sample week, only on-topic rows kept at download time. -> `src/pulse/pipelines/fetch.py` (`build_focus_sample`, `focus_line`), `run.py sample-focus`, `data/sample_focus/gkg/`

## Phase 14: Domain sources

- [x] **T88** [FR-34] Sources config, five parsers with one item shape, the polite fetch loop and the committed bronze files. -> `3-semantics/sources.yaml`, `src/pulse/pipelines/sources.py`, `run.py sources`, `data/sample_sources/`, `tests/fixtures/sources/`
- [x] **T89** [FR-34] Model and checks: `bronze.source_items` + `meta.source_log`, the `source` column and source rows in `silver.articles` (de-duplicated by URL, GDELT first), Technology domain and subtopics by keyword rules, `in_focus` per kind, the source contract. -> `src/pulse/pipelines/ingest.py` (`ingest_sources`), `build.py`, `4-pipelines/duckdb/20_silver.sql`, `30_gold.sql`, `2-contracts/sources.yaml`, `2-contracts/gold.editions.yaml`, `lineage.py`
- [x] **T90** [FR-34, FR-23] App and Academy: source badge on every card, source pills on the news pages, the Academy section "Many sources, one table" (en, ar, de). -> `6-apps/newsroom/ui.py`, `filters.py`, `queries.py`, `views/academy_foundations.py`, `locales/<lang>/{ui,filters,academy_foundations}.yaml`, `tests/test_sources.py`
- [ ] **T91** [FR-18, FR-34] Databricks ingestion of the domain sources (after management review). -> `TODO.md`
