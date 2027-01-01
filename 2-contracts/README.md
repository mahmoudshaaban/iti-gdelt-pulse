# 2-contracts: data contracts, one per table

A **data contract** is a promise from the team that produces a table to everyone who uses it:
*this table exists, it has these columns, and these rules hold, or you will know.*
Here, a contract is one YAML file per table. Its layout follows the
[Open Data Contract Standard (ODCS) v3](https://bitol-io.github.io/open-data-contract-standard/),
simplified for teaching.

```yaml
id: silver.events                     # the table this contract is about
team: {owner: data-engineering, ...}  # who to call when it breaks
description: {purpose, usage, limitations}
schema:
  - name: silver.events
    properties:                       # the columns consumers rely on
      - {name: global_event_id, logicalType: integer, required: true, unique: true}
    quality:                          # extra rules, as SQL that counts bad rows
      - {id: ..., severity: error, query: "SELECT COUNT(*) AS bad FROM ...", remedy: ...}
```

## How contracts become checks

`src/pulse/contracts/quality.py` reads every file here and turns it into checks. Each check is a SQL query that
returns one number, `bad`. `bad = 0` means the check passes.

| Written in the contract | Check generated | Example id |
|---|---|---|
| the list of `properties` | every column exists in the table | `silver.events.schema` |
| `required: true` | no NULLs in that column | `silver.events.global_event_id.required` |
| `unique: true` | no duplicate values | `silver.events.global_event_id.unique` |
| a `quality:` item | runs as written | `silver.events.quad_class_valid` |

The same files run on both engines:
- **DuckDB** runs them in `python run.py build`.
- **Databricks** runs them in `7-platforms/databricks/notebooks/20_quality.py`.

A contract for tables that exist on one engine only says so with `engines: [duckdb]` (as `gold.trends.yaml`, `gold.editions.yaml` and `sources.yaml` do
until the Databricks pipeline builds those tables). The other engine skips it instead of failing it.

The results go to `meta.dq_results`. The app shows them, and the pipeline-ops agent reads them.

**Severity.** `error` means stop trusting this table. `warn` means a human should look; answers are still allowed.

## Rules for writing a check (so both engines can run it)

- Return one row with one column named `bad`.
- Use portable SQL only: `TRY_CAST`, `CASE`, `COUNT`, `LIKE`, sub-queries. No regex, no engine-only functions.
- Name tables as `schema.table`.
- Write the `remedy` for a tired engineer at 3 a.m. The pipeline-ops agent reads it too.

**Add a check:** add an item under `quality:` in the table's contract, then run `python run.py build`.
