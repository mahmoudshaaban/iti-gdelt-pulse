# Spec 001: GDELT Pulse, one trusted news hub

> Spec Kit step: `/speckit-specify`. Status: accepted. Version 2.0 (adds the GKG feed and news domains).
>
> A spec says **what** we build and **why**. It names no tools or libraries: those belong in
> [plan.md](plan.md). Every requirement has an ID and an acceptance test, so anyone can check it.

## 1. Problem

People who follow the news for work (analysts, editors, students) jump between TV channels, news
sites, social feeds and newsletters. The picture is scattered, the same story appears ten times, and
nobody can say "how much was written about the economy in Egypt this week, and where?".

GDELT reads news from almost every country and publishes it as open data every 15 minutes. It is
the raw material for a single hub, but raw GDELT is hard to use: files with 61 or 27 columns and no
header, machine-made codes, duplicates, and the occasional broken file.

**Goal:** one hub that collects worldwide news, with a focus on Egypt and the Middle East & North
Africa (MENA), cleans it, classifies it by domain and region, and answers questions with evidence.
It becomes the single point of truth instead of ten scattered sources.

## 2. Users

| User | What they need | Typical question |
|---|---|---|
| **Analyst** | Numbers with sources, in plain language | "Which MENA countries had the most conflict news this week?" |
| **Editor** | A short daily briefing and a feed they can filter | "What are today's top economy stories about Egypt?" |
| **Data engineer on call** | To know why a load failed and fix it safely | "Which file broke, which rule caught it, what do I do?" |
| **Student** | To see every layer of a real data product and change it | "How does a theme like `ECON_INFLATION` become the domain Economy?" |

## 3. User stories

- **US-1** As an editor, I open the hub, pick *Technology* and *Middle East & North Africa*, type
  "AI", and see matching articles with title, outlet, date and a link to the original.
- **US-2** As an analyst, I ask a question in English and get a short answer with numbers, the SQL
  that produced them, and links to the articles behind them.
- **US-3** As an editor, I get a daily briefing on Egypt and MENA built from several analyst answers,
  each with its sources.
- **US-4** As an engineer on call, when a file is corrupt, empty, drifted, duplicated or half empty,
  the hub tells me which file, which rule failed and what to do, and nothing is re-loaded without my approval.
- **US-5** As a student, I can add a news domain or a country by editing one YAML file, rebuild,
  and see it everywhere: filters, agents and dashboards.

## 4. Functional requirements

| ID | Requirement | Acceptance test (how we check it) |
|---|---|---|
| **FR-01** | Ingest both GDELT feeds, **Events** (who did what to whom) and **GKG** (articles with themes, places, tone), for the whole world. By default load the committed sample; on request, pull the latest 15-minute files. | `python run.py build` loads 28 events files and 28 GKG files. `python run.py build --online 4` downloads both feeds for the 4 latest 15-minute slots into `data/online/` and loads them. Check `ingest.both_feeds_present` passes. |
| **FR-02** | Keep three layers: **bronze** (exact raw copy), **silver** (typed, cleaned, de-duplicated), **gold** (star schema for questions). | All bronze, silver and gold tables exist and their `*.schema` checks pass. |
| **FR-03** | Re-running the build is safe: a file that already loaded is never loaded twice. | Run `python run.py build` twice. The second run reports `"skipped": 56` and the same row counts. |
| **FR-04** | A bad file (corrupt, empty, wrong number of columns) is recorded with a status and a reason, and the run continues with the other files. | `python run.py chaos corrupt_zip`: `meta.ingest_log` shows `status = 'corrupt'` for one file, `ingest.no_corrupt_files` fails, every other file is still loaded. |
| **FR-05** | Silver holds exactly one row per event and one row per article, even when the source repeats them. | `silver.events.global_event_id.unique` and `silver.articles.url.unique` pass, also after `python run.py chaos duplicate_flood`. |
| **FR-06** | Every table has a data contract. The checks generated from it run on every build, and the results are stored where people and agents can read them. | `python run.py contracts` lists every check (101 today, from 8 contracts). `meta.dq_results` has one row per check after each build. |
| **FR-07** | Classify every article into news **domains** (Politics, Economy, Technology, Security & Conflict, Health, Environment, Society). An article can have several domains and one primary domain. | `gold.dim_domain.matches_semantics` passes. `gold.bridge_article_domain` can hold several rows per article. `gold.fct_articles.domain_coverage` warns if more than 40% of articles are Unclassified. |
| **FR-08** | Map every country code to a name and a world region. Codes not yet in the list still load, under region "Other", and a check warns. | `gold.dim_country.country_fips.unique` passes. `gold.dim_country.few_unknown_regions` warns above 5% of events in "Other". |
| **FR-09** | Define every metric (article count, event count, tone, conflict share...) once, with one formula, and synonyms people use. | Each metric appears once in `3-semantics/ontology.yaml`. The agents' `lookup_ontology` tool and the generated metric views use that formula. |
| **FR-10** | The hub lets a user browse articles and filter by **domain, region, country, source, date range, tone and keyword**, and open the original article. | In the News Hub, select Technology + MENA: every listed article is bridged to Technology and mentions a MENA country. Typing a keyword keeps only titles containing it. Each row links to its URL. |
| **FR-11** | The hub shows an **events radar**: event counts by CAMEO event type, country and day, with conflict share. | The radar page shows counts that equal `SUM(events)` in `gold.fct_events_daily` for the same filters. |
| **FR-12** | The hub shows **data health**: the ingest ledger and the result of every contract check. | The Data trust page lists `meta.ingest_log` and `meta.dq_results`; a failing check is visible after any chaos fault. |
| **FR-13** | An **analyst agent** answers questions using only gold tables and the ontology, shows its SQL, and cites source URLs. If the data cannot answer, it says so. | `python run.py ask "Which MENA countries had the most events?"` returns a ranked answer, the SQL, and at least one `http` source URL. A question the data cannot answer gets a plain "not covered" (live mode) or "offline mode only knows the example questions" (scripted mode), never a made-up number. |
| **FR-14** | A **briefing supervisor** delegates self-contained questions to the analyst and writes a short daily briefing with sources. | `python run.py brief` writes `sandbox/briefing-<date>.md` with findings and a Sources list. Findings without sources are not used. |
| **FR-15** | A **pipeline-ops agent** diagnoses failing checks, writes a fix proposal, and re-loads a file only after a human approves. | After `python run.py chaos corrupt_zip`, `python run.py triage` names the broken file, writes `sandbox/fix-<file>.md`, and asks `APPROVAL NEEDED`. Answering anything but `y` changes nothing. |
| **FR-16** | A **chaos lab** breaks a file on purpose in five ways, and a named check catches each one. Clearing the lab restores a clean build. | Each of `corrupt_zip`, `schema_drift`, `empty_file`, `duplicate_flood`, `null_spike` makes its check fail (see [../8-ops/README.md](../8-ops/README.md)). `python run.py chaos clear` brings back 101/101. |
| **FR-17** | Export the semantic layer for other tools: an OWL ontology, Unity Ontology pages and metric views, all generated from `3-semantics/`. | `python run.py semantics` rewrites the three files in `3-semantics/generated/` from the YAML files. |
| **FR-18** | The same product runs on **Databricks**: the same layers, contracts, semantic layer and agents, plus a managed pipeline, a dashboard and a natural-language Q&A space. | The Databricks job runs end to end and its quality task stores the same checks in `meta.dq_results`. |

## 5. Non-functional requirements

| ID | Requirement | Acceptance test |
|---|---|---|
| **NFR-01** | One command starts everything on a laptop. | `python run.py` builds the warehouse if needed and opens the hub. |
| **NFR-02** | A full build from the sample takes under 30 seconds on a student laptop. | A fresh build measured about 9 seconds (56 files, 101 checks). |
| **NFR-03** | Offline and free by default: no account, no API key, no network. | `python run.py build`, `ask`, `brief` and `triage` work with the network off (scripted planner). |
| **NFR-04** | An agent query returns at most 200 rows. | `guard_sql` wraps every query in `LIMIT 200`. |
| **NFR-05** | Agents read gold only, through a read-only connection. | `guard_sql` rejects a query on `silver.*`, `bronze.*` or a write; the DuckDB connection is opened `read_only=True`. |
| **NFR-06** | Every agent run ends: each agent has a turn budget. | `max_turns` is 8 (analyst), 10 (pipeline-ops) or 16 (briefing, which delegates many questions); a run that hits it ends with a clear message. |
| **NFR-07** | Code and SQL are written for teaching: short files, plain names, comments that explain *why*. | Review: each file opens with a comment that says what it does and where it sits in the flow. |
| **NFR-08** | Contract checks use portable SQL, so both engines can run them unchanged. | No regex or engine-only functions in `2-contracts/*.yaml` (rule in [../2-contracts/README.md](../2-contracts/README.md)). |
| **NFR-09** | The committed sample stays small enough for a git repository. | `data/sample/` is about 14 MB (all MENA rows, 1 in 4 of the rest of the world). |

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
