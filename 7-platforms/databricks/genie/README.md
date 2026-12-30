# Genie space: ask the news in plain English

> **Status:** written for Databricks Free Edition / serverless, **NOT yet tested on a workspace.**
> The example SQL without `MEASURE()` was run on the local DuckDB warehouse (same gold tables).
> The `MEASURE()` queries and the payload itself have never run on Databricks.

## What Genie is, and why it fits here

A **Genie space** (now also called a Genie Agent) is a chat box over a small set of Unity Catalog
tables. You ask "what is the latest technology news in Egypt?" and Genie writes SQL, runs it on a
SQL warehouse, and shows the rows. Genie is only as good as the context you give it. This folder
holds that context as files, so it is reviewed like code:

| File | What it holds | Genie surface |
|---|---|---|
| `instructions.md` | the rules: domains, countries (FIPS), regions, what "latest" means, the caveat | General instructions (the one `text_instructions` block) |
| `example_queries.sql` | 8 commented example queries, one per question shape | Example SQL queries |
| `genie_agent.json` | everything above plus tables, column descriptions, synonyms, joins and sample questions, as one `serialized_space` (version 2) payload | the whole space, for the CLI |

## Two semantic ideas Genie must get right

1. **Metric views own the formulas.** `gold.mv_events` and `gold.mv_articles` are generated from
   `3-semantics/ontology.yaml` (see `3-semantics/generated/metric_view.sql`). Genie writes
   `MEASURE(conflict_share)` and can't get the formula wrong, so the dashboard, Genie and the agents give
   the same number.
2. **The bridge answers "any domain".** One article can be about Politics *and* Economy. A metric
   view join must be many-to-one, so `mv_articles` only knows the **primary** domain. For "news that
   mentions technology", Genie must join `gold.bridge_article_domain`. The same goes for
   countries: `gold.bridge_article_country` gives "mentions Egypt", and `primary_country_fips` gives "mainly about Egypt".
   `instructions.md` spells out the rule, and examples 1 to 3 show it.

## Option A: create it by clicking (recommended for class)

1. Run the job first (`databricks bundle run gdelt_pulse_job`), so the gold tables, `meta.dq_results`
   and both metric views exist.
2. In the workspace sidebar, open **Genie**, then **+ New**.
3. **Warehouse:** pick the serverless warehouse (on Free Edition: *Serverless Starter Warehouse*).
4. **Data:** add these 8 tables and 2 metric views from catalog `iti_gdelt` (or your catalog):
   `gold.fct_articles`, `gold.bridge_article_domain`, `gold.bridge_article_country`, `gold.dim_country`,
   `gold.dim_domain`, `gold.dim_cameo_root`, `gold.fct_event_sources`, `meta.dq_results`,
   `gold.mv_articles`, `gold.mv_events`.
5. **Title:** `GDELT Pulse News Desk`. **Description:** "Worldwide news coverage from GDELT, focus on Egypt and MENA:
   articles by domain, country and region, event metrics, data trust."
6. **Instructions** tab, **General instructions:** paste the content of `instructions.md`.
7. **Instructions** tab, **SQL queries:** add each query in `example_queries.sql` with its question as the title.
8. **Joins** (optional, Genie usually infers them): add the 8 joins listed in `genie_agent.json` → `join_specs`
   (all many-to-one, for example `fct_articles.primary_country_fips = dim_country.country_fips`).
9. **Settings, sample questions:** add the 10 questions from `genie_agent.json` → `config.sample_questions`.
10. Ask the sample questions. Check every answer against the SQL Genie shows (click *Show code*).

## Option B: create it with the CLI

Genie spaces are **not** a bundle resource (the DABs docs have no `genie_space` type). Keep the payload
in git and create the space with the CLI. Read `genie_agent.json` before you run it: the space you
create is live for everyone who can open it.

```bash
# 1. Your catalog is not iti_gdelt? Make a copy with your catalog name (here: workspace)
sed 's/iti_gdelt\./workspace./g' genie_agent.json > genie_agent.local.json

# 2. Find the warehouse id and make a folder for the space
databricks warehouses list
databricks workspace mkdirs /Workspace/Users/<you>/genie_spaces

# 3. Create the space (the warehouse id and the payload are positional arguments)
databricks genie create-space <WAREHOUSE_ID> "$(jq -c . genie_agent.local.json)" \
  --title "GDELT Pulse News Desk" \
  --description "Worldwide news coverage from GDELT, focus on Egypt and MENA" \
  --parent-path /Workspace/Users/<you>/genie_spaces \
  -o json | jq -r '.space_id'

# 4. Later edits: update-space REPLACES the whole space with the file
databricks genie update-space <SPACE_ID> --serialized-space "$(jq -c . genie_agent.json)"
```

The API checks the payload strictly. Every id is 32 lowercase hex characters, id lists are sorted, and
text fields are arrays. The file was generated so that these rules hold. If you edit it by hand,
keep them.

## Link the space to the dashboard ("Ask Genie" button)

Put the space id in `7-platforms/databricks/dashboard/gdelt_news_hub.lvdash.json`:

```json
"uiSettings": {
  "genieSpace": {"isEnabled": true, "overrideId": "<SPACE_ID>", "enablementMode": "ENABLED"}
}
```

Then run `databricks bundle deploy` again. Readers of the dashboard can now ask follow-up questions in plain English.

## Teaching notes

- **Requirements to context:** each sample question is a user requirement. Each example query
  shows that the data can answer it. When Genie gets one wrong, fix the *context* (instructions, synonyms,
  examples). Don't fix the data.
- **A real finding on the sample data:** "latest technology news in Egypt" returns some off-topic
  articles (for example an ECB interest-rate story). The cause is the GKG themes, which tag broadly; the SQL
  is fine. This shows that domain rules (`3-semantics/domains.yaml`) are a hypothesis to test. An
  optional upgrade is `ai_classify` on titles (see `7-platforms/databricks/README.md`).
- **Not tested:** the payload has never been sent to the API, and the `MEASURE()` examples (5 to 7 in
  `example_queries.sql`) need the metric views on Databricks.
