-- Example SQL for the GDELT Pulse Genie space (same as genie_agent.json -> example_question_sqls).
-- Written for Databricks (catalog iti_gdelt). NOT yet tested on a workspace.
-- Queries without MEASURE() were checked on the local DuckDB warehouse (catalog prefix removed);
-- MEASURE() queries need a Unity Catalog metric view and can only run on Databricks.

-- 1. What is the latest technology news in Egypt?
--    ANY domain + ANY mention: both bridges. 'Latest' = newest first, not current_date().
SELECT a.published_date, a.title, a.url, a.source_name
FROM iti_gdelt.gold.fct_articles a
JOIN iti_gdelt.gold.bridge_article_domain d ON d.article_id = a.article_id
JOIN iti_gdelt.gold.bridge_article_country c ON c.article_id = a.article_id
WHERE d.domain = 'Technology' AND c.country_fips = 'EG'
ORDER BY a.published_at DESC
LIMIT 20;

-- 2. Which domains dominate MENA coverage?
--    Articles mentioning a MENA country, counted once per domain they cover (COUNT DISTINCT avoids double counting).
SELECT d.domain, COUNT(DISTINCT a.article_id) AS articles
FROM iti_gdelt.gold.fct_articles a
JOIN iti_gdelt.gold.bridge_article_country c ON c.article_id = a.article_id
JOIN iti_gdelt.gold.dim_country k ON k.country_fips = c.country_fips
JOIN iti_gdelt.gold.bridge_article_domain d ON d.article_id = a.article_id
WHERE k.region = 'Middle East & North Africa'
GROUP BY d.domain
ORDER BY articles DESC;

-- 3. Which outlets cover the Egyptian economy the most?
--    Ranking: outlets by number of Economy articles that mention Egypt.
SELECT a.source_name, COUNT(DISTINCT a.article_id) AS articles
FROM iti_gdelt.gold.fct_articles a
JOIN iti_gdelt.gold.bridge_article_domain d ON d.article_id = a.article_id
JOIN iti_gdelt.gold.bridge_article_country c ON c.article_id = a.article_id
WHERE d.domain = 'Economy' AND c.country_fips = 'EG'
GROUP BY a.source_name
ORDER BY articles DESC
LIMIT 10;

-- 4. Show the latest headlines mainly about the Middle East & North Africa.
--    PRIMARY country rule ('mainly about'), on the most recent day in the data.
SELECT a.published_at, k.country_name, a.primary_domain, a.title, a.url, a.source_name
FROM iti_gdelt.gold.fct_articles a
JOIN iti_gdelt.gold.dim_country k ON k.country_fips = a.primary_country_fips
WHERE k.region = 'Middle East & North Africa'
  AND a.published_date = (SELECT MAX(f.published_date) FROM iti_gdelt.gold.fct_articles f)
ORDER BY a.published_at DESC
LIMIT 20;

-- 5. How many protests happened in Egypt per day?
--    Metric view: the event_count formula lives in the ontology, Genie only picks dimensions.
SELECT event_date, MEASURE(event_count) AS protests
FROM iti_gdelt.gold.mv_events
WHERE country = 'Egypt' AND event_type = 'Protest'
GROUP BY event_date
ORDER BY event_date;

-- 6. What is the conflict share by world region?
--    Ratio measure: MEASURE() re-aggregates correctly at any grain (sum first, divide last).
SELECT region, MEASURE(event_count) AS events, MEASURE(conflict_share) AS conflict_share
FROM iti_gdelt.gold.mv_events
GROUP BY region
ORDER BY conflict_share DESC;

-- 7. Which MENA countries get the most negative news coverage?
--    Metric view on articles (primary country), tone = AVG(tone) from the ontology.
SELECT country, MEASURE(article_count) AS articles, MEASURE(article_tone) AS tone
FROM iti_gdelt.gold.mv_articles
WHERE region = 'Middle East & North Africa'
GROUP BY country
ORDER BY tone ASC;

-- 8. Which data quality checks are failing?
--    Data trust: the latest contract results written by notebook 20_quality.
SELECT r.id, r.contract, r.layer, r.severity, r.bad, r.description, r.remedy
FROM iti_gdelt.meta.dq_results r
WHERE NOT r.passed
ORDER BY r.severity, r.id;
