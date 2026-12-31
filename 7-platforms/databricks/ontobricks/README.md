# OntoBricks: turn the gold tables into a knowledge graph (Databricks track)

> **Status: NOT YET RUN.** Written for Databricks Free Edition on 2026-12-31 from the OntoBricks v0.10.0 docs, and
> not yet tested on a workspace. What was tested offline: the two files below parse as Turtle (rdflib 7.6), and
> OntoBricks' own R2RML parser (`src/back/core/w3c/r2rml/R2RMLParser.py`) reads 9 class mappings and 10 relationship
> mappings from `gdelt_r2rml.ttl`.

## What you learn

Tables answer "how many?". A **knowledge graph** answers "how is this connected?". For example: which technology
articles mention Egypt, which outlets publish them, and which events cite them?

[OntoBricks](https://github.com/databrickslabs/ontobricks) is a Databricks Labs project (Databricks License, source
available, **not officially supported**: "provided as-is", no SLA). It runs as a Databricks App. It takes an OWL
ontology and Unity Catalog tables, maps columns to classes and relationships (W3C **R2RML**), builds the triples in
Delta, Lakebase or Neo4j, and lets you query them with **SPARQL**, check them with **SHACL**, infer with OWL 2 RL, and
expose them to agents through its **MCP server**.

We do **not** let its wizard invent an ontology. Ours already exists and is reviewed (`3-semantics/ontology.yaml`).
`3-semantics/export_owl.py` (run by `python run.py semantics`) writes it in the shape OntoBricks imports:

| File | What it holds | Where it goes in OntoBricks |
|---|---|---|
| `3-semantics/generated/gdelt_ontobricks.ttl` | OWL: 9 classes, 10 object properties, attributes, the CAMEO / domain / region vocabulary. Each class carries `ontobricks:dataset` (OntoBricks' own annotation: the linked UC table) plus our `ucmap:table`, `ucmap:keyColumn`, `ucmap:labelColumn`, `ucmap:sql` | **Ontology -> Import -> OWL** |
| `3-semantics/generated/gdelt_r2rml.ttl` | R2RML: one TriplesMap per class (row -> typed node) and per relationship (join -> edge) | **Context -> Setup -> Initialize -> Mapping -> Import** |
| `3-semantics/generated/gdelt.ttl` | the older meaning-only OWL file from `build.py` (no mapping) | not needed here |

The mapping, class by class:

| Class | Unity Catalog rows | Node IRI | Label |
|---|---|---|---|
| Article | `iti_gdelt.gold.fct_articles` | `...#Article/{article_id}` | `title` |
| Event | `iti_gdelt.gold.fct_event_sources` | `...#Event/{global_event_id}` | `action_geo_name` |
| Actor | actor1/actor2 names of `fct_event_sources` (UNION) | `...#Actor/{actor_name}` | the name |
| Country | `iti_gdelt.gold.dim_country` | `...#Country/{country_fips}` | `country_name` |
| Region | distinct `dim_country.region` | `...#Region/{region}` | the name |
| Domain | `iti_gdelt.gold.dim_domain` | `...#Domain/{domain}` | the name |
| Source | distinct `fct_articles.source_name` | `...#Source/{source_name}` | the name |
| EventType | `iti_gdelt.gold.dim_cameo_root` | `...#EventType/{event_root_code}` | `event_root_name` |
| QuadClass | distinct `dim_cameo_root.quad_class` | `...#QuadClass/{quad_class}` | `quad_class_name` |

Relationships are joins: `coversDomain` = `gold.bridge_article_domain`, `mentions` = `gold.bridge_article_country`,
`citedIn` = `fct_event_sources.source_url = fct_articles.url`, and so on (the `ucmap:sql` of each property).

## Before you start: does Free Edition have what OntoBricks needs?

OntoBricks needs a workspace with **Apps**, a **SQL warehouse**, a **Lakebase Autoscaling** database (mandatory since
v0.4.0: it holds the registry), a **UC volume**, and a model serving endpoint for its LLM helpers (we skip those).
The [Free Edition limits page](https://docs.databricks.com/aws/en/getting-started/free-edition-limitations) (updated
2026-12-23) allows up to 3 Apps per account, each running up to 24 hours after a start, and one Lakebase project with
scale-to-zero compute. So it *should* fit, but nobody has tried it on our workspace yet. If Lakebase is missing,
stop here: the offline files and the SPARQL examples below still teach the idea.

## Steps (not yet run)

1. **Gold tables.** Run the main job once so that `iti_gdelt.gold.*` exists:
   `databricks bundle run gdelt_pulse_job` (from `iti-gdelt-pulse/`). If your catalog is not `iti_gdelt`, replace it in
   both `.ttl` files (`sed -i '' 's/iti_gdelt\./mycat./g' ...`) or change `CATALOG` in `export_owl.py` and re-run it.
2. **Regenerate the files** (they are in git, but rebuild after any YAML change):
   `python run.py semantics`.
3. **Deploy OntoBricks** (its [getting-started guide](https://github.com/databrickslabs/ontobricks/blob/master/docs/getting-started.md)):
   ```bash
   git clone https://github.com/databrickslabs/ontobricks && cd ontobricks
   databricks auth login --host https://<your-workspace>.cloud.databricks.com
   # edit scripts/deploy.config.sh: profile, warehouse id, registry catalog/schema/volume, Lakebase project + branch
   make deploy
   ```
   Then open the app, go to **Settings -> Registry** and click **Initialize** (creates the registry tables).
   Grant the app's service principal `USE CATALOG`, `USE SCHEMA` and `SELECT` on `iti_gdelt.gold`.
4. **Create a context** (OntoBricks calls a project a *domain* or *context*), for example `gdelt_pulse`.
   In **Settings**, set the base URI to `https://example.org/gdelt-pulse#`, so its node IRIs match ours.
5. **Import the ontology:** **Ontology -> Import -> OWL**, choose `3-semantics/generated/gdelt_ontobricks.ttl`.
   Check in **Studio** that you see 9 entities and 10 relationships, and that each entity shows its dataset
   (`iti_gdelt.gold...`) under **Actions -> Dataset**. Do **not** run *Generate*: the meaning is already reviewed.
6. **Import the mapping:** **Context -> Setup -> Initialize -> Mapping -> Import**, choose
   `3-semantics/generated/gdelt_r2rml.ttl`. Open **Diagnostics**: every class and relationship should be mapped.
   If an imported relationship shows the wrong class, re-map it with **Auto-Map** and compare with `ucmap:sql`.
7. **Build the graph:** choose the backend in **Context -> Setup -> Context Backend** (Lakehouse = Delta triples is
   the cheapest), then **Build / Sync**. Expect roughly one node per article, event, country and outlet.
8. **Ask graph questions** in the SPARQL playground:
   ```sparql
   PREFIX : <https://example.org/gdelt-pulse#>
   PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
   # Technology articles that mention Egypt, with their outlet
   SELECT ?title ?outlet WHERE {
     ?a :coversDomain <https://example.org/gdelt-pulse#Domain/Technology> ;
        :mentions <https://example.org/gdelt-pulse#Country/EG> ;
        :publishedBy ?s ; rdfs:label ?title .
     ?s rdfs:label ?outlet .
   } LIMIT 20
   ```
   ```sparql
   PREFIX : <https://example.org/gdelt-pulse#>
   # Protest events (CAMEO 14) in countries of the Middle East & North Africa, counted per country
   SELECT ?country (COUNT(?e) AS ?events) WHERE {
     ?e :hasType <https://example.org/gdelt-pulse#EventType/14> ; :occurredIn ?c .
     ?c :inRegion <https://example.org/gdelt-pulse#Region/Middle%20East%20%26%20North%20Africa> ;
        <http://www.w3.org/2000/01/rdf-schema#label> ?country .
   } GROUP BY ?country ORDER BY DESC(?events)
   ```
9. **Give it to an agent** (optional): OntoBricks' MCP server publishes the context to MCP clients (Claude Desktop,
   Cursor, the Databricks Playground). An agent can then ask "how is X connected to Y?" through the graph, while
   numbers still come from the metric views and `run_sql`.

## How this relates to the rest of the demo

| Layer | Answers | Built from |
|---|---|---|
| Gold star schema | how many, how much | the pipeline (`7-platforms/databricks/pipeline/`) |
| Metric views `gold.mv_events`, `gold.mv_articles` | the same numbers with one agreed formula | `3-semantics/generated/metric_view.sql` |
| Unity Catalog Pages (Unity Ontology) | what does a word mean | `3-semantics/generated/unity_pages.json` (notebook 40) |
| OntoBricks graph | how things connect | `gdelt_ontobricks.ttl` + `gdelt_r2rml.ttl` + gold tables |
| Auto-ontology candidates | what might be missing (needs review) | `3-semantics/auto_ontology.py` |

## Known gaps and open questions

- OntoBricks' designer edits classes and properties; it keeps individuals (our CAMEO codes, domains, regions) only as
  leftover RDF or not at all. The graph build creates those nodes again from the gold tables, with the same IRIs.
- OntoBricks' R2RML parser derives a relationship's class from the subject template. With a `#` base URI (its own
  default) the parsed name includes the namespace tail (`gdelt-pulse#Article`). Diagnostics will show whether this
  matters after import; if it does, fix the class in the mapping screen.
- Free Edition: Lakebase and Apps exist but with limits (above). This path is optional; the main demo does not need it.
