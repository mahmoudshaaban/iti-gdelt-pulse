# Traceability matrix

> The key requirements-engineering lesson: **every requirement is traceable to code and to a test.**
> Read a row left to right to see where a requirement lives and what proves it. Read it right to left
> when a check fails: you learn which promise to the user is broken.
>
> Check IDs come from `python run.py contracts`. Pages are in the News Hub app (`python run.py`).

## Functional requirements

| Req | Short name | Implemented in | Proven by (contract check, test or command) | Where you see it |
|---|---|---|---|---|
| FR-01 | Both feeds, sample or online | `src/pulse/core/gdelt.py`, `src/pulse/pipelines/fetch.py`, `src/pulse/pipelines/ingest.py`, `run.py build --online N` | `ingest.both_feeds_present`, `bronze.events.has_rows`, `bronze.gkg.has_rows` | Data trust (ingest ledger) |
| FR-02 | Bronze, silver, gold | `src/pulse/pipelines/ingest.py`, `4-pipelines/duckdb/20_silver.sql`, `30_gold.sql` | every `*.schema` check (e.g. `silver.articles.schema`, `gold.fct_articles.schema`) | Academy (Project map, Foundations), Data trust |
| FR-03 | Idempotent re-runs | `ingest.ingest_file` (skip `loaded`, delete-then-insert) | run `python run.py build` twice: `"skipped": 56`; `meta.ingest_log.file.unique` | CLI output |
| FR-04 | Bad files recorded | `ingest.read_rows` (status + reason) | `ingest.no_corrupt_files`, `ingest.no_schema_drift`, `ingest.no_empty_files`; chaos faults `corrupt_zip`, `schema_drift`, `empty_file` | Data trust, Chaos lab + Ops |
| FR-05 | One row per event / article | `20_silver.sql` (`ROW_NUMBER ... rn = 1`) | `silver.events.global_event_id.unique`, `silver.articles.article_id.unique`, `silver.articles.url.unique`; chaos `duplicate_flood` | Data trust |
| FR-06 | Contracts and stored results | `2-contracts/*.yaml`, `src/pulse/contracts/quality.py`, `pipeline.save_results` | `python run.py contracts` (101 checks, 8 contracts); `meta.dq_results` has one row per check | Data trust |
| FR-07 | News domains | `3-semantics/domains.yaml`, `silver.article_themes`, `gold.bridge_article_domain`, `gold.fct_articles.primary_domain` | `gold.dim_domain.matches_semantics`, `gold.bridge_article_domain.domain_known`, `gold.bridge_article_domain.article_known`, `gold.fct_articles.domain_coverage` | News Hub, Domain explorer |
| FR-08 | Countries and regions | `3-semantics/regions.yaml`, `gold.dim_country` | `gold.dim_country.country_fips.unique`, `gold.dim_country.few_unknown_regions`, `gold.fct_articles.country_known`, `gold.fct_events_daily.country_known` | sidebar Regions / Countries, map |
| FR-09 | One formula per metric | `3-semantics/ontology.yaml` (`metrics`), `src/pulse/semantics/ontology.py` (`lookup`), `6-apps/newsroom/queries.py` | `gold.fct_events_daily.reconciles_with_silver`, `gold.fct_articles.reconciles_with_silver`; the agent's `lookup_ontology` returns the formula | Academy (Ontologies), Ask the analyst (trace) |
| FR-10 | Browse and filter news | `6-apps/newsroom/filters.py`, `views/news_hub.py`, `views/domain_explorer.py` | `tests/test_app.py` (`test_scope_and_domain_filters`, `test_keyword_search_uses_parameters`) | News Hub, Domain explorer |
| FR-11 | Events radar | `gold.fct_events_daily`, `gold.dim_cameo_root`, `views/events_radar.py` | `gold.dim_cameo_root.has_20_codes`, `gold.fct_events_daily.event_type_known`, `silver.events.root_code_known` | Events radar |
| FR-12 | Data health visible | `views/data_trust.py` reading `meta.dq_results`, `meta.ingest_log` | `tests/test_app.py` (`test_every_page_renders`); any chaos fault shows a failing row | Data trust |
| FR-13 | Analyst with citations | `src/pulse/agents/team.py` (analyst), `5-agents/prompts/analyst.md`, `harness.guard_sql` | `python run.py ask "Which MENA countries had the most events?"` shows SQL and URLs; `silver.events.source_url_present`, `gold.fct_event_sources.source_url.required`, `gold.fct_articles.url.required` | Ask the analyst |
| FR-14 | Daily briefing | `src/pulse/agents/team.py` (briefing), `5-agents/prompts/briefing.md` | `python run.py brief` writes `sandbox/briefing-<date>.md` with a Sources list | Daily briefing |
| FR-15 | Ops agent with approval | `src/pulse/agents/team.py` (pipeline-ops), `pipeline.reingest`, `harness._execute` (EXTERNAL gate), `8-ops/runbooks/` | `python run.py triage` asks `APPROVAL NEEDED`; "n" changes nothing; `tests/test_app.py` (`test_chaos_ops_approve_flow`) | Chaos lab + Ops |
| FR-16 | Chaos lab | `src/pulse/ops/chaos.py`, `run.py chaos` | each fault fails its check (table in `8-ops/README.md`); `python run.py chaos clear` -> 101/101 | Chaos lab + Ops |
| FR-17 | Semantic exports | `3-semantics/build.py`, `3-semantics/generated/` | `python run.py semantics` regenerates the files; diff is empty when YAML is unchanged | Academy (Ontologies) |
| FR-18 | Databricks parity | `databricks.yml`, `7-platforms/databricks/` (pipeline, notebooks, genie) | `notebooks/20_quality.py` runs the same `2-contracts/` checks; Lakeflow expectations in `pipeline/02_silver.sql`. Live run passed on Free Edition, 2026-12-30 (T52) | AI/BI dashboard, Genie |
| FR-19 | Subcategories | `3-semantics/domains.yaml` (`subtopics`), `30_gold.sql` (`dim_subtopic`, `bridge_article_subtopic`) | `gold.bridge_article_subtopic.within_domain` | Latest news (chips) |
| FR-20 | Trends | `pipelines/history.py`, `40_trends.sql` | `gold.fct_topic_daily.*`, `gold.fct_country_daily.country_known` | Trends, World map |
| FR-21 | Outlook | `pipelines/forecast.py` | `gold.topic_outlook.trend_values`, `gold.fct_topic_forecast.band_holds_forecast`, `tests/test_pipeline.py` | Outlook |
| FR-22 | Get latest news | `apps/local.py` (`refresh_latest`) | `tests/test_pipeline.py` (throttle) | sidebar |
| FR-23 | Three languages | `6-apps/newsroom/i18n.py`, `locales/<en|ar|de>/*.yaml`, `prefs.py` (RTL) | `tests/test_i18n.py` (parity, every page in 3 languages, language kept across pages) | every page (top bar) |
| FR-24 | Light, dark, system theme | `prefs.py`, `.streamlit/config.toml` | `tests/test_i18n.py` (theme control) | every page (top bar) |
| FR-25 | Levelled, linked Academy | `learning.py`, `views/academy_*.py`, `locales/<lang>/academy_*.yaml` | `tests/test_i18n.py` (three levels, links resolve, https only) | Academy |
| FR-26 | Guardrails at four checkpoints | `src/pulse/agents/harness.py` (`fence`), `guardrails.py`, `ops/chaos.py`, `2-contracts/silver.articles.yaml` | `tests/test_agents.py`, evals `analyst-poisoned-headlines`, `briefing-poisoned-headlines`, `ops-poisoned-headline` | Academy › Harness and guardrails, Chaos lab |
| FR-27 | Visual exploration | `6-apps/newsroom/charts.py`, `graph.py`, `views/explore.py`, `knowledge_graph.py`, `trends.py`, `outlook.py`, `world_map.py`, `events_radar.py`, `filters.py` (tag) | `tests/test_app.py` (every page renders), `tests/test_i18n.py` (every page in 3 languages) | Explore the news, Knowledge graph, Trends, Outlook, World map, Events radar |
| FR-28 | Lifecycle and how it was built | `views/lifecycle.py`, `academy_roadmap.py`, `academy_demos.py`, `locales/<lang>/books.yaml` | `tests/test_app.py`, `tests/test_i18n.py` | Data & agent lifecycle, Academy › Roadmap, Academy › The two technical demos |
| FR-29 | Learning progress | `6-apps/newsroom/progress.py`, `progress_ids.txt`, `learning.py` | `tests/test_i18n.py` (`test_progress_catalogue_is_stable_and_not_empty`, `test_ticked_item_survives_a_page_change`) | every Academy page, Academy › Roadmap (My progress) |
| FR-30 | Execution accuracy, context inspector | `src/pulse/agents/evals.py` (`same_result`), `5-agents/evals/verified_queries.yaml`, `views/ask_analyst.py` | `tests/test_agents.py`, `python run.py evals` (10/10, 39/39) | Ask the analyst |
| FR-31 | Lineage and freshness | `src/pulse/pipelines/lineage.py`, `views/data_trust.py` | `tests/test_pipeline.py` (`test_lineage_*`) | Data trust |
| FR-32 | OntoBricks export, auto-ontology with review | `3-semantics/export_owl.py`, `auto_ontology.py`, `build.py` | `tests/test_pipeline.py` (`test_ontology_export_*`, `test_auto_ontology_*`) | Academy › Ontologies & semantic model; Databricks: not yet run (T85) |
| FR-33 | Editions (AI & data by default, world hidden), focus sample | `3-semantics/editions.yaml`, `src/pulse/core/editions.py`, `fetch.py`, `queries.py` | `tests/test_editions.py`; `2-contracts/gold.editions.yaml` | every News page; laptop app only (the Databricks job skips `gold.editions`) |
| FR-34 | Domain sources (blogs, Hacker News, arXiv, HF papers, GDELT DOC) | `3-semantics/sources.yaml`, `src/pulse/pipelines/sources.py`, `ingest.py`, `20_silver.sql`, `30_gold.sql`, `ui.py`, `filters.py` | `tests/test_sources.py`; `2-contracts/sources.yaml` | Feed, Explore, Knowledge graph (ai_data), Academy › Data engineering foundations; laptop only (T91) |

## Non-functional requirements

| Req | Short name | Implemented in | Proven by | Where you see it |
|---|---|---|---|---|
| NFR-01 | One command | `run.py` (default command `app`), `local.ensure_warehouse` | `python run.py` builds if needed and opens the app | terminal |
| NFR-02 | Build under 30 s | `pipeline.build`, full rebuild of small SQL | fresh build measured about 9 s on a laptop | CLI |
| NFR-03 | Offline and free | `src/pulse/agents/planner.py`, `data/sample/`, `--live` and `--online` are opt-in | `build`, `ask`, `brief`, `triage` work with the network off | sidebar mode label |
| NFR-04 | Row cap 200 | `config.MAX_ROWS`, `harness.guard_sql` | every agent query is wrapped in `LIMIT 200` | agent trace |
| NFR-05 | Gold-only, read-only agents | `harness.guard_sql`, `DuckDBWarehouse(read_only=True)` | a query on `silver.*` or a `DELETE` returns an error to the model, not a result | agent trace |
| NFR-06 | Turn budget | `Agent.max_turns` (8, 10 or 16) | a run that hits the budget ends with "Stopped: the turn budget ran out" | agent trace |
| NFR-07 | Teaching quality | header comments in every file, folder READMEs | review | every file |
| NFR-08 | Portable check SQL | `2-contracts/README.md` rules | the same YAML runs in `quality.py` (DuckDB) and `notebooks/20_quality.py` (Spark) | Data trust |
| NFR-09 | Small, unbiased sample | `fetch.thin_lines` (fixed 1 in 2, every country), `pipelines/history.py` (daily counts) | `data/sample/` is about 16 MB, `data/history/` about 1 MB | repository size |
| NFR-10 | Consistent translations | `locales/GLOSSARY.md` | `tests/test_i18n.py` (keys, placeholders, list lengths) | every page |

## Gaps (what a reviewer should notice)

- **Closed:** pipeline unit tests (T45, `tests/test_pipeline.py`: idempotency, each chaos fault caught by its
  contract and fixed by re-ingest) and agent evals (T35, `5-agents/evals/cases.yaml`, 29 cases, plus 10 verified queries in `verified_queries.yaml`, `python run.py evals`).
- **FR-18 is proven on a live workspace** (Free Edition, 2026-12-30, T52), with 101/101 checks. The code now generates 102
  checks for Databricks; no run has confirmed them yet. Genie, Unity Ontology and OntoBricks are not yet run (T85).
- **FR-32 is proven offline only.** The Unity Ontology notebook sends a domain name where the API needs a domain id (T85).

A matrix with honest gaps is more useful than a matrix that is all green: it tells the team what to do next.
