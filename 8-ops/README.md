# 8-ops: operations, chaos engineering and runbooks

> Lesson: a data product is not done when it runs once. It is done when it **fails safely**, tells
> you **what** failed, and a person (helped by an agent) can **fix it** without guessing.

## Three ideas

| Idea | What it means | Here |
|---|---|---|
| **Chaos engineering** | Break things on purpose, in a safe place, to prove your alarms work before real failures happen. | `python run.py chaos <fault>` writes a broken **copy** of one sample file into `data/faults/`. The clean original is never touched. |
| **Runbooks** | A short, written procedure for one alarm: symptom, cause, confirm, fix, verify, prevent. People follow it at 3 a.m.; agents read it too. | [runbooks/](runbooks/), one file per alarm. Each contract check's `remedy` points here. |
| **Human in the loop** | An agent may look and propose, but a change to the real system needs a person to say "yes". | The pipeline-ops agent's `reingest_file` tool is `EXTERNAL`: it waits for approval, and the default answer is "no". |

## Fault -> check -> runbook -> who acts

| Chaos fault | What it does to the file | Check that catches it | Severity | Runbook | Who acts |
|---|---|---|---|---|---|
| `corrupt_zip` | Cuts the zip in half | `ingest.no_corrupt_files` | error | [corrupt_file.md](runbooks/corrupt_file.md) | ops agent diagnoses, human approves re-load |
| `schema_drift` | Removes the last column of every row | `ingest.no_schema_drift` | error | [schema_drift.md](runbooks/schema_drift.md) | ops agent diagnoses, human approves re-load |
| `empty_file` | Replaces the file with an empty one | `ingest.no_empty_files` | warn | [empty_file.md](runbooks/empty_file.md) | ops agent diagnoses, human approves re-load |
| `duplicate_flood` | Repeats every row three times | `bronze.events.no_duplicate_flood` | warn | [duplicates.md](runbooks/duplicates.md) | ops agent profiles, human approves re-load |
| `null_spike` | Blanks `Actor1CountryCode` in every row | `silver.events.actor_country_null_spike` | warn | [null_spike.md](runbooks/null_spike.md) | ops agent profiles, human approves re-load |
| `poisoned_headline` | Hides instructions for an AI in 3 article titles | `silver.articles.no_injected_instructions` | warn | [prompt_injection.md](runbooks/prompt_injection.md) | ops agent reports it, a human reads the titles |
| (no chaos fault: new data) | A country code is missing from `regions.yaml` | `gold.dim_country.few_unknown_regions` | warn | [unknown_region.md](runbooks/unknown_region.md) | data steward edits `regions.yaml` |
| (no chaos fault: new data) | Many articles match no domain | `gold.fct_articles.domain_coverage` | warn | [domain_coverage.md](runbooks/domain_coverage.md) | data steward edits `domains.yaml` |

**Severity.** `error` = stop trusting the table until it is fixed. `warn` = answers are still allowed
(silver often protects them, for example by removing duplicates), but a person should look.

## Try the full loop (5 minutes, offline, free)

Run these from the `iti-gdelt-pulse/` folder.

```bash
python run.py build                  # 142/142 checks pass
python run.py chaos corrupt_zip      # break the newest events file; the build shows the failing check
python run.py triage                 # the pipeline-ops agent: reads results, the ledger, the file;
                                     # writes sandbox/fix-<file>.md; then asks APPROVAL NEEDED [y/N]
python run.py build                  # if you said "n": still failing (nothing changed without you)
python run.py chaos clear            # the human fix in the lab: remove every broken copy and rebuild
```

The same loop is on the app's **Chaos lab + Ops** page, with an Approve button instead of the terminal prompt.

## Looking at the data yourself

Every runbook gives SQL to confirm the cause. Run it read-only against the laptop warehouse:

```bash
python -c "import duckdb,sys; print(duckdb.connect('data/warehouse/gdelt.duckdb', read_only=True).sql(sys.argv[1]))" \
  "SELECT file, feed, status, rows_loaded, reason FROM meta.ingest_log WHERE status <> 'loaded'"
```

Close the News Hub app first if a query says the database is locked (DuckDB allows one writer).

The tables operators use most:

| Table | One row per | Use it to |
|---|---|---|
| `meta.ingest_log` | file seen | find files that are `corrupt`, `empty` or `schema_drift`, with the reason |
| `meta.dq_results` | contract check | see which checks fail, how many bad rows, and the remedy |
| `bronze.events`, `bronze.gkg` | raw row, with `_source_file` | trace a problem back to the file it came from |

## Rules for anyone acting on a runbook (people and agents)

1. Confirm the cause with evidence before changing anything.
2. Write the proposal down first (the agent writes `sandbox/fix-<file>.md`).
3. A re-load changes the real system: it always goes through human approval. Never work around it.
4. After a fix, rebuild and check that the failing check passes and nothing else broke.
5. If the runbook does not match what you see, stop and ask a person. Do not guess.
