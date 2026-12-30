# Runbook: unknown region

**Symptom.** Check `gold.dim_country.few_unknown_regions` fails (severity **warn**). More than 5% of events
happen in countries that are not listed in `3-semantics/regions.yaml`. Those countries still load (nothing is
lost), but with `country_name` = the raw code and `region` = `'Other'`, so region filters and charts miss them.

**Likely causes**
- New data (for example `--online` pulls of the whole world) mentions countries the curated list lacks.
- A YAML typo or a code written without quotes. The "Norway problem": unquoted `NO` is read as `false`,
  so Norway fell into "Other". Every code in `regions.yaml` must be in quotes.
- GDELT uses **FIPS 10-4** codes, not ISO: `UK` = United Kingdom, `GM` = Germany, `SF` = South Africa.
  Someone added an ISO code (`GB`, `DE`, `ZA`) that never matches.

**Confirm** (SQL with the one-liner in [../README.md](../README.md))
```sql
-- the most frequent unknown codes, by events
SELECT c.country_fips, SUM(f.events) AS events
FROM gold.fct_events_daily f JOIN gold.dim_country c USING (country_fips)
WHERE c.region = 'Other' GROUP BY 1 ORDER BY 2 DESC LIMIT 20;
-- an example place name for a code, to identify it
SELECT action_geo_name FROM gold.fct_event_sources WHERE country_fips = 'AY' LIMIT 3;
```
Look the code up in the FIPS 10-4 list (GDELT documentation) before adding it.

**Fix** (a data steward edits the semantic layer; agents may only propose, in `sandbox/`)
1. Add one line per country under the right region in `3-semantics/regions.yaml`, code in quotes:
   `"AY": Antarctica`.
2. Rebuild: `python run.py build`. `ref.countries` and `gold.dim_country` are reloaded from the YAML.
3. If the Databricks track is used, regenerate shared outputs: `python run.py semantics`.

**Verify**
```bash
python run.py build        # gold.dim_country.few_unknown_regions passes
```
Re-run the confirm query: the codes you added are gone from the list.

**Prevent**
- Always quote codes in YAML.
- Review the "Other" list after every big `--online` pull; it is the to-do list of the semantic layer.
