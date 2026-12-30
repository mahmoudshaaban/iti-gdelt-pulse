-- STATUS: TESTED on Databricks Free Edition (serverless), 2026-12-30: the whole job passed, 101/101 checks, row counts equal to DuckDB.
--
-- GOLD: a star schema built for questions. The ONLY layer agents, the dashboard, the metric views and Genie read.
-- SAME tables, columns and logic as 4-pipelines/duckdb/30_gold.sql, so 2-contracts/*.yaml runs unchanged on both engines.
--
--   dimensions                        facts                               bridges (many-to-many)
--   gold.dim_country   (regions.yaml) gold.fct_articles     1 per article  gold.bridge_article_domain   article x domain
--   gold.dim_domain    (domains.yaml) gold.fct_events_daily day x country  gold.bridge_article_country  article x country
--   gold.dim_cameo_root(ontology)     gold.fct_event_sources 1 per event
--
-- The ref.* tables (ref.countries, ref.domains, ref.domain_rules, ref.cameo_root) are NOT built by this pipeline:
-- notebooks/00_setup.py loads them from 3-semantics/*.yaml before the pipeline runs (same rows as DuckDB).
-- The metric views on top (gold.mv_events, gold.mv_articles) are created by notebooks/25_semantic_layer.py.

-- ---------------------------------------------------------------------------------------------- dimensions
-- Curated countries, plus any code seen in the data but missing from regions.yaml (region 'Other'),
-- so no fact row ever points to a country that does not exist.
CREATE OR REFRESH MATERIALIZED VIEW gold.dim_country (
  CONSTRAINT country_fips_present EXPECT (country_fips IS NOT NULL) ON VIOLATION FAIL UPDATE
)
COMMENT 'Countries (GDELT FIPS code, name, world region, map centroid). Codes missing from regions.yaml get region Other.'
AS
WITH countries AS (
  SELECT country_fips, country_name, region FROM ref.countries
  UNION ALL
  SELECT DISTINCT seen.country_fips, seen.country_fips AS country_name, 'Other' AS region
  FROM (SELECT country_fips FROM silver.events UNION SELECT country_fips FROM silver.article_countries) seen
  WHERE seen.country_fips IS NOT NULL
    AND seen.country_fips NOT IN (SELECT country_fips FROM ref.countries)
)
SELECT c.country_fips, c.country_name, c.region, m.lat, m.lon      -- lat/lon: for the map (NULL if never seen)
FROM countries c LEFT JOIN silver.country_centroids m ON m.country_fips = c.country_fips;

CREATE OR REFRESH MATERIALIZED VIEW gold.dim_domain
COMMENT 'News domains (Politics, Economy, Technology...) from 3-semantics/domains.yaml. sort_order breaks ties.'
AS SELECT domain, description, sort_order FROM ref.domains;

CREATE OR REFRESH MATERIALIZED VIEW gold.dim_cameo_root
COMMENT 'The 20 CAMEO root event types with their quad class, from 3-semantics/ontology.yaml.'
AS SELECT event_root_code, event_root_name, quad_class, quad_class_name FROM ref.cameo_root;

-- ---------------------------------------------------------------------------------------------- bridges
-- An article covers a domain when at least min_hits of its themes match that domain's patterns (per-domain min_hits).
CREATE OR REFRESH MATERIALIZED VIEW gold.bridge_article_domain
COMMENT 'Article x domain (many-to-many): every domain an article covers, with the number of matching GKG themes.'
AS
SELECT t.article_id, r.domain, COUNT(DISTINCT t.theme) AS theme_hits
FROM silver.article_themes t
JOIN ref.domain_rules r ON t.theme LIKE r.theme_pattern            -- 'ECON_%' style patterns from domains.yaml
JOIN ref.domains d ON d.domain = r.domain
GROUP BY t.article_id, r.domain, d.min_hits
HAVING COUNT(DISTINCT t.theme) >= d.min_hits;

CREATE OR REFRESH MATERIALIZED VIEW gold.bridge_article_country
COMMENT 'Article x country (many-to-many): every country an article mentions, with the number of mentions.'
AS SELECT article_id, country_fips, mentions FROM silver.article_countries;

-- ---------------------------------------------------------------------------------------------- facts
-- One row per article, with its PRIMARY domain and country for simple charts.
-- (Use the bridges when you need "every article that mentions Egypt", not only "mostly about Egypt".)
CREATE OR REFRESH MATERIALIZED VIEW gold.fct_articles (
  CONSTRAINT article_id_present     EXPECT (article_id IS NOT NULL)     ON VIOLATION FAIL UPDATE,
  CONSTRAINT primary_domain_present EXPECT (primary_domain IS NOT NULL) ON VIOLATION FAIL UPDATE
)
COMMENT 'One row per news article: date, outlet, URL, title, tone, primary domain and primary country. The News Hub feed.'
AS
SELECT
  a.article_id,
  a.published_at,
  a.published_date,
  a.source_name,
  a.url,
  a.title,
  a.tone,
  COALESCE(d.domain, 'Unclassified') AS primary_domain,
  c.country_fips                     AS primary_country_fips,
  a.persons,
  a.organizations
FROM silver.articles a
LEFT JOIN (   -- the domain with most theme hits; ties broken by the order in domains.yaml
  SELECT b.article_id, b.domain,
         ROW_NUMBER() OVER (PARTITION BY b.article_id ORDER BY b.theme_hits DESC, dd.sort_order) AS rn
  FROM gold.bridge_article_domain b JOIN ref.domains dd ON dd.domain = b.domain
) d ON d.article_id = a.article_id AND d.rn = 1
LEFT JOIN (   -- the most mentioned country
  SELECT article_id, country_fips,
         ROW_NUMBER() OVER (PARTITION BY article_id ORDER BY mentions DESC, country_fips) AS rn
  FROM silver.article_countries
) c ON c.article_id = a.article_id AND c.rn = 1;

-- Daily event fact: additive columns only (sums and counts), so any roll-up stays correct.
-- Averages are computed at query time by the metric view, e.g. avg_tone = SUM(tone_sum) / SUM(events).
-- Dated by REPORTED day (when it was in the news), not by event day: an article today can mention a 2016 event,
-- and a news hub tracks today's coverage. Named event_date so every tool keeps one simple date column.
CREATE OR REFRESH MATERIALIZED VIEW gold.fct_events_daily
COMMENT 'Events per reported day, country and CAMEO root code. Additive measures only (sums and counts).'
AS
SELECT
  reported_date AS event_date,
  country_fips,
  event_root_code,
  quad_class,
  COUNT(*)                         AS events,
  SUM(COALESCE(num_articles, 0))   AS articles,
  SUM(COALESCE(avg_tone, 0))       AS tone_sum,
  SUM(COALESCE(goldstein, 0))      AS goldstein_sum
FROM silver.events
WHERE country_fips IS NOT NULL
GROUP BY ALL;

-- Event citation fact: what agents use to show "where does this number come from".
CREATE OR REFRESH MATERIALIZED VIEW gold.fct_event_sources
COMMENT 'One row per placed event with its news article URL. Agents cite these links.'
AS
SELECT
  global_event_id, reported_date AS event_date, country_fips, event_root_code, quad_class,
  actor1_name, actor2_name, action_geo_name, num_articles, avg_tone, goldstein, source_url
FROM silver.events
WHERE country_fips IS NOT NULL;
