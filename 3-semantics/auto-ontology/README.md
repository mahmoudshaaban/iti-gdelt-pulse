# Draft the ontology automatically with NVIDIA auto-ontology (DuckDB track)

> Optional extra. It needs Docker and an NVIDIA API key. The main demo works without it.
> **Status: these steps are not yet tested against a live stack.**

## What you learn

Writing an ontology by hand is slow, and for a big database it can take weeks.
[NVIDIA auto-ontology](https://github.com/NVIDIA/auto-ontology) (Apache-2.0) reads a database's
schema, sample rows and query history, then **drafts** a semantic model: business terms,
relationships and metrics.

You compare that draft with the expert ontology in `../ontology.yaml` (plus `../domains.yaml` and `../regions.yaml`):

| | Auto-drafted (NVIDIA) | Expert-reviewed (ours) |
|---|---|---|
| Speed | minutes | hours |
| Knows table and column structure | yes | yes |
| Knows that `EventRootCode = 14` means *Protest* | only if it can infer it | yes (from the CAMEO codebook) |
| Knows that GDELT counts are coverage, not truth | no | yes (the caveat) |
| Who uses it | a starting point for a human to review | the agents, dashboards and Genie |

The lesson: **a machine drafts, a human reviews, and the reviewed version goes into production.**

## Steps

1. Build our warehouse once: `python iti-gdelt-pulse/run.py build`. This creates
   `iti-gdelt-pulse/data/warehouse/gdelt.duckdb`.
2. Clone the tool:
   `git clone https://github.com/NVIDIA/auto-ontology && cd auto-ontology && cp .env.example .env`
3. Add the lines from [env.example](env.example) to `.env`. They point it at our DuckDB file
   (`CONNECTION_STRINGS=duckdb:///data/gdelt.duckdb`) and set your NVIDIA key.
4. Copy [docker-compose.override.yml](docker-compose.override.yml) next to its
   `docker-compose.yml`, and replace the path with the absolute path of `iti-gdelt-pulse/data/warehouse`.
   The mount is read-only. auto-ontology also opens DuckDB files in read-only mode.
5. Start it with `docker compose up -d`, open http://localhost:3000, and sign in as admin.
6. In **Settings → Configurations**, turn on semantic compilation. Let it draft the model, then
   create an API key in the app.
7. Compare the draft with ours:
   `python iti-gdelt-pulse/3-semantics/auto-ontology/compare.py --key <your key>`

Close the Streamlit app first: DuckDB allows only one process to write the file at a time.

## Going further

- auto-ontology also ships an MCP server (`check_readiness`, `search_terms`, `get_term`,
  `describe_table`, `ask_question`). A Claude agent can use its terms directly:
  `uvx --from "git+https://github.com/NVIDIA/auto-ontology.git#subdirectory=mcp" auto-ontology-mcp`
- Export as `format: "ossie"` to get the Ossie semantic model, the ontology and the mapping as a zip file.
