# OntoBricks: turn the gold tables into a knowledge graph (Databricks track)

> Optional extra. **Status: written for Databricks Free Edition / serverless, NOT yet tested on a workspace.**
> OntoBricks runs as a Databricks App. It needs Apps, a SQL warehouse, a UC volume, a model serving endpoint
> and, by default, Lakebase. Some of these may not be available on Free Edition.

## What you learn

Tables answer "how many?". A **knowledge graph** answers "how is this connected?". For example: which
technology articles mention Egypt, which outlets publish them, and which events they cite?
[OntoBricks](https://github.com/databrickslabs/ontobricks) (Databricks Labs) takes Unity Catalog tables and
an OWL ontology. It maps columns to classes and relationships (R2RML), and writes the result as triples you can
query with SPARQL.

Our ontology already exists and is reviewed. `3-semantics/build.py` writes it as OWL to
**`3-semantics/generated/gdelt.ttl`**, from `ontology.yaml`, `domains.yaml` and `regions.yaml`:

| In the Turtle file | What it is | Gold table behind it |
|---|---|---|
| Classes `Article`, `Event`, `Actor`, `Country`, `Region`, `Domain`, `Source`, `EventType`, `QuadClass` | the things in the news | `fct_articles`, `fct_event_sources`, `dim_country`, `dim_domain`, `dim_cameo_root` |
| Properties `coversDomain`, `mentions`, `publishedBy`, `inRegion`, `occurredIn`, `hasType`, `citedIn`, `belongsTo`, `initiatedBy`, `targets` | how they relate | the joins and bridges (`bridge_article_domain`, `bridge_article_country`, ...) |
| Individuals `:Domain_Technology`, `:Domain_Economy`, ... | the 7 news domains, with synonyms and their GKG theme patterns | `dim_domain` |
| Individuals `:Region_MiddleEastNorthAfrica`, ... | the world regions | `dim_country.region` |
| Individuals `:CAMEO_14` (Protest), ... and `:Quad1` ... `:Quad4` | the controlled event vocabulary | `dim_cameo_root` |

Regenerate it after any YAML change: `python 3-semantics/build.py` (or `python run.py semantics`).

## Steps

1. Run the main job once, so that `<catalog>.gold.*` exists: `databricks bundle run gdelt_pulse_job`.
2. Deploy OntoBricks by following its README:
   `git clone https://github.com/databrickslabs/ontobricks && cd ontobricks`, then
   `databricks auth login`, edit `scripts/deploy.config.sh`, and run `make deploy`.
3. Open the OntoBricks app and create a project. Then:
   - **Import ontology**: upload `iti-gdelt-pulse/3-semantics/generated/gdelt.ttl`. Do not let the wizard invent
     a new one: we want *our* reviewed meaning.
   - **Source tables**: pick `gold.fct_articles`, `gold.bridge_article_domain`, `gold.bridge_article_country`,
     `gold.dim_country`, `gold.dim_domain`, `gold.fct_event_sources` and `gold.dim_cameo_root`. You can also import
     the metric views `gold.mv_articles` and `gold.mv_events`.
   - **Auto-map**: check the proposed mapping. For example: `Article` keyed by `article_id`; `coversDomain` via
     `bridge_article_domain`; `mentions` via `bridge_article_country`; `inRegion` via `dim_country.region`;
     `Event` keyed by `global_event_id`, `occurredIn` via `country_fips`, `citedIn` via `source_url`.
   - **Sync**: write the triples. Pick the Lakehouse (Delta triples) backend if Lakebase is not available.
4. Ask graph questions in SPARQL, or through its MCP server from an agent. Examples:
   articles that `:coversDomain :Domain_Technology` and `:mentions` Egypt, with their `:publishedBy` outlet;
   events of type `:CAMEO_14` (Protest) `:occurredIn` a country `:inRegion :Region_MiddleEastNorthAfrica`.

## How this relates to the rest of the demo

| Layer | Answers | Built from |
|---|---|---|
| Gold star schema | how many, how much | the pipeline (`7-platforms/databricks/pipeline/`) |
| Metric views `gold.mv_events`, `gold.mv_articles` | the same numbers with one agreed formula | `3-semantics/generated/metric_view.sql` |
| Unity Ontology pages | what does a word mean | `3-semantics/generated/unity_pages.json` |
| OntoBricks graph | how things connect | `3-semantics/generated/gdelt.ttl` + gold tables |
