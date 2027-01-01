# Spec 001: GDELT Pulse, one trusted news hub

> Spec Kit step: `/speckit-specify`. Status: accepted. Version 3.1 (English, Arabic and German; light and dark themes;
> a levelled, cross-linked Academy). v3.0: global by default, a reader feed with subcategories, six-month trends and a
> forecast. v2.0 added the GKG feed and news domains.
>
> A spec says **what** we build and **why**. It names no tools or libraries: those belong in
> [plan.md](plan.md). Every requirement has an ID and an acceptance test, so anyone can check it.

## 1. Problem

People who follow the news for work (analysts, editors, data professionals) jump between TV channels, news
sites, social feeds and newsletters. The picture is scattered, the same story appears ten times, and
nobody can say "how much was written about the economy this week, where, and is it growing?".

GDELT reads news from almost every country and publishes it as open data every 15 minutes. It is
the raw material for a single hub, but raw GDELT is hard to use: files with 61 or 27 columns and no
header, machine-made codes, duplicates, and the occasional broken file.

**Goal:** one hub that collects the latest news from the whole world, cleans it, classifies it by category,
subcategory and region, shows what is trending and what is likely to grow, and answers questions with
evidence. It becomes the single point of truth instead of ten scattered sources. It is global by default;
any region (for example the Middle East & North Africa) is one click away.

## 2. Users

| User | What they need | Typical question |
|---|---|---|
| **Analyst** | Numbers with sources, in plain language | "Which MENA countries had the most conflict news this week?" |
| **Editor** | A short daily briefing and a feed they can browse like a news reader | "What are today's top economy stories, worldwide?" |
| **Data engineer on call** | To know why a load failed and fix it safely | "Which file broke, which rule caught it, what do I do?" |
| **Learner** (trainee, graduate or working data engineer) | To see every layer of a real data product and change it | "How does a theme like `ECON_INFLATION` become the domain Economy?" |

## 3. User stories

- **US-1** As an editor, I open the hub and see the latest world news, newest first. I click the *Economy* tab,
  then the *Prices & inflation* chip, and see matching stories with title, outlet, time and a link to the original.
- **US-2** As an analyst, I ask a question in English and get a short answer with numbers, the SQL
  that produced them, and links to the articles behind them.
- **US-3** As an editor, I get a daily briefing on the world or a region I choose, built from several analyst
  answers, each with its sources.
- **US-4** As an engineer on call, when a file is corrupt, empty, drifted, duplicated or half empty,
  the hub tells me which file, which rule failed and what to do, and nothing is re-loaded without my approval.
- **US-5** As a learner, I can add a news domain or a country by editing one YAML file, rebuild,
  and see it everywhere: filters, agents and dashboards.
- **US-6** As an analyst, I see which topics and countries got more or less attention over the last week,
  month and six months, and which topics are likely to grow in the next weeks, with an honest range.
- **US-7** As a reader, I switch the whole hub between English, Arabic and German, and between a light, a dark and my
  system's theme, at any moment and from any page, and my choice stays when I move between pages or reload.
- **US-8** As a learner, I choose my level (beginner, intermediate or advanced) and learn each concept of the Academy
  at that depth, then go deeper; every concept links to the related concepts, to the code that implements it and to
  good outside learning material.

## 4. Functional requirements

| ID | Requirement | Acceptance test (how we check it) |
|---|---|---|
| **FR-01** | Ingest both GDELT feeds, **Events** (who did what to whom) and **GKG** (articles with themes, places, tone), for the whole world. By default load the committed sample; on request, pull the latest 15-minute files. | `python run.py build` loads 28 events files and 28 GKG files. `python run.py build --online 4` downloads both feeds for the 4 latest 15-minute slots into `data/online/` and loads them. Check `ingest.both_feeds_present` passes. |
| **FR-02** | Keep three layers: **bronze** (exact raw copy), **silver** (typed, cleaned, de-duplicated), **gold** (star schema for questions). | All bronze, silver and gold tables exist and their `*.schema` checks pass. |
| **FR-03** | Re-running the build is safe: a file that already loaded is never loaded twice. | Run `python run.py build` twice. The second run reports `"skipped": 56` and the same row counts. |
| **FR-04** | A bad file (corrupt, empty, wrong number of columns) is recorded with a status and a reason, and the run continues with the other files. | `python run.py chaos corrupt_zip`: `meta.ingest_log` shows `status = 'corrupt'` for one file, `ingest.no_corrupt_files` fails, every other file is still loaded. |
| **FR-05** | Silver holds exactly one row per event and one row per article, even when the source repeats them. | `silver.events.global_event_id.unique` and `silver.articles.url.unique` pass, also after `python run.py chaos duplicate_flood`. |
| **FR-06** | Every table has a data contract. The checks generated from it run on every build, and the results are stored where people and agents can read them. | `python run.py contracts` lists every check (164 today, from 11 contracts; Databricks runs the 102 that exist there). `meta.dq_results` has one row per check after each build. |
| **FR-07** | Classify every article into news **domains** (Politics, Economy, Technology, Security & Conflict, Health, Environment, Society). An article can have several domains and one primary domain. | `gold.dim_domain.matches_semantics` passes. `gold.bridge_article_domain` can hold several rows per article. `gold.fct_articles.domain_coverage` warns if more than 40% of articles are Unclassified. |
| **FR-08** | Map every country code to a name and a world region. Codes not yet in the list still load, under region "Other", and a check warns. | `gold.dim_country.country_fips.unique` passes. `gold.dim_country.few_unknown_regions` warns above 5% of events in "Other". |
| **FR-09** | Define every metric (article count, event count, tone, conflict share...) once, with one formula, and synonyms people use. | Each metric appears once in `3-semantics/ontology.yaml`. The agents' `lookup_ontology` tool and the generated metric views use that formula. |
| **FR-10** | The hub is a **news reader**: newest first, one card per story (the same headline from several outlets once), grouped by day, filtered by **category tabs, subcategory chips, region, country, time window and keyword**, each headline linking to the original article. | On "Latest news", click Economy: every card is bridged to Economy; click a subcategory chip: every card is bridged to it. Typing a keyword keeps only matching titles, people or organisations. Each card links to its URL. `tests/test_app.py` covers it. |
| **FR-11** | The hub shows an **events radar**: event counts by CAMEO event type, country and day, with conflict share. | The radar page shows counts that equal `SUM(events)` in `gold.fct_events_daily` for the same filters. |
| **FR-12** | The hub shows **data health**: the ingest ledger and the result of every contract check. | The Data trust page lists `meta.ingest_log` and `meta.dq_results`; a failing check is visible after any chaos fault. |
| **FR-13** | An **analyst agent** answers questions using only gold tables and the ontology, shows its SQL, and cites source URLs. If the data cannot answer, it says so. | `python run.py ask "Which MENA countries had the most events?"` returns a ranked answer, the SQL, and at least one `http` source URL. A question the data cannot answer gets a plain "not covered" (live mode) or "offline mode only knows the example questions" (scripted mode), never a made-up number. |
| **FR-14** | A **briefing supervisor** delegates self-contained questions to the analyst and writes a short daily briefing with sources. | `python run.py brief` writes `sandbox/briefing-<date>.md` with findings and a Sources list. Findings without sources are not used. |
| **FR-15** | A **pipeline-ops agent** diagnoses failing checks, writes a fix proposal, and re-loads a file only after a human approves. | After `python run.py chaos corrupt_zip`, `python run.py triage` names the broken file, writes `sandbox/fix-<file>.md`, and asks `APPROVAL NEEDED`. Answering anything but `y` changes nothing. |
| **FR-16** | A **chaos lab** breaks a file on purpose in six ways, and a named check catches each one. Clearing the lab restores a clean build. | Each of `corrupt_zip`, `schema_drift`, `empty_file`, `duplicate_flood`, `null_spike`, `poisoned_headline` makes its check fail (see [../8-ops/README.md](../8-ops/README.md)). `python run.py chaos clear` brings back 164/164. |
| **FR-17** | Export the semantic layer for other tools: an OWL ontology, Unity Ontology pages and metric views, all generated from `3-semantics/`. | `python run.py semantics` rewrites `gdelt.ttl`, `unity_pages.json` and `metric_view.sql` in `3-semantics/generated/` from the YAML files (and the two OntoBricks files of FR-32). |
| **FR-18** | The same product runs on **Databricks**: the same layers, contracts, semantic layer and agents, plus a managed pipeline, a dashboard and a natural-language Q&A space. | The Databricks job runs end to end and its quality task stores the same checks in `meta.dq_results`. |
| **FR-19** | Every news domain has **subcategories** (for example Economy -> Markets & finance, Prices & inflation, Energy), defined once in the semantic layer. An article gets the subcategories of its domains whose themes it carries. | `gold.bridge_article_subtopic.within_domain` passes; the feed shows the chips of the chosen category with article counts. |
| **FR-20** | The hub shows **trends** for the last 7 days, 30 days and 6 months: each topic's and country's share of all news, a heat map, a bubble chart of share versus change, and the biggest movers. | `gold.fct_topic_daily.share_in_range`, `one_row_per_key` and `has_history` pass; the Trends and World map pages render for each period. |
| **FR-21** | The hub shows an **outlook**: for every topic with at least 8 weeks of history, a 4-week forecast of its share with an uncertainty range, labelled rising, steady or cooling, and an explanation of the method and its limits. | `gold.topic_outlook.trend_values` and `gold.fct_topic_forecast.band_holds_forecast` pass; `tests/test_pipeline.py` checks the forecast on a known series. |
| **FR-22** | A user can **get the latest news** from the app: the newest GDELT files are downloaded and loaded, at most once every 10 minutes, and the app keeps working if GDELT cannot be reached. | The sidebar button "Get latest news" calls `local.refresh_latest`; a second press within 10 minutes is refused with a reason. |
| **FR-23** | Every text of the hub is available in **English, Arabic and German**; the reader switches language at any time, from any page, and the choice stays across pages and reloads. Arabic is shown right to left. News headlines and outlet names stay in their original language. | `tests/test_i18n.py`: the three languages have the same keys and placeholders; every page renders in each language with no untranslated key; the language survives a page change. |
| **FR-24** | The reader picks a **light, dark or system** theme at the top of every page; colours, charts, maps and diagrams stay readable in both themes. | `tests/test_i18n.py` (theme control writes the choice); no page hard-codes a text or background colour. |
| **FR-25** | The **Academy** explains each concept at three levels (beginner, intermediate, advanced) with level flags, links each concept to related concepts on other pages, to live code from this repository and to outside learning material, and shows diagrams whose blocks link to their explanation. | `tests/test_i18n.py`: every section has three levels; every cross-reference and diagram link points to an existing page and section; every learning link is `https`. |
| **FR-26** | Agents are **guarded at four checkpoints** (input, tool call, tool result, output): untrusted data cannot close its fence, the final answer and any saved file pass an output guardrail (secrets, personal data, unknown links), every trace shows its usage, and a chaos fault plants a prompt injection in headlines. An Academy page teaches the harness and guardrails. | `tests/test_agents.py` (fence, guardrail); evals `*-poisoned-headline*` pass; `python run.py chaos poisoned_headline` then build: `silver.articles.no_injected_instructions` warns; the Harness page renders in en/ar/de. |
| **FR-27** | The reader **explores the news visually**: a treemap from category to subcategory to country to story that drills down, back up and through to the stories; people, organisations and themes as tags with their trend, where a chosen tag filters the Explore page and the feed; a knowledge graph of topics, places, people, organisations and outlets linked by shared articles; and charts on Trends, Outlook, World map and Events radar that explain a point on hover and drill through on click. | `tests/test_app.py`: the Explore, Knowledge graph, Trends, Outlook, World map and Events radar pages render; `tests/test_i18n.py`: they render in en/ar/de with no raw key. A link with `?tag=` opens the feed filtered. |
| **FR-28** | The hub shows **the whole lifecycle** of the demo and teaches how it was built: a Lifecycle page links the data lifecycle (real row counts from files to gold to the pages) to the agentic development lifecycle (counts read from the repository); an Academy roadmap gives the agentic data engineer path in nine stages, a self-check and a skills radar, and maps two books to the Academy; an Academy page explains both technical demos (laptop and Databricks) and marks every Databricks step that has not run as "not yet run". | `tests/test_app.py` and `tests/test_i18n.py`: Lifecycle, Academy Roadmap and Academy Demos render in en/ar/de. No count on these pages is typed by hand. |
| **FR-29** | A learner can **track learning progress**: every Academy section, learning link, lab, roadmap stage and book chapter has a checkbox; the Academy shows one weighted percentage, per page and overall; the progress survives a page change, a reload and a shared link, and nothing is sent to a server. | `tests/test_i18n.py`: `test_progress_catalogue_is_stable_and_not_empty` (stable order, the `?p=` parameter round-trips, a damaged link is ignored), `test_ticked_item_survives_a_page_change` (also after a reload from the URL). |
| **FR-30** | The analyst's **numbers are measured, not only its behaviour**: questions with human-verified SQL are graded by execution accuracy (same result set, rows in any order, small rounding allowed), and the reader can see what the model reads on every turn (context layers, stable vs changing). | `python run.py evals` prints `Execution accuracy (verified queries): 10/10` and `39/39 eval cases passed`; `tests/test_agents.py` (`test_same_result_ignores_order_and_small_rounding`, `test_verified_queries_pass_and_fail_without_the_ontology_metric`). |
| **FR-31** | The reader can **trace a number to its source**: table-level lineage is read from the pipeline's own SQL, coloured by the contract results, and a failing check can be traced back to the file or step it comes from; the data age is shown against a freshness target, as information only. | `tests/test_pipeline.py` (`test_lineage_parser_reads_targets_and_sources_but_not_ctes_or_comments`, `test_lineage_of_the_real_pipeline_runs_from_files_to_gold`); the Data trust page renders in en/ar/de. |
| **FR-32** | The reviewed ontology is **exported for a knowledge-graph tool** with the table behind each class (OWL + R2RML), and a machine may **propose** new classes and relations from the data, with their evidence, but only a person can accept them. | `python run.py semantics` writes `gdelt_ontobricks.ttl` and `gdelt_r2rml.ttl`; `tests/test_pipeline.py` (`test_ontology_export_is_turtle_with_a_unity_catalog_mapping`, `test_ontology_export_refuses_a_class_without_a_mapping`, `test_auto_ontology_proposes_candidates_with_support_and_waits_for_review`). Running on Databricks (OntoBricks, Unity Ontology) is not yet done. |
| **FR-33** | The hub has **editions** on one warehouse, chosen by one setting: the public **AI & data edition** (default) shows only news about AI, agentic AI, data engineering, data platforms, ontologies and related tech, hides the Events radar (CAMEO events have no topic) and offers English and Arabic; the **world edition** keeps today's hub unchanged and stays reachable by URL (`?edition=world`) or `PULSE_EDITION=world`. German stays complete and works by URL (`?lang=de`). The focus edition has its own on-topic sample, filtered at download time with the same rules that set `in_focus` in the build. | `3-semantics/editions.yaml`; `python run.py build` passes the 4 checks of `2-contracts/gold.editions.yaml`; `tests/test_editions.py`: config and `PULSE_EDITION`, the focus rule on fixed titles (true and false positives), `in_focus` and `origin` in the build, the clause in `queries.article_where()`, the main pages in both editions, the Events radar hidden in ai_data, the language switcher shows en and ar while `?lang=de` renders German. |
| **FR-34** | The AI & data edition also reads **domain sources** next to GDELT: curated engineering and vendor blogs (RSS/Atom), Hacker News (Algolia search), arXiv (cs.AI, cs.DB, cs.MA, cs.IR), Hugging Face Daily Papers and the GDELT DOC 2.0 search API, listed in one config file. Fetching is a polite batch step (one request at a time, pauses, timeouts, back-off, a generic User-Agent), never called by the app, and one failing source never stops the others. Only title, link, time, outlet, author, tags and a summary of at most 300 characters from the publisher are stored, never article text. Every article carries its `source`; one article per URL across sources; the world edition is unchanged. Each card shows its source, and the Feed can be filtered by source. | `3-semantics/sources.yaml`; `python run.py sources`; `python run.py build` passes the checks of `2-contracts/sources.yaml`; `tests/test_sources.py`: each parser on a fixture, HTML stripping and the 300-character summary, the fetch loop with a failing source and a throttle, the ledger, de-duplication by URL and `in_focus` per kind in the build, the world edition still 10,019 articles, the source badge and pills on the Feed (en, ar). Databricks: not yet (TODO.md). |

## 5. Non-functional requirements

| ID | Requirement | Acceptance test |
|---|---|---|
| **NFR-01** | One command starts everything on a laptop. | `python run.py` builds the warehouse if needed and opens the hub. |
| **NFR-02** | A full build from the sample takes under 30 seconds on an ordinary laptop. | A fresh build measured about 9 seconds (56 files, 101 checks). |
| **NFR-03** | Offline and free by default: no account, no API key, no network. | `python run.py build`, `ask`, `brief` and `triage` work with the network off (scripted planner). |
| **NFR-04** | An agent query returns at most 200 rows. | `guard_sql` wraps every query in `LIMIT 200`. |
| **NFR-05** | Agents read gold only, through a read-only connection. | `guard_sql` rejects a query on `silver.*`, `bronze.*` or a write; the DuckDB connection is opened `read_only=True`. |
| **NFR-06** | Every agent run ends: each agent has a turn budget. | `max_turns` is 8 (analyst), 10 (pipeline-ops) or 16 (briefing, which delegates many questions); a run that hits it ends with a clear message. |
| **NFR-07** | Code and SQL are written for teaching: short files, plain names, comments that explain *why*. | Review: each file opens with a comment that says what it does and where it sits in the flow. |
| **NFR-08** | Contract checks use portable SQL, so both engines can run them unchanged. | No regex or engine-only functions in `2-contracts/*.yaml` (rule in [../2-contracts/README.md](../2-contracts/README.md)). |
| **NFR-09** | The committed sample stays small enough for a git repository, and unbiased. | `data/sample/` is about 16 MB: 1 row in 2, the same share for every country. Six months of history is stored as daily counts, about 1 MB. |
| **NFR-10** | Translations are complete and consistent: one term for one idea in each language. | `6-apps/newsroom/locales/GLOSSARY.md` lists the agreed terms; `tests/test_i18n.py` fails on a missing key or placeholder. |

## 6. Out of scope

- Judging whether a news story is true. GDELT measures **coverage**, not ground truth.
- Predicting events.
- Profiles of private individuals.
- Full article text (GDELT gives metadata and a link; the text stays on the publisher's site).
- A production scheduler on the laptop. Scheduling every 15 minutes belongs to the Databricks job.

## 7. Open questions (resolved)

| Question | Decision |
|---|---|
| Can the Events feed tell a technology story from an economy story? | **No.** Events only have CAMEO action codes (protest, consult, fight). Domains need the GKG feed, which has themes. |
| Trust GDELT's `lastupdate.txt` to find the newest file? | **No.** It sometimes names a file that is not published yet. Step back by a 60-minute lag instead. |
| Date events by the day they happened or the day they were reported? | **Reported day.** An article today can mention an event from 2016; a news hub tracks today's coverage. |
