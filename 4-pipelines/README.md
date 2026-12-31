# 4-pipelines: the medallion pipeline (bronze -> silver -> gold)

> Lesson: never jump from a raw file to a chart. Move data through layers, and let each layer do
> **one** job you can test: keep the raw copy, clean it, then shape it for questions.

## The flow

```text
data/**/*.zip ─► INGEST (src/pulse/pipelines/ingest.py) ─► BRONZE ─► 20_silver.sql ─► SILVER ─► 30_gold.sql ─► GOLD
                  │                                                           ▲
                  └─► meta.ingest_log (one row per file)     3-semantics/*.yaml ─► ref.* tables
```

`python run.py build` runs it all (`src/pulse/pipelines/build.py`): ingest, load `ref.*`, run the SQL files in name
order, then run every contract check from `2-contracts/` and store the results in `meta.dq_results`.

## The tables, layer by layer, for both feeds

| Layer | Job | Events feed (who did what to whom) | GKG feed (articles) |
|---|---|---|---|
| **meta** | Remember every file | `meta.ingest_log` (file, feed, status, rows_loaded, reason) | same table |
| **bronze** | Exact raw copy, every column as text, plus `_source_file` (lineage) | `bronze.events` (61 columns) | `bronze.gkg` (27 columns) |
| **silver** | Typed, cleaned, de-duplicated; lists unnested | `silver.events` (1 row per event) | `silver.articles` (1 row per article), `silver.article_themes` (article x theme), `silver.article_countries` (article x country), `silver.country_centroids` (map points) |
| **gold** | Star schema for questions; the **only** layer agents, the app and dashboards read | `gold.fct_events_daily` (day x country x event type), `gold.fct_event_sources` (1 row per event, with the URL to cite) | `gold.fct_articles` (1 row per article), `gold.bridge_article_domain`, `gold.bridge_article_country` |
| **gold dims** | Shared vocabulary, from `3-semantics/` | `gold.dim_cameo_root`, `gold.dim_country` | `gold.dim_domain`, `gold.dim_country` |

## Why each step exists

| Step | Where | Why |
|---|---|---|
| **Bronze stays raw** | `ingest.py` | If silver has a bug, you fix the SQL and rebuild from bronze. You never need to download again. Every row keeps `_source_file`, so any problem traces back to one file. |
| **Ledger + skip** | `ingest.py`, `meta.ingest_log` | A file with status `loaded` is skipped: re-running is safe (**idempotent**). A bad file becomes a row with a reason, never a crash. |
| **Split on TAB, no CSV parser** | `ingest.read_rows` | GDELT files have no quoting. A CSV parser treats quotes inside titles as special characters and breaks rows. |
| **Typing with `TRY_CAST`** | `20_silver.sql` | Turn text into numbers and dates. `TRY_CAST` gives NULL instead of failing, and the contracts count those NULLs. |
| **Empty text -> NULL** | `20_silver.sql` (`NULLIF(x, '')`) | GDELT writes missing values as empty strings; SQL tools expect NULL. |
| **De-duplicate with `ROW_NUMBER`** | `20_silver.sql` | The same event or URL arrives in several files. `ROW_NUMBER() OVER (PARTITION BY global_event_id ORDER BY date_added DESC)` keeps the newest version; `WHERE rn = 1` drops the rest. |
| **Keep web news only** | `20_silver.sql` | GKG `V2SourceCollectionIdentifier = '1'` is web news; other values are broadcasts and archives. |
| **Unnest lists (first normal form)** | `20_silver.sql` | `V1Themes` holds `'ECON_INFLATION;PROTEST;...'` in one cell. A list in a cell breaks **1NF**: you cannot join on it. `UNNEST(string_split(...))` gives one row per article x theme. |
| **Bridge tables (many-to-many)** | `30_gold.sql` | One article covers several domains and mentions several countries. A bridge holds one row per pair, so the fact stays at one row per article and nothing is double counted. |
| **Primary domain and country** | `30_gold.sql` | Simple charts need one value per article: the domain with the most theme hits (ties: order in `domains.yaml`), the most mentioned country. Use the bridges for "every article that mentions Egypt". |
| **Additive facts** | `30_gold.sql` (`fct_events_daily`) | Store `events`, `articles`, `tone_sum`, `goldstein_sum`. Sums roll up correctly to any level; averages are computed at query time (`SUM(tone_sum) / SUM(events)`). An average of averages is wrong. |
| **Reported date, not event date** | `30_gold.sql` | `Day` is when an event happened (it can be years ago); `DATEADDED` is when it was in the news. A news hub tracks today's coverage, so gold dates events by the reported day. |
| **Unknown codes still load** | `30_gold.sql` (`dim_country`) | A country missing from `regions.yaml` gets region `'Other'`, so no fact points to a missing dimension row. A contract warns about it. |
| **Full rebuild** | both SQL files | `CREATE OR REPLACE TABLE` on every run. With a small sample this is the simplest correct choice. |

## Try it

```bash
python run.py build                       # rows per layer and "checks_passed": "101/101"
python run.py build                       # again: "skipped": 56, same rows (idempotent)
```
Then read one file top to bottom: [duckdb/20_silver.sql](duckdb/20_silver.sql), then [duckdb/30_gold.sql](duckdb/30_gold.sql).

## The same pipeline on Databricks (Lakeflow)

The Databricks version lives in [../7-platforms/databricks/pipeline/](../7-platforms/databricks/pipeline/)
(`01_bronze.sql`, `02_silver.sql`, `03_gold.sql`). The SQL inside the `SELECT`s is nearly the same. What changes is
how tables are declared and who runs them:

| Idea | DuckDB (laptop) | Lakeflow Spark Declarative Pipelines (Databricks) |
|---|---|---|
| Run the steps in order | `src/pulse/pipelines/build.py` runs the SQL files by name | Lakeflow reads the table dependencies and orders them itself |
| Read each file once | `meta.ingest_log` skips `loaded` files | `STREAMING TABLE ... FROM STREAM read_files(...)` (Auto Loader keeps a checkpoint) |
| Zip files | Python opens the zip | Spark cannot read zip: `notebooks/10_stage_files.py` unzips to `.tsv.gz` in a volume and writes the ledger |
| Fixed raw schema | every column `VARCHAR` | `read_files(..., schema => '...', mode => 'FAILFAST')` |
| Silver and gold tables | `CREATE OR REPLACE TABLE` | `CREATE OR REFRESH MATERIALIZED VIEW` (refreshed incrementally when possible) |
| Rules inside the pipeline | none (checks run after the build) | `CONSTRAINT ... EXPECT (...) ON VIOLATION DROP ROW / FAIL UPDATE` |
| Rules after the build | `quality.py` with `2-contracts/*.yaml` | the same contracts, run by `notebooks/20_quality.py` |
| Parse dates | `TRY_STRPTIME(Day, '%Y%m%d')` | `CAST(try_to_timestamp(Day, 'yyyyMMdd') AS DATE)` |
| Drop a helper column | `SELECT * EXCLUDE (rn)` | `SELECT * EXCEPT (rn)` |
| Split a list into rows | `UNNEST(string_split(x, ';'))` | `explode(split(x, ';'))` |
| Schemas | `bronze`, `silver`, `gold` in one DuckDB file | the same names inside a Unity Catalog catalog |

**Expectations prevent, contracts detect.** Lakeflow expectations stop bad rows *while* loading; the contract
checks find what got through *after* loading. A production pipeline uses both.
