# Runbook: domain coverage

**Symptom.** Check `gold.fct_articles.domain_coverage` fails (severity **warn**). More than 40% of articles
have `primary_domain = 'Unclassified'`: none of the seven domains in `3-semantics/domains.yaml` matched
enough of their GKG themes. Domain filters in the News Hub then hide a large part of the news.

**Likely causes**
- The news mix changed (new topics, new sources) and the theme patterns do not cover it.
- A pattern was edited and became too narrow, or `min_hits` was raised.
- GDELT introduced new theme names.

**Confirm** (SQL with the one-liner in [../README.md](../README.md))
```sql
-- current share per domain (about 21% Unclassified on the sample)
SELECT primary_domain, COUNT(*) AS articles,
       ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 1) AS pct
FROM gold.fct_articles GROUP BY 1 ORDER BY 2 DESC;
-- the most common themes among Unclassified articles: candidates for new patterns
SELECT t.theme, COUNT(*) AS articles
FROM silver.article_themes t JOIN gold.fct_articles a USING (article_id)
WHERE a.primary_domain = 'Unclassified' GROUP BY 1 ORDER BY 2 DESC LIMIT 30;
```
Read some titles before deciding: `SELECT title, url FROM gold.fct_articles WHERE primary_domain = 'Unclassified' LIMIT 20;`

**Fix** (a data steward edits the semantic layer; agents may only propose, in `sandbox/`)
1. Add **specific** theme patterns to the right domain in `3-semantics/domains.yaml`
   (`ECON_%` = every theme starting with `ECON_`).
2. Skip broad, generic themes such as `TAX_FNCACT` (any job title) or `TAX_WORLDLANGUAGES`. The
   "ICT theme bundle" lesson: broad ICT themes made radio playlists and recipe pages look like Technology.
   Coverage is not the goal; **correct** coverage is.
3. Rebuild: `python run.py build`, then `python run.py semantics` if the Databricks track is used.
4. Spot-check 10 articles of each domain you changed.

**Verify**
```bash
python run.py build        # gold.fct_articles.domain_coverage passes, and gold.dim_domain.matches_semantics too
```

**Prevent**
- Treat `domains.yaml` like code: one reviewed change per new pattern, with a sample of matching titles.
- Some articles are genuinely about none of the domains (sports, celebrity news). A steady 20-30%
  Unclassified is fine; a sudden jump is the signal.
