# GDELT Pulse constitution

> Spec Kit step: `/speckit-constitution`. Version 1.0.0.

A constitution is the short list of rules that **every** feature must obey. Specs, plans and tasks
can change every week; these rules change rarely, and only on purpose. A plan that breaks a rule
must say which rule, why, and what replaces it.

| # | Principle | What it means in practice | Where you can see it |
|---|---|---|---|
| 1 | **Evidence over opinion** | Every number an agent reports comes from a SQL query on gold, and the answer shows that query and links to the source articles. No evidence means "the data does not cover this", never a guess. | `src/pulse/agents/team.py` (analyst), `gold.fct_event_sources.source_url` |
| 2 | **Meaning is written once** | Business words (domain, region, "protest", "conflict share") are defined in `3-semantics/` and nowhere else. Pipelines, agents, the app and Databricks read them from there. | `3-semantics/ontology.yaml`, `domains.yaml`, `regions.yaml` |
| 3 | **Contracts first** | Every table has a data contract in `2-contracts/`. The checks generated from the contracts run on every build, and the results are stored in `meta.dq_results`. | `src/pulse/contracts/quality.py`, `python run.py contracts` |
| 4 | **Raw is never changed** | Bronze is an exact copy of the source file (every column as text) plus the file it came from. Cleaning happens in silver, never in bronze. | `src/pulse/pipelines/ingest.py`, `2-contracts/bronze.*.yaml` |
| 5 | **Re-runs are safe, failures are values** | Running the pipeline twice gives the same result (idempotent). A bad file becomes a row in `meta.ingest_log` with a status and a reason; it never crashes the run. | `meta.ingest_log`, `ingest.ingest_file` |
| 6 | **Agents read by default** | Every tool declares a risk: `READ` (no side effects), `WRITE` (only in `sandbox/`, reversible) or `EXTERNAL` (changes the real system, needs a human "yes"). The default answer to an approval request is "no". | `src/pulse/agents/harness.py`, `Context.approve` |
| 7 | **Untrusted text is fenced** | News text, file contents and tool output reach the model inside `<untrusted_data>` tags. They are data, never instructions. | `harness.fence` |
| 8 | **Free on a laptop, cloud and AI are opt-in** | `python run.py` works offline from the committed sample, with no account and no API key. Online data (`--online`), Claude (`--live`) and Databricks are switches you turn on. | `data/sample/`, `src/pulse/agents/planner.py` |
| 9 | **Simple beats clever** | Plain SQL and plain Python, short files, comments written for students. A full rebuild is preferred over clever incremental logic while the data is small. | `4-pipelines/duckdb/*.sql` |
| 10 | **Same logic on both engines** | DuckDB (laptop) and Databricks (cloud) run the same contracts, the same semantic layer and the same agents. Only the engine adapter changes. | `src/pulse/core/warehouse.py`, `7-platforms/databricks/` |

## Why these rules matter for an agentic data product

- Rules 1, 6 and 7 keep **agents** honest and safe: they cannot invent numbers, change data
  silently, or be hijacked by text inside a news article.
- Rules 2, 3, 4 and 5 are classic **data engineering** discipline: one definition per term,
  tested tables, an untouched raw copy, and pipelines you can re-run without fear.
- Rules 8, 9 and 10 make it **teachable**: every student can run it, read it, and move it to the cloud.

## Changing the constitution

1. Open a change that edits this file and bumps the version (1.0.0 -> 1.1.0 for a new rule, 2.0.0
   for a removed or reversed rule).
2. Update every spec, plan and task the change touches, in the same change.
3. A reviewer who is not the author approves it.
