# AI/BI dashboard as code: the GDELT Pulse News Hub (Databricks track)

> **Status:** deployed to Databricks Free Edition (2026-12-30); its data is verified, the rendering is not yet checked by eye.
> Every dataset query and every widget field was run on the local DuckDB warehouse (same gold tables,
> same column names). The JSON follows the structure of the `databricks-aibi-dashboards` skill, but it
> has never been rendered by Databricks. Expect to fix a widget or two the first time.

## What it is

One page to follow the news, instead of many sites and channels. The DuckDB track has the Streamlit app
(`6-apps/newsroom/`); on Databricks the same idea is an **AI/BI dashboard**, defined in one file:
`gdelt_news_hub.lvdash.json`. It is deployed by the bundle (`resources/dashboard.yml`), so it is reviewed,
versioned and redeployed like code.

| Page | What you see | Reads |
|---|---|---|
| **News Hub** | KPIs (articles, outlets, tone, latest day with trend), articles per day by domain, domain mix, domain reach, top outlets, latest headlines with clickable links | `gold.fct_articles`, `gold.bridge_article_domain`, `gold.dim_country` |
| **Events radar** | KPIs (events, conflict share, event tone), cooperation vs conflict per day, CAMEO event types, a world map, the most covered events with their source article | `gold.fct_events_daily`, `gold.fct_event_sources`, `gold.dim_country`, `gold.dim_cameo_root` |
| **Data trust** | contract checks passing/failing per layer, the ingest ledger, every check with its remedy | `meta.dq_results`, `meta.ingest_log` |
| **Filters** (global) | Date, Region, Country, Domain, Keyword in headline | applied to the News Hub and Events radar datasets |

## How the filters work (and the one teaching point)

Global filters are bound **per dataset** (one query per dataset in each filter widget), so one *Region*
filter drives both the news and the events pages. The *Data trust* datasets have no region or date column,
so the filters never hide a failing check.

**Domain:** the feed, the KPIs and the domain mix use each article's **primary** domain (one per article,
adds up to 100%, the same as the metric view `gold.mv_articles`). The *Domain reach* chart reads
`gold.bridge_article_domain` and counts **every** domain an article touches, so its bars add up to more than
the article count. That difference is the many-to-many lesson of the gold layer, made visible.

**Keyword:** a `filter-text-entry` with `contains`, case-insensitive, on the headline.

**Worldwide:** nothing is filtered to MENA. Pick *Middle East & North Africa* in the Region filter for the
Egypt/MENA focus, or leave it empty for the whole world (`online_files` > 0 in the job pulls the latest
worldwide files).

## Catalog and schema: why the SQL says `fct_articles`, not `iti_gdelt.gold.fct_articles`

The skill's rule: dashboard queries use bare names, and the deployment fills in the rest. `resources/dashboard.yml`
sets `dataset_catalog: ${var.catalog}` and `dataset_schema: gold`, so:

- `FROM fct_articles` becomes `<catalog>.gold.fct_articles`
- `FROM meta.dq_results` (two parts) becomes `<catalog>.meta.dq_results`

So the same JSON works with `--var catalog=workspace` on Free Edition. (`dataset_catalog`/`dataset_schema` need
Databricks CLI 0.281.0 or newer.) The warehouse comes from the bundle variable `warehouse_id`, which looks up
*Serverless Starter Warehouse* by name.

## Deploy and open

```bash
databricks bundle deploy                  # creates or updates the dashboard (draft)
databricks bundle run gdelt_pulse_job     # the tables must exist before the charts can show data
```

Then open **Dashboards → GDELT Pulse - News Hub**, check every page, and click **Publish**.
Optional: link the Genie space as an "Ask Genie" button by adding `uiSettings.genieSpace`
(`{"isEnabled": true, "overrideId": "<space id>", "enablementMode": "ENABLED"}`) to the JSON, see `../genie/README.md`.

## Changing it

Two ways, pick one per change:

1. **Edit the JSON** and run `databricks bundle deploy` again. Rules that break a dashboard if you forget them:
   every `queryLines` element ends with `\n`; widget `query.fields[].name` must equal the encoding `fieldName`;
   counters are `version: 2`, bar/line/pie `version: 3`, tables and filters `version: 2`; every row of the
   12-column grid adds up to width 12.
2. **Edit in the UI**, then pull the change back into the file:
   `databricks bundle generate dashboard --existing-id <id> --resource gdelt_news_hub --force`.

## Optional upgrade: AI-classified domains

Domains come from GDELT's machine themes (`3-semantics/domains.yaml`), and some articles are Unclassified
or land in a broad domain by accident. On Databricks you can classify the **headline** itself with the
built-in AI function `ai_classify` (it calls a model and costs money, so it is not part of the default job):

```sql
SELECT article_id, title, primary_domain,
       ai_classify(title,
                   '["Politics", "Economy", "Technology", "Security & Conflict", "Health", "Environment", "Society"]',
                   MAP('version', '2.1', 'instructions', 'News headlines; pick the main topic of the article')
       ):response[0].value::STRING AS ai_domain
FROM gold.fct_articles
WHERE published_date = (SELECT MAX(published_date) FROM gold.fct_articles)
LIMIT 100;
```

Compare `ai_domain` with `primary_domain`: where do the rules and the model disagree, and who is right?
Add `'multilabel', 'true'` to the options to get several domains per headline (the AI version of the bridge).
A good next step is a materialized view `gold.article_ai_domain` in the pipeline, with its own data contract.
