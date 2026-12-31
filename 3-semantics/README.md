# 3-semantics: the semantic layer and the ontology

> Lesson: data has **meaning** that the tables do not show. `EventRootCode = 14` means *Protest*.
> `ECON_INFLATION` belongs to *Economy*. `EG` is *Egypt*, in *Middle East & North Africa*. If every
> chart, agent and dashboard decides that on its own, they disagree. So we write it **once**, here.

## Two words, one folder

| Term | Plain meaning | In this project |
|---|---|---|
| **Semantic layer** | The agreed business vocabulary on top of the tables: which metrics exist, their **one** formula, and the dimensions you can slice by. | `metrics` and `dimensions` in `ontology.yaml`; the generated metric views |
| **Ontology** | A model of the real-world **things** in the data and how they relate: classes (Article, Event, Country...) and relationships (Article *mentions* Country). | `classes` and `relationships` in `ontology.yaml`; the generated OWL file |
| **Controlled vocabulary** | A closed list of allowed values, each with a meaning and synonyms. | CAMEO codes, news domains, regions |

Together they let a person, a dashboard **and** an AI agent ask "conflict share in MENA" and get the same number.

## The four files and what each owns

| File | Owns | Loaded into | Used by |
|---|---|---|---|
| [ontology.yaml](ontology.yaml) | Classes, relationships, the 20 CAMEO root codes with synonyms, the 4 quad classes, **metrics** (one SQL formula each), dimensions, the caveat | `ref.cameo_root` -> `gold.dim_cameo_root` | the agents' `lookup_ontology` tool, the generated outputs |
| [domains.yaml](domains.yaml) | The seven news domains: description, synonyms, GKG **theme patterns** and `min_hits` | `ref.domains`, `ref.domain_rules` -> `gold.dim_domain`, `gold.bridge_article_domain` | the News Hub domain filter, agents, Genie |
| [regions.yaml](regions.yaml) | Every FIPS country code, its name and its world region | `ref.countries` -> `gold.dim_country` | region and country filters, map, agents |
| [editions.yaml](editions.yaml) | The versions of the News Hub (ai_data by default, world hidden) and the **focus rules** (keywords and themes) that say what is AI & data news | `ref.focus_rules` -> `gold.fct_articles.in_focus` | every News page (`queries.article_where`), the focus sample download |

The pipeline (`src/pulse/pipelines/build.py`, `load_reference`) reads the YAML through `src/pulse/semantics/ontology.py`
and writes the `ref.*` tables before the SQL runs. Edit the YAML, rebuild, and every consumer sees the change.

## Two lessons learned on real data (read the comments in the files)

- **The Norway problem** (`regions.yaml`). YAML 1.1 reads `NO`, `YES`, `ON`, `OFF` as booleans. Unquoted,
  Norway's code `NO` became `false`, and Norway landed in region "Other". The data contract
  `gold.dim_country.few_unknown_regions` caught it. Rule: **always quote codes in YAML**.
- **The ICT theme bundle** (`domains.yaml`). GDELT tags any page that mentions a website or an app with broad ICT
  themes, so radio playlists and recipe pages looked like *Technology*. Technology now uses only specific themes
  (AI, cyber, telecoms, science), with `min_hits: 1`. Rule: **precise beats broad**; check samples, not only counts.

## How to change the meaning (worked recipes)

Always finish with `python run.py build` (the contracts re-check everything) and, if you use the
Databricks track, `python run.py semantics` (regenerates the shared outputs).

**Add a country.** Under its region in `regions.yaml`, add `"AY": Antarctica` (FIPS code, in quotes).
Find candidates with the SQL in [../8-ops/runbooks/unknown_region.md](../8-ops/runbooks/unknown_region.md).

**Add a theme to a domain.** Append a pattern to the domain's `themes` list: `WB_2936_GOLD%` (SQL `LIKE`:
`%` = anything). Find candidates in [../8-ops/runbooks/domain_coverage.md](../8-ops/runbooks/domain_coverage.md).

**Add a domain** (e.g. *Sports*). Add a block to `domains.yaml`:
```yaml
  Sports:
    description: Football, the Olympics and other sport.
    synonyms: [sport, sports, football, soccer, olympics]
    themes: [TAX_FNCACT_ATHLETE, TAX_FNCACT_FOOTBALLER, TAX_FNCACT_COACH%, TAX_FNCACT_CHAMPION%]
```
These themes exist in the sample. Look them up with:
```sql
SELECT theme, COUNT(*) FROM silver.article_themes WHERE theme LIKE 'TAX_FNCACT_%' GROUP BY 1 ORDER BY 2 DESC;
```
Beware the tempting pattern `%SPORT%`: it
also matches `WB_135_TRANSPORT`, the most common "sport" theme in the data. The check `gold.dim_domain.matches_semantics` proves the new domain reached gold. The full spec-to-code walk
through is in [../1-specs/README.md](../1-specs/README.md).

**Add a metric.** Add one entry under `metrics:` in `ontology.yaml` with `description`, `sql` (an aggregate over
one gold table), `table` and `synonyms`. Keep event metrics **additive**: sum the stored sums, then divide
(`SUM(tone_sum) / NULLIF(SUM(events), 0)`), never average an average.

**Add a CAMEO synonym.** Extend the third list of a code: `"14": [Protest, 4, [protest, demonstration, rally, strike, sit-in]]`.
The analyst's `lookup_ontology("sit-in")` now returns code 14.

## Generated outputs (`generated/`, do not edit by hand)

`3-semantics/build.py` (`python run.py semantics`) turns the YAML into the formats other tools need:

| File | Format | Consumer |
|---|---|---|
| [generated/gdelt.ttl](generated/gdelt.ttl) | OWL ontology (Turtle) | **OntoBricks** on Databricks: maps gold tables to a knowledge graph you can query with SPARQL |
| [generated/unity_pages.json](generated/unity_pages.json) | Unity Ontology pages | published to Unity Catalog by `7-platforms/databricks/notebooks/40_unity_ontology.py` |
| [generated/metric_view.sql](generated/metric_view.sql) | Unity Catalog **metric views** | the semantic layer under the **AI/BI dashboard** and **Genie** |

Why generate? Change `conflict_share` in one line, and the agents, the dashboard, Genie and OntoBricks all
get the new formula. Hand-copied definitions drift apart; generated ones cannot.

## Machine drafts, human reviews: NVIDIA auto-ontology

[auto-ontology/](auto-ontology/README.md) (optional, DuckDB track, needs Docker and an NVIDIA key) reads our
warehouse and **drafts** an ontology in minutes. `compare.py` lists which of our terms the draft found and which
it missed. It finds tables and columns; it cannot know that root code 14 means *Protest* or that GDELT counts
coverage, not truth. The draft is a starting point; the reviewed YAML in this folder is what goes to production.
