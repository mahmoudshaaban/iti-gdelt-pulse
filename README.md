# GDELT Pulse News Hub: an agentic data product, end to end

GDELT Pulse is **one trusted place to follow the latest world news**, browsed like a news reader: category tabs
(Politics, Economy, Technology...), subcategory chips under them (Markets & finance, Prices & inflation...), a world
map, six months of trends and a forecast of which topics are likely to grow. It is **global by default**; any region
is one click away. It is built the way a real agentic data product is built: requirements first, then data contracts, a semantic layer, a medallion
pipeline, AI agents with guardrails, an app, and operations. The same product runs in two places:

- **Laptop demo:** DuckDB + a Streamlit app. Offline, free, one command.
- **Cloud demo:** Databricks (Lakeflow pipeline, Unity Catalog, metric views, AI/BI dashboard, Genie).

This README is the tutorial. Read it first. [TECHNICAL.md](TECHNICAL.md) is the guide for people who build,
maintain and extend the project.

---

## 1. Quick start (2 minutes)

You need Python 3.11 or newer. From this folder (`iti-gdelt-pulse/`):

```bash
python -m pip install -r requirements.txt
python run.py
```

What happens:

1. The first run builds the warehouse `data/warehouse/gdelt.duckdb` from the committed GDELT sample
   (56 files, about 9 seconds). Later runs reuse it.
2. The News Hub opens on **Latest news** in your browser (Streamlit, usually http://localhost:8501).

Everything is **offline and free by default**. The agents are played by a scripted planner: no API key, no
cost, the same answer every time. The app's sidebar always shows which mode is on.

**Live mode (optional, costs money).** Let Claude plan the agents' tool calls:

```bash
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
python run.py ask "latest technology news in Egypt" --live
```

In the app, switch on **Use Claude (live)** in the sidebar. The model is `claude-opus-5-6`
(`src/pulse/core/config.py`). It needs 30-day data retention on the API account. Every question is billed.

---

## 2. The big picture

```text
   GDELT 2.0, every 15 minutes, whole world
   ├── Events feed  *.export.CSV.zip  (61 columns: who did what to whom, CAMEO codes)
   └── GKG feed     *.gkg.csv.zip     (27 columns: articles, themes, places, tone)
                 │
                 ▼   data/sample/ (committed)  +  data/online/ (--online)  +  data/faults/ (chaos lab)
   ┌─────────────────────────────────────────────────────────────────────────────┐
   │ BRONZE  exact raw copy + ledger (meta.ingest_log)          src/pulse/pipelines/ingest.py │
   │ SILVER  typed, cleaned, de-duplicated            4-pipelines/duckdb/20_silver  │
   │ GOLD    star schema: dims, facts, bridges        4-pipelines/duckdb/30_gold    │
   └─────────────────────────────────────────────────────────────────────────────┘
        ▲ ref.* tables                     │                        │
        │                                  ▼                        ▼
   3-semantics/  (meaning)        2-contracts/ (164 checks)   5-agents/ + src/pulse/
   ontology, domains, regions     -> meta.dq_results          analyst · briefing · pipeline-ops
                                                                    │
                                                                    ▼
                                    6-apps/newsroom (Streamlit News Hub)    <- laptop (DuckDB)
                                    AI/BI dashboard + Genie                 <- cloud (Databricks)
```

One sentence per layer:

| Layer | Job | Rule it follows |
|---|---|---|
| Bronze | Keep the raw file exactly as it came, plus the file name | Raw is never changed |
| Silver | Turn text into types, remove duplicates, unnest lists | One row per real thing |
| Gold | Shape the data for questions (star schema) | The only layer apps and agents read |
| Contracts | Promise columns and rules, check them after every build | Bad data is loud, never silent |
| Semantics | Say once what each word and metric means | One meaning, one formula |
| Agents | Answer, brief, and diagnose with tools and guardrails | Read by default, ask before acting |
| Apps | Show it to people | Every number has a source |

---

## 3. The project map

Each numbered folder is **one layer** of an agentic data product, in teaching order. Code lives apart from
the declarative files it runs.

```text
iti-gdelt-pulse/
├── 1-specs/        WHY and WHAT: constitution, spec, plan, tasks, traceability (Spec Kit, BMAD)
├── 2-contracts/    one data contract per table (ODCS-style YAML) -> 164 quality checks
├── 3-semantics/    ontology.yaml, domains.yaml, regions.yaml, editions.yaml + generated OWL, OWL + R2RML for OntoBricks, Unity pages, metric views
├── 4-pipelines/    duckdb/20_silver.sql, duckdb/30_gold.sql (the medallion SQL)
├── 5-agents/       prompts/*.md (one per agent), evals/cases.yaml (behaviour tests), evals/verified_queries.yaml (SQL accuracy)
├── 6-apps/         newsroom/ (the Streamlit News Hub: 12 product pages + an 11-page Academy)
├── 7-platforms/    databricks/ (bundle resources, Lakeflow SQL, notebooks, dashboard, Genie, OntoBricks)
├── 8-ops/          runbooks/ (one per alarm) and the chaos-lab lesson
├── src/pulse/      the engine: Python package used by both platforms, one subpackage per layer:
│                     core/ contracts/ semantics/ pipelines/ agents/ apps/ platforms/ ops/
├── data/           sample/ and sample_focus/ (committed GDELT files), warehouse/ online/ faults/ (git-ignored)
├── tests/          625 offline unit, UI and translation tests
├── sandbox/        the only folder agents may write to (git-ignored)
├── run.py          one entry point for every command
└── databricks.yml  the Databricks bundle (root = this folder)
```

**Why this layout is a good default for agentic data projects**

| Choice | Why it helps |
|---|---|
| **Declarative assets apart from code** | Specs, contracts, semantics, SQL and prompts are files people can read and review in a pull request without reading Python. |
| **Code mirrors the layers** (`src/pulse/<layer>/`) | `src/pulse/contracts/` runs `2-contracts/`, `src/pulse/agents/` runs `5-agents/`, and so on, so you find the code for a layer by its name. Python can't import a folder whose name starts with a digit, so the code can't sit inside `2-contracts/` itself. |
| **Unnumbered folders are not layers** | `src/` (code), `tests/`, `data/` and `sandbox/` serve every layer, so they get no number. |
| **Contracts first** (`2-contracts/` before the pipeline) | You decide what "good data" means before you write the code that produces it. The checks are generated, not hand-coded. |
| **Meaning in one place** (`3-semantics/`) | The pipeline, the app, the agents, the metric views and Genie all read the same definitions, so they cannot disagree. |
| **Prompts and evals are versioned assets** (`5-agents/`) | An agent's briefing is a document. Its behaviour is tested by eval cases, like code. |
| **Platform ports are isolated** (`7-platforms/`) | Moving to Databricks adds a folder; it does not fork the contracts, semantics or agents. |
| **Ops as code** (`8-ops/`) | Runbooks sit next to the checks that point to them. People and the ops agent read the same procedure. |
| **Numbered folders** | The folder order is the lecture order and the order a new team member should read. |

---

## 4. Guided tour: 8 lessons

Run every command from `iti-gdelt-pulse/`. Each lesson takes 5 to 10 minutes.

### Lesson 1. Requirements engineering (`1-specs/`)

**Concept.** The specification, not the prompt, is the source of truth. A constitution holds the rules that
never change, the spec says what and why, the plan says how, tasks slice the work, and a traceability matrix
links every requirement to code and to a test. This follows [Spec Kit](https://github.com/github/spec-kit);
`bmad-mapping.md` shows the same project through the [BMAD Method](https://docs.bmad-method.org/).

- **Open:** `1-specs/README.md`, then `constitution.md` (10 principles), `spec.md` (FR-01..FR-32, NFR-01..NFR-10), `traceability.md`.
- **Try:** `python run.py contracts` and find the check IDs named in `traceability.md`.
- **Notice:** every acceptance test is something you can run. FR-06 says "164 checks, from 11 contracts", and the command prints exactly that.
- **Exercise:** pick FR-05 in `traceability.md`. Follow it to `20_silver.sql` and to the check `silver.events.global_event_id.unique`.

### Lesson 2. Data engineering fundamentals (`4-pipelines/`, `src/pulse/pipelines/ingest.py`)

**Concept.** Data moves through layers, and each layer does one testable job: bronze keeps the raw copy,
silver cleans it, gold shapes it for questions. A ledger (`meta.ingest_log`) remembers every file, so a
re-run never loads a file twice (**idempotent**), and a bad file becomes a row, not a crash.

- **Open:** `4-pipelines/README.md`, `src/pulse/pipelines/ingest.py`, `4-pipelines/duckdb/20_silver.sql`, `30_gold.sql`.
- **Try:** `python run.py build` twice. The second run prints `"skipped": 224` and the same row counts:

  ```text
  "bronze.events": 13836, "bronze.gkg": 14063, "bronze.source_items": 825, "silver.events": 13836,
  "silver.articles": 14537, "gold.fct_articles": 14537, "gold.fct_event_sources": 13444, "checks_passed": "164/164"
  ```
- **Notice:** GDELT files are split on TAB, not parsed as CSV (titles contain quotes). Silver de-duplicates
  with `ROW_NUMBER()`. Gold stores additive sums (`tone_sum`), never averages.
- **Exercise:** in `20_silver.sql`, find where the theme list `'ECON_INFLATION;PROTEST;...'` becomes one row per theme. Why does a list in one cell break first normal form?

### Lesson 3. Data contracts (`2-contracts/`)

**Concept.** A data contract is a promise from the producer of a table to everyone who uses it: these
columns exist and these rules hold. Here each contract is a YAML file in the style of
[ODCS v3](https://bitol-io.github.io/open-data-contract-standard/). `src/pulse/contracts/quality.py` turns **11 contracts
into 164 checks**: each check is one SQL query that returns `bad`, and `bad = 0` means pass.

- **Open:** `2-contracts/README.md`, `2-contracts/silver.events.yaml`, `src/pulse/contracts/quality.py`.
- **Try:** `python run.py contracts` (129 `error` checks, 9 `warn` checks). Then open the app page **Data trust**.
- **Notice:** `required: true` and `unique: true` generate checks for free. Hand-written rules carry a `remedy` that points to a runbook.
- **Exercise:** add a `quality:` rule to `gold.articles.yaml` that fails when an article has an empty title. Rebuild and find it in the output.

### Lesson 4. Semantic layer and ontology (`3-semantics/`)

**Concept.** Tables do not show meaning. `EventRootCode = 14` means *Protest*, the theme `ECON_INFLATION`
belongs to *Economy*, `EG` is *Egypt* in *Middle East & North Africa*. These meanings are written **once**:
`ontology.yaml` (9 classes, 10 relationships, 20 CAMEO codes, 8 metrics), `domains.yaml` (7 news domains from
GKG themes), `regions.yaml` (198 countries in 8 regions).

- **Open:** `3-semantics/README.md`, `domains.yaml`, `regions.yaml` (read the comments).
- **Try:** in the app, **Academy -> Project map** -> "Look up a word the way the agent does" (or **Academy -> Ontologies & semantic model**). Type `protest` or `technology`.
- **Notice two lessons learned on real data:**
  - *The Norway problem.* YAML reads `NO` as `false`. Unquoted, Norway fell into region "Other", and the check `gold.dim_country.few_unknown_regions` caught it. Always quote codes.
  - *The ICT theme bundle.* GDELT tags any page with a website on it with broad ICT themes, so recipe pages looked like Technology. Technology now uses only specific themes, with `min_hits: 1`.
- **Further:** `3-semantics/build.py` (`python run.py semantics`) generates OWL, pages for
  [Unity Ontology](https://docs.databricks.com/unity-ontology/) (renamed from Genie Ontology in December 2026) and
  Unity Catalog metric views. It also calls `export_owl.py`, which writes `generated/gdelt_ontobricks.ttl` (OWL with
  the Unity Catalog table behind each class) and `generated/gdelt_r2rml.ttl` (R2RML mapping) for
  [OntoBricks](https://github.com/databrickslabs/ontobricks). `python 3-semantics/auto_ontology.py` profiles the
  warehouse and proposes candidate classes and relations with their support counts in
  `generated/auto_ontology_candidates.yaml`, marked `needs_human_review`: it never writes `ontology.yaml`.
  `auto-ontology/` shows how [NVIDIA auto-ontology](https://github.com/NVIDIA/auto-ontology) drafts an ontology
  that a human then reviews. The export and the offline candidates have unit tests; the Databricks steps (Unity Ontology,
  OntoBricks) and NVIDIA auto-ontology are not yet run.
- **Exercise:** add the synonym `sit-in` to CAMEO code `"14"` in `ontology.yaml`. Then run `python run.py ask "sit-in per day in Israel"`.

### Lesson 5. Agentic AI: the harness (`5-agents/`, `src/pulse/agents/harness.py`)

**Concept.** An agent is a model + a briefing + tools, in a loop. The model only **asks** for tool calls;
the harness decides. Every tool has a risk level: `READ` runs, `WRITE` only touches `sandbox/`, `EXTERNAL`
waits for a human. The SQL guard allows one `SELECT` on `gold.*` tables, capped at 200 rows. Tool output is
fenced as untrusted data. Every step goes into a trace.

- **Open:** `src/pulse/agents/harness.py` (189 lines, the whole loop), `5-agents/README.md`, `5-agents/prompts/analyst.md`.
- **Try:** `python run.py ask "latest technology news in Egypt"`. The trace shows:

  ```text
  -> lookup_ontology (READ, ok) {"term": "Technology"}
  -> lookup_ontology (READ, ok) {"term": "article count"}
  -> search_news (READ, ok) {"keyword": "", "domain": "Technology", "region": "", "country": "Egypt", "days": ""}
  -> run_sql (READ, ok) {"sql": "SELECT published_date, COUNT(DISTINCT article_id) AS article_count ..."}
  ```
  The answer says "20 matching articles", lists headlines, the formula used, the sources, and the caveat.
- **Notice:** citations come from the tool results (`trace.cite`), not from the model's memory. The metric formula comes from the ontology.
- **Exercise:** read `guard_sql` and predict which of these it refuses: `SELECT * FROM silver.events`, `WITH t AS (SELECT * FROM gold.dim_country) SELECT * FROM t`, `SELECT 1; DROP TABLE x`. Check with `5-agents/evals/cases.yaml`.

### Lesson 6. Multi-agent: supervisor and worker

**Concept.** The briefing agent is a **supervisor**. It cannot query data. It asks the data for its date
window, delegates self-contained questions to the analyst (a fresh sub-agent that sees only the question),
and saves the briefing with a `WRITE` tool.

- **Open:** `briefing_tools` in `src/pulse/agents/team.py`, `5-agents/prompts/briefing.md`.
- **Try:** `python run.py brief`, or the app page **Daily briefing**. The offline run makes 11 `ask_analyst` calls and writes `sandbox/briefing-2026-12-20.md`.
- **Notice:** the briefing is dated by the **data** (`get_data_window`), not by today's date.
- **Exercise:** why must each delegated question name the region and the domain? (Hint: what does the sub-agent see?)

### Lesson 7. Reliability: chaos lab, ops agent, runbooks (`8-ops/`)

**Concept.** A data product is done when it fails safely. The chaos lab breaks a **copy** of a file in one of
5 ways. A named check catches each fault. The pipeline-ops agent collects evidence, reads the runbook, writes
a fix proposal and asks before re-loading.

- **Open:** `8-ops/README.md`, `8-ops/runbooks/corrupt_file.md`, `src/pulse/ops/chaos.py`.
- **Try:**

  ```text
  $ python run.py chaos corrupt_zip
  broke 20261220180000.export.CSV.zip with corrupt_zip ...  -> ingest.no_corrupt_files
  checks failing now: ['ingest.no_corrupt_files']
  $ python run.py triage            # answer n: reingest_file (EXTERNAL, declined), nothing changes
  $ python run.py triage --yes      # reingest_file (EXTERNAL, ok) ... Quality checks passing now: 164/164.
  $ python run.py chaos clear
  ```
  Or use the app page **Chaos lab + Ops** with its Approve and Decline buttons.
- **Notice:** the default answer at the approval gate is "no". A piped run with no keyboard also answers "no".
- **Exercise:** try `python run.py chaos duplicate_flood`. Which check warns, and why do the silver counts stay correct?

### Lesson 8. Scale: the Databricks port (`7-platforms/databricks/`)

**Concept.** If specs, contracts and semantics are files, the platform is a detail. The Databricks track
reuses `src/pulse/`, `2-contracts/`, `3-semantics/` and `data/sample/` unchanged, and adds a Lakeflow pipeline
(Auto Loader streaming tables, materialized views, expectations), Unity Catalog, two metric views, an AI/BI
dashboard and a Genie space.

- **Open:** `7-platforms/databricks/README.md` (deploy steps and the DuckDB-to-Databricks mapping table), `databricks.yml`.
- **Try (needs a workspace):** `databricks bundle deploy`, then `databricks bundle run gdelt_pulse_job`.
- **Notice:** "expectations prevent, contracts detect". Lakeflow drops bad rows while loading; the contract checks run afterwards in `notebooks/20_quality.py`. The code generates 102 checks for Databricks today; the recorded runs passed 101/101, because they ran before `silver.articles.no_injected_instructions` was added.
- **Exercise:** compare `4-pipelines/duckdb/20_silver.sql` with `7-platforms/databricks/pipeline/02_silver.sql`. List the three function names that differ.

---

## 5. The News Hub app

`python run.py` opens it. The bar at the top of every page switches the language (English, العربية, Deutsch; Arabic reads
right to left) and the theme (system, light, dark); both choices stay in the URL, so links and reloads keep them.
The sidebar has four groups: **News** (7 pages), **Agents** (3), **Trust** (2) and **Academy** (11). The interactive
charts (graphs, treemaps, Sankey flows, heat maps; hover for details, click to drill) use ECharts through one helper,
`6-apps/newsroom/charts.py` (`streamlit-echarts`, bundled, works offline).

| Page | What you see | Lesson |
|---|---|---|
| **Latest news** | the reader: category tabs with counts, subcategory chips, search, region and time window; one card per story (headline = link, outlet, time ago, country, topic, "+N outlets"), grouped by day, Load more; "Trending now" and a small map that filter the feed | data product, semantic layer |
| **Explore the news** | a treemap category -> subcategory -> country -> story (click to drill down, breadcrumb to drill up, details and related stories below); people, organisations and themes as tag bubbles with trend arrows: a tag filters this page and Latest news | data product, analytics |
| **Knowledge graph** | the news as a network of topics, subtopics, countries, people, organisations and outlets, linked when the same articles mention both; hover, click to drill through to the stories, focus on one node, search | ontology, knowledge graph |
| **World map** | bubbles per country for 7 days, 30 days or 6 months: size = share of the news, colour = change vs the period before; click a country for its latest stories, its share over time and its topic mix (a sunburst); a treemap of regions and countries that drills down | semantic layer |
| **Trends** | bubbles of share vs change, an interactive heat map of topic x day (or week) whose cells drill through to their stories, the biggest movers, for 7 days, 30 days or 6 months; categories or the subcategories of one | analytics engineering |
| **Outlook (forecast)** | topics expected to grow or fade in the next 4 weeks, a movers bar chart, one topic's weekly share with the forecast and a 95% band, every topic in a table, and how the method works | predictive analytics |
| **Events radar** | CAMEO event types, a Sankey of who does what to whom (actor country -> event type -> actor country), conflict share by country, events per day by region, protest radar, the source articles behind the events | ontology (CAMEO) |
| **Ask the analyst** | chat with the read-only agent, example questions, the full trace (tools, SQL, sources), a context inspector (what the model reads, layer by layer, stable vs changing), and the execution accuracy of the verified queries | agentic AI, context engineering |
| **Daily briefing** | the supervisor writes a briefing for the chosen scope; past briefings from `sandbox/` | multi-agent |
| **Chaos lab + Ops** | inject a fault and rebuild, run pipeline-ops, Approve or Decline its request | human in the loop |
| **Data trust** | a data-age (freshness) badge, contract results per contract and per layer, a lineage graph parsed from the pipeline SQL and coloured by check results, "Trace a failure" back to its source file, the ingest ledger, a Rebuild button | data contracts, lineage |
| **Data & agent lifecycle** | the data lifecycle as a Sankey of real row counts (files -> bronze -> silver -> gold -> pages and agents), the agentic development lifecycle as a ring with counts from the repository, and a matrix of how each agentic stage acts on each data stage | data engineering, agentic AI |

**Academy** (sidebar group): a self-study course on how this demo was built, for data professionals at every stage, in three languages. Pick
**My level** (🌱 beginner, 🌿 intermediate, 🌳 advanced): every concept is explained in three tabs, one per level, with
curated learning links and "Connected ideas" that jump to the related concept on another page. Diagram blocks link to
the section that explains them. Excerpts are read live from the repository files and every number is computed from the
warehouse, so the pages never go stale. Diagrams use Mermaid (loaded from a CDN; offline you see the diagram source).

| Academy page | What you see | Lesson |
|---|---|---|
| **Start here: how we built it** | the learning path (7 stops, about 2 hours), a roadmap and a concept map generated from the lessons, where AI, the ontology and the semantic model are used, 11 build steps with live excerpts | the whole journey |
| **Agentic data engineer roadmap** | nine stages from foundations to specs and teams as a clickable path, a self-check per stage, a skills radar, "Two books, one demo" (every chapter of *AI Engineering* and *Fundamentals of Data Engineering* mapped to the Academy), the labs as a checklist, and **My progress** for the whole Academy | learning path |
| **The two technical demos** | how the laptop demo (Streamlit, DuckDB) and the Databricks demo (Lakeflow, AI/BI, Genie) were built, step by step, with a map of what runs where; Databricks steps that have not run are marked "not yet run" | platforms |
| **Data engineering foundations** | 10 concepts (what data engineering is, sources and ingestion, medallion, modelling, batch vs streaming, idempotent and incremental loads with a full-vs-incremental race, quality, orchestration, platforms, history and forecast), live row counts, ingest ledger, lineage, ER diagram of gold | data engineering |
| **Ontologies & semantic model** | the semantic stack (taxonomy vs ontology vs semantic model vs knowledge graph), one article four ways, knowledge graph vs semantic layer, an interactive ontology graph, how `domains.yaml` classifies every article, a domain explorer and a classifier playground, metrics defined once, how the semantic layer grounds the agents, OntoBricks, Unity Ontology and NVIDIA Auto Ontology, automatic ontology construction with a human review gate | ontology, semantic layer |
| **Data contracts** | checks by kind and severity, a contract's YAML next to the SQL generated from it, expectations vs checks, chaos faults | data contracts |
| **Agentic data engineering** | agents that run the data product and coding agents that help build it: the loop, tools with risk levels, SQL guard and prompt-injection playgrounds, the approval gate, multi-agent, evals | agentic AI |
| **Harness and guardrails** | the office around the model: budgets, risk levels, approval without fatigue; prompt injection, the lethal trifecta and the Rule of Two (a live board of the three agents); guardrails at four checkpoints with a playground; real incidents; the OWASP Agentic Top 10 mapped to this demo; a poisoned-headline lab | agentic AI, security |
| **Requirements & spec-driven** | requirements basics, user stories (Given / When / Then), NFRs, traceability, GitHub Spec Kit vs the BMAD Method, the specs of this demo live, a user-story exercise | requirements engineering |
| **Project map** | the folders, the requirements, the metric formulas, an ontology lookup box | requirements engineering |
| **Quiz & discussion** | a final exam from every lesson's quiz (wrong answers link to the section to review), a searchable glossary in three languages, discussion questions, exercises by level, further reading | self-check |

Every Academy text, quiz, glossary entry and exercise lives in `6-apps/newsroom/locales/<en|ar|de>/<page>.yaml`, so it can be edited and translated without Python.

**Learning progress.** Academy sections, learning links, labs, roadmap stages and book chapters have a checkbox.
`6-apps/newsroom/progress.py` turns the ticks into one weighted percentage (a concept counts more than a link): a
gauge in the Academy sidebar, a progress bar at the top of each Academy page, and a dashboard on the roadmap page
(gauge, bars per kind of item, a radar per skill area, a heat strip of the pages, next steps). Progress lives in the URL as one short parameter (`?p=...`), so a
reload or a shared link keeps it; nothing is sent to a server. `progress_ids.txt` freezes the order of the items, so
old links stay valid when new sections are added.

| Control | Values |
|---|---|
| Category tabs | All and the 7 domains from `domains.yaml`, each with its article count for the current choice |
| Subcategory chips | the subtopics of the chosen category (`subtopics` in `domains.yaml`), with counts |
| Search | free text over headlines, people and organisations (sent as a bound parameter) |
| Region | World (default) or one of the 8 regions in `regions.yaml`; a click on the map adds a country |
| Time window | last 24 hours, 3 days or 7 days, counted back from the newest article |
| Get latest news (sidebar) | downloads the newest GDELT files and rebuilds (at most every 10 minutes) |
| Agent mode (sidebar) | **Use Claude (live)** toggle, off by default |
| Language (top bar) | English, العربية, Deutsch; headlines and outlet names stay in their original language |
| Theme (top bar) | ◐ system, ☀ light, ☾ dark |
| My level (Academy) | beginner, intermediate or advanced: the tab each concept opens at |


### Editions: the AI & data hub and the hidden world hub

The public site shows the **AI & data edition**: only news about AI, agentic AI, data engineering, data platforms,
ontologies and related tech (chips, data centres, robotics, cyber security). The full **world edition**, everything
above, is still there, one setting away. Both read the same warehouse; the difference is one block in
[`3-semantics/editions.yaml`](3-semantics/editions.yaml).

| | AI & data edition (default) | World edition (hidden) |
|---|---|---|
| Open it | the normal link | add `?edition=world` to the link (kept while you move between pages), or set `PULSE_EDITION=world` |
| Articles | `gold.fct_articles.in_focus`: 4,851 articles (4,044 from GDELT on the sample week, 807 from the domain sources below) | `origin = 'world'`: the 10,019 articles of the world sample, unchanged |
| Trends, Outlook, World map | the Technology domain and its subcategories (history is daily counts per topic, not articles) | every domain |
| Events radar | hidden (CAMEO events have no topic) | shown |
| Language switcher | English, العربية | English, العربية, Deutsch |

- **`in_focus`** is set in the build from the focus rules in `editions.yaml`: keywords on the title and the URL (whole
  word upper-case "AI", "machine learning", "OpenAI", "Nvidia", "data center", "data platform", "knowledge graph",
  "ontology", "agentic"...) and a few specific GKG themes. 40 random matches read by hand: 39 clearly on topic.
- **More data for the focus edition.** The world sample keeps 1 row in 2 of 4 slots a day, so only 333 of its articles
  are on topic. `python run.py sample-focus` downloads one slot every hour of the same week (GKG only) and keeps only
  the rows that match the focus rules, at download time: 168 files, 5.1 MB in `data/sample_focus/`, 3,711 more articles.
- **German** is hidden from the switcher, not removed: every German text stays and is tested, `?lang=de` opens any page
  in German, and adding `de` to `languages:` shows it again.
- **Agents**: `search_news` and the briefing's data window follow the app's edition (the terminal and the evals use
  the world edition); free SQL (`run_sql`) reads the whole warehouse. Details and how to add an edition: [TECHNICAL.md](TECHNICAL.md#512-add-an-edition).

### Sources: more than GDELT in the AI & data edition

GDELT is world news coverage. For a course on agentic data engineering the AI & data edition also reads what
practitioners, vendors and researchers publish, from five free sources without keys, listed in
[`3-semantics/sources.yaml`](3-semantics/sources.yaml):

| Source (`source` column) | What | How it is fetched | In the edition |
|---|---|---|---|
| `rss` | 14 engineering and vendor blogs (Databricks, Snowflake, dbt, InfoQ, Data Engineering Weekly, AWS, Microsoft Fabric, OpenAI, DeepMind, NVIDIA, Hugging Face, Neo4j, MotherDuck) | RSS / Atom, one generic parser | every post |
| `hn` | Hacker News stories whose title says agentic, AI agents, LLM, MCP, DuckDB, ontology... (a points floor per query) | Algolia HN Search API | every story |
| `arxiv` | new papers in cs.DB, cs.MA, cs.IR and cs.AI (agents, knowledge graphs, ontologies, data pipelines) | arXiv API, 1 request per 3.5 s | every paper |
| `hf_papers` | Hugging Face Daily Papers with 10+ upvotes (linked to their arXiv page) | one request per day | every paper |
| `gdelt_doc` | 8 fixed keyword searches over all GDELT news ("agentic AI", "data engineering", Databricks / Snowflake...) | GDELT DOC 2.0 API, 1 request per 10 s | only rows that pass the focus rules (keyword search is noisy). **Not in the committed sample yet**: GDELT answered HTTP 429 for over an hour on 2027-01-01; run `python run.py sources gdelt_doc` later |

- **Fetch** (laptop, needs internet): `python run.py sources` writes one small JSON file per feed or query to
  `data/sample_sources/` (committed, under 1 MB), then `python run.py build` loads them. `--days 7` fetches the last
  7 days instead of the sample window (17 to 30 December 2026); `python run.py sources hn` fetches one kind. The app
  never calls these APIs.
- **Stored**: title, link, time, outlet, author, tags and at most 300 characters of the publisher's own description.
  Never the article text. All of it is untrusted text: the prompt-injection checks and the agents' fence still apply.
- **One table**: the rows join `silver.articles` and `gold.fct_articles` with a `source` column, primary domain
  Technology and a Technology subcategory from keyword rules. One article per URL across sources (GDELT wins, then the
  priority in `sources.yaml`), so the **world edition is unchanged** (10,019 articles, tested).
- **On screen**: a small badge on each card ("Hacker News · 312 points", "arXiv", "Databricks blog"; the HN and HF
  badges link to the discussion) and source pills on the news pages (All · GDELT news · Blogs · Hacker News · Papers).
- **Checks**: `2-contracts/sources.yaml` (valid URLs and titles, known sources, summaries of 300 characters or less, one
  row per URL, the world edition GDELT only, failed fetches). The Academy page *Data engineering foundations* has a
  section "Many sources, one table". Details: [TECHNICAL.md](TECHNICAL.md#25-domain-sources-sourcespy).

---

## 6. From the slide to the files

| Slide component | What it is here | Where | Number to remember |
|---|---|---|---|
| GDELT 2.0 feed | Events + GKG, worldwide, every 15 minutes | `src/pulse/core/gdelt.py`, `fetch.py` | 61 + 27 columns; 56 sample files |
| Portable lakehouse | the same bronze / silver / gold on DuckDB and Databricks | `4-pipelines/`, `7-platforms/databricks/pipeline/` | 5 schemas, 37 tables |
| Semantic layer + CAMEO ontology | metrics, domains, subcategories, regions, event codes, written once | `3-semantics/` | 8 metrics, 7 domains, 34 subcategories, 20 CAMEO codes, 198 countries |
| Quality contracts | YAML contracts that generate SQL checks | `2-contracts/`, `src/pulse/contracts/quality.py` | 11 contracts, 164 checks |
| Three agents | analyst, briefing supervisor, pipeline-ops | `src/pulse/agents/team.py`, `5-agents/` | 14 tools, 39 eval cases |
| Chaos lab | six faults, each caught by a named check | `src/pulse/ops/chaos.py`, `8-ops/runbooks/` | 6 faults, 8 runbooks |
| 1 command | build if needed, open the app | `run.py` | `python run.py`, fresh build about 9 s |
| Specs trail | constitution -> spec -> plan -> tasks -> traceability | `1-specs/` | 10 principles, 34 FR, 10 NFR, 14 decisions |

---

## 7. Status and honesty

**Tested, offline, on a laptop**

| What | How | Result |
|---|---|---|
| Unit and UI tests | `python -m pytest tests -q` | 625 passed (52 agents, 36 app, 46 editions, 450 translations and links, 22 pipeline, 19 sources), about 6 min |
| Agent behaviour evals | `python run.py evals` | 39/39 pass (21 agent cases, 8 SQL-guard cases, 10 verified queries: execution accuracy 10/10) |
| Data contracts | `python run.py build` | 164/164 checks pass on the sample |
| Chaos loop | `chaos corrupt_zip` -> `triage` -> `triage --yes` -> `chaos clear` | fails, declines, fixes, 164/164 again |
| Lint and types | `ruff check`, `mypy src` | clean (mypy: 31 source files) |

**Not tested**

- The **Databricks track** ran end to end on Databricks Free Edition on 2026-12-30 and 2026-12-31 (101/101 checks).
  The code now generates 102 checks for Databricks (the prompt-injection check came later); that run has not happened yet.
  It does not have the new subcategories, trends and forecast yet (task T65): its job skips `gold.trends.yaml`.
  The AI/BI dashboard and Genie were not checked by eye. The Academy page **The two technical demos** marks every
  Databricks step that has not run as "not yet run".
- **OntoBricks, Unity Ontology and NVIDIA auto-ontology** steps are written but not yet run. Offline, tests check the
  structure of the OntoBricks files (they also parse them as Turtle when `rdflib` is installed, which the default
  setup does not do) and run `auto_ontology.py` on a small warehouse. Known bug before the first run: see
  [TODO.md](TODO.md) (Unity Ontology pages send a domain name where the API wants a domain id).
- **Live mode** (Claude) is not part of the tests or evals: they use the scripted planner on purpose.

**About the data**

- GDELT is machine-coded news **coverage**, not ground truth. Places can be wrong, stories duplicated, actors
  mis-coded. Every agent answer repeats this caveat.
- The committed sample covers **2026-12-24 to 2026-12-30**, one 15-minute slot every 6 hours (28 slots x 2 feeds).
  It keeps **a fixed 1 row in 2, the same for every country**, so shares are fair and totals are half of the real ones.
  Use **Get latest news** in the app, or `python run.py build --online 8`, for full, current files.
- **History** (2026-06-27 to 2026-12-23) is stored as daily counts in `data/history/` (about 1 MB), made once by
  `python run.py history` from 1 GDELT slot a day through the same pipeline. Trends use shares, not counts.
- The **Outlook** forecasts news attention, not events, with a simple, explainable method (Holt's damped trend).
- The offline planner is **not AI**. It understands the question shapes listed in `5-agents/README.md`.

---

## 8. Links

- GDELT project and codebooks: https://www.gdeltproject.org/data.html
- Spec Kit: https://github.com/github/spec-kit
- BMAD Method: https://docs.bmad-method.org/
- Open Data Contract Standard (ODCS): https://bitol-io.github.io/open-data-contract-standard/
- NVIDIA auto-ontology: https://github.com/NVIDIA/auto-ontology
- OntoBricks (Databricks Labs): https://github.com/databrickslabs/ontobricks
- Unity Ontology docs: https://docs.databricks.com/unity-ontology/
- Claude `ant` CLI quickstart: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
