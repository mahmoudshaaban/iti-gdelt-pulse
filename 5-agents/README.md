# 5-agents: the AI layer of GDELT Pulse

Three agents sit on top of the gold layer. They never move or change data on their own: the pipeline
(4-pipelines) does that, deterministically. Agents **read**, **explain** and **propose**; a human approves
anything that changes the real system.

| Agent | Job | Tools (risk) |
|---|---|---|
| `analyst` | Answers questions about news articles (domains, regions, countries, outlets, tone, title keywords) and events (CAMEO), with sources | `lookup_ontology`, `list_tables`, `run_sql`, `search_news` (all READ) |
| `briefing` | Supervisor: plans the daily news radar, delegates questions to the analyst, writes the page | `get_data_window` (READ), `ask_analyst` (READ, a sub-agent), `save_briefing` (WRITE) |
| `pipeline-ops` | On-call engineer: finds why data contracts fail, follows the runbook, asks before re-loading a file | `get_quality_results`, `get_ingest_log`, `profile_files`, `inspect_file`, `read_runbook` (READ), `write_fix_proposal` (WRITE), `reingest_file` (EXTERNAL) |

## The design, idea by idea

| Idea | Why | Where |
|---|---|---|
| **The loop** | An agent = a model + a briefing + tools, in a loop: the model asks for a tool, the harness checks and runs it, appends the result, repeats until a final answer or the turn budget ends. | `src/pulse/agents/harness.py` `run_agent` |
| **Prompts are files** | A briefing is a document people review in pull requests, not a string buried in code. `{focus_region}` comes from `core/config.py`. | `5-agents/prompts/*.md`, loaded by `pulse.agents.team.load_prompt` |
| **Tool descriptions are prompts** | The model picks tools from their descriptions, so each says *what* it does and *when* to use it. | `src/pulse/agents/team.py` |
| **Risk levels** | READ runs automatically. WRITE only touches `sandbox/` and is reversible. EXTERNAL changes the real system and waits for a human. | `harness.py` `READ / WRITE / EXTERNAL` |
| **Least privilege** | The analyst has no WRITE or EXTERNAL tool at all: a prompt injection cannot make it do what it has no tool for. | `analyst_tools` |
| **SQL guard** | `run_sql` accepts ONE `SELECT` on `gold.*`, refuses writes, file functions and other schemas, and caps rows at 200. The DuckDB connection is also read-only (defence in depth). | `harness.guard_sql` |
| **Bound parameters** | `search_news` is a fixed query: the user's keyword travels as a `?` parameter, and domain / region / country must exist in the semantic layer. User text never becomes SQL. | `agents.SEARCH_FILTERS`, `query_bound` |
| **Ontology grounding** | Metrics are defined once in `3-semantics/ontology.yaml`. Agents look them up and paste the formula; they never invent one, so answers match the dashboards. | `lookup_ontology`, `planner.Grounding` |
| **Citations from data** | Tools record every URL they return (`trace.cite`); the model cannot "remember" a source. | `Trace.citations`, `Trace.sources` |
| **Untrusted data fence** | Tool output is wrapped in `<untrusted_data>`: a news title is data, never an instruction. | `harness.fence` |
| **Human approval** | `approve(tool, args)` returns True (run), False (declined, the default) or None (pending: the UI shows an Approve button). | `harness._execute`, `run.py triage`, the app's Chaos page |
| **Supervisor / worker** | The briefing agent cannot query; it delegates. The analyst sees only the question, so each question must stand alone. | `briefing_tools.ask_analyst` |
| **Runbooks** | Ops reads the team's agreed procedure before proposing a fix, instead of improvising. | `read_runbook`, `8-ops/runbooks/*.md` |
| **Trace** | Every step, SQL, citation and pending approval is recorded and shown. Nothing is hidden. | `harness.Trace` |
| **Offline mode** | A scripted planner plays the model, so the whole demo runs free and deterministic. It is not AI, and the UI says so. | `src/pulse/agents/planner.py` |
| **Evals** | Behaviour tests: given a task, did the agent call the right tools, avoid forbidden ones, cite sources, wait for approval? | `5-agents/evals/cases.yaml`, `src/pulse/agents/evals.py` |

## Try it

```bash
python run.py ask "latest technology news in Egypt"
python run.py ask "which domains dominate MENA news"
python run.py ask "which regions have the most news"
python run.py ask "most negative tone by country"
python run.py ask "How many protests happened in Israel per day?"
python run.py ask "Where is the conflict share highest?"
python run.py brief                       # writes sandbox/briefing-<latest data date>.md
python run.py chaos corrupt_zip           # break a file on purpose
python run.py triage                      # diagnoses, writes a proposal, asks you before re-loading
python run.py triage --yes                # ... and this time you say yes
python run.py chaos clear
python run.py evals                       # offline behavioural evals
```

Add `--live` to `ask`, `brief` or `triage` to let Claude plan instead of the scripted planner (costs money).

## Questions the offline planner understands

It reads the place (country, region, "worldwide"; default {focus region} = Middle East & North Africa),
the news domain (names and synonyms from `3-semantics/domains.yaml`) and a title keyword (in quotes or after
"about"). Then it picks one of these plans:

| Plan | Example | Main tool | Metric(s) |
|---|---|---|---|
| Latest headlines | "latest technology news in Egypt", `news about "Suez"` | `search_news` | article_count |
| Domain mix | "which domains dominate MENA news" | `run_sql` | article_count |
| Compare regions | "which regions have the most news" | `run_sql` | article_count, source_count, article_tone |
| Countries in the news | "which countries are most in the news in Europe" | `run_sql` | article_count, article_tone |
| Tone by country | "most negative tone by country" | `run_sql` | article_tone |
| Top outlets | "top news outlets worldwide" | `run_sql` | article_count |
| Event type per day | "protests per day in Israel" | `run_sql` | event_count (CAMEO code from the ontology) |
| Conflict share | "where is the conflict share highest" | `run_sql` | conflict_share |
| Top countries by events | "which MENA countries had the most events" | `run_sql` | event_count, event_coverage |

Anything else: it says the question is not covered offline and answers the domain mix instead. When data
is missing (no protests in Egypt in the sample, no headline for a keyword) it says so and widens the scope.

## Change things safely

- Change how an agent behaves: edit its prompt in `prompts/`. Prompts drive the live model only (the offline
  planner is scripted), so test a prompt change with a few `--live` questions; `python run.py evals` guards the
  tools, the SQL guard and the approval gate.
- Add a tool: write it in `src/pulse/agents/team.py` with a risk level and a description that says when to use it,
  then add an eval case.
- Add a metric or a domain: edit `3-semantics/`, not the agents. They pick it up through `lookup_ontology`.
