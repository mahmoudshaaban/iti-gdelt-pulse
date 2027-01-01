-- GOLD: a star schema built for questions. The ONLY layer agents, the app and dashboards read.
--
--   dimensions                        facts                               bridges (many-to-many)
--   gold.dim_country   (regions.yaml) gold.fct_articles     1 per article  gold.bridge_article_domain   article x domain
--   gold.dim_domain    (domains.yaml) gold.fct_events_daily day x country  gold.bridge_article_country  article x country
--   gold.dim_cameo_root(ontology)     gold.fct_event_sources 1 per event  gold.bridge_article_subtopic article x subtopic
--   gold.dim_subtopic  (domains.yaml)
--
-- The ref.* tables are loaded from 3-semantics/*.yaml by src/pulse/pipelines/build.py before this file runs.
-- Databricks version of the same logic: 7-platforms/databricks/pipeline/03_gold.sql

-- ---------------------------------------------------------------------------------------------- dimensions
-- Curated countries, plus any code seen in the data but missing from regions.yaml (region 'Other'),
-- so no fact row ever points to a country that does not exist.
CREATE OR REPLACE TABLE gold.dim_country AS
WITH countries AS (
    SELECT country_fips, country_name, region FROM ref.countries
    UNION ALL
    SELECT DISTINCT seen.country_fips, seen.country_fips AS country_name, 'Other' AS region
    FROM (SELECT country_fips FROM silver.events UNION SELECT country_fips FROM silver.article_countries
          UNION SELECT country_fips FROM silver.country_daily_history) seen   -- history may name other countries
    WHERE seen.country_fips IS NOT NULL
      AND seen.country_fips NOT IN (SELECT country_fips FROM ref.countries)
)
SELECT c.country_fips, c.country_name, c.region, m.lat, m.lon      -- lat/lon: for the map (NULL if never seen)
FROM countries c LEFT JOIN silver.country_centroids m USING (country_fips);

CREATE OR REPLACE TABLE gold.dim_domain AS
SELECT domain, description, sort_order FROM ref.domains;

CREATE OR REPLACE TABLE gold.dim_cameo_root AS
SELECT event_root_code, event_root_name, quad_class, quad_class_name FROM ref.cameo_root;

-- ---------------------------------------------------------------------------------------------- bridges
-- An article covers a domain when at least min_hits of its themes match that domain's patterns.
-- Only GDELT GKG rows have GKG themes; a domain source's row gets the domain its kind names in sources.yaml
-- (Technology), so a blog tag can never match a GKG theme pattern by accident.
CREATE OR REPLACE TABLE gold.bridge_article_domain AS
SELECT t.article_id, r.domain, COUNT(DISTINCT t.theme) AS theme_hits
FROM silver.article_themes t
JOIN ref.domain_rules r ON t.theme LIKE r.theme_pattern
JOIN ref.domains d ON d.domain = r.domain
WHERE t.article_id IN (SELECT article_id FROM silver.articles WHERE source = 'gdelt_gkg')
GROUP BY t.article_id, r.domain, d.min_hits
HAVING COUNT(DISTINCT t.theme) >= d.min_hits
UNION ALL
SELECT a.article_id, s.domain, 1 AS theme_hits
FROM silver.articles a JOIN ref.sources s ON s.source = a.source
WHERE a.source <> 'gdelt_gkg' AND s.domain IS NOT NULL;

-- Subtopics: the second row of chips in the feed (Economy -> Markets & finance, Prices & inflation...).
-- An article gets a subtopic of a domain it already belongs to when ONE of its themes matches that subtopic.
CREATE OR REPLACE TABLE gold.dim_subtopic AS
SELECT r.domain, r.subtopic, MIN(r.sort_order) AS sort_order
FROM ref.subtopic_rules r GROUP BY ALL;

-- Domain sources: every keyword rule of sources.yaml (`subtopics`) that matches the title or the tags, else the default.
CREATE OR REPLACE TABLE gold.bridge_article_subtopic AS
WITH source_rows AS (
    SELECT a.article_id, s.domain, lower(coalesce(a.title, '') || ' ' || coalesce(a.themes, '')) AS words
    FROM silver.articles a JOIN ref.sources s ON s.source = a.source
    WHERE a.source <> 'gdelt_gkg' AND s.domain IS NOT NULL
),
source_hits AS (
    SELECT x.article_id, x.domain, r.subtopic
    FROM source_rows x JOIN ref.source_subtopics r ON r.kind = 'rule' AND regexp_matches(x.words, r.pattern, 'i')
)
SELECT t.article_id, r.domain, r.subtopic, COUNT(DISTINCT t.theme) AS theme_hits
FROM silver.article_themes t
JOIN ref.subtopic_rules r ON t.theme LIKE r.theme_pattern
JOIN gold.bridge_article_domain b ON b.article_id = t.article_id AND b.domain = r.domain
WHERE t.article_id IN (SELECT article_id FROM silver.articles WHERE source = 'gdelt_gkg')
GROUP BY ALL
UNION ALL
SELECT article_id, domain, subtopic, 1 FROM source_hits
UNION ALL
SELECT x.article_id, x.domain, r.subtopic, 1
FROM source_rows x JOIN ref.source_subtopics r ON r.kind = 'default'
WHERE x.article_id NOT IN (SELECT article_id FROM source_hits);

CREATE OR REPLACE TABLE gold.bridge_article_country AS
SELECT article_id, country_fips, mentions FROM silver.article_countries;

-- ---------------------------------------------------------------------------------------------- facts
-- One row per article, with its PRIMARY domain and country for simple charts.
-- (Use the bridges when you need "every article that mentions Egypt", not only "mostly about Egypt".)
-- in_focus: the article is about AI, data or related tech, by the focus rules in 3-semantics/editions.yaml
--   (ref.focus_rules: one case-insensitive keyword expression on title + URL, and a few GKG theme patterns).
-- origin:   'world' (data/sample, Get latest news), 'focus' (data/sample_focus, on-topic rows only) or 'sources'.
-- source:   gdelt_gkg, rss, hn, arxiv, hf_papers, gdelt_doc (3-semantics/sources.yaml). A kind with `focus: always`
--           (curated blogs, keyword-searched HN, arXiv, HF papers) is in focus by itself; gdelt_doc follows the rules.
-- The app's edition picks the rows: ai_data reads `in_focus`, world reads `origin = 'world'` (queries.article_where).
CREATE OR REPLACE TABLE gold.fct_articles AS
WITH focus_by_theme AS (
    SELECT DISTINCT t.article_id
    FROM silver.article_themes t JOIN ref.focus_rules r ON r.kind = 'theme' AND t.theme LIKE r.pattern
)
SELECT
    a.article_id,
    a.published_at,
    a.published_date,
    a.source_name,
    a.url,
    a.title,
    a.tone,
    COALESCE(d.domain, src.domain, 'Unclassified') AS primary_domain,
    c.country_fips                     AS primary_country_fips,
    a.persons,
    a.organizations,
    COALESCE(src.focus = 'always', FALSE)
        OR regexp_matches(coalesce(a.title, '') || chr(10) || a.url,
                          (SELECT pattern FROM ref.focus_rules WHERE kind = 'keywords'), 'i')
        OR a.article_id IN (SELECT article_id FROM focus_by_theme) AS in_focus,
    a.origin,
    a.source,
    a.source_feed,
    a.source_label,
    a.author,
    a.summary,
    a.score,
    a.comments,
    a.discussion_url
FROM silver.articles a
LEFT JOIN ref.sources src ON src.source = a.source
LEFT JOIN (   -- the domain with most theme hits; ties broken by the order in domains.yaml
    SELECT b.article_id, b.domain,
           ROW_NUMBER() OVER (PARTITION BY b.article_id ORDER BY b.theme_hits DESC, dd.sort_order) AS rn
    FROM gold.bridge_article_domain b JOIN ref.domains dd USING (domain)
) d ON d.article_id = a.article_id AND d.rn = 1
LEFT JOIN (   -- the most mentioned country
    SELECT article_id, country_fips,
           ROW_NUMBER() OVER (PARTITION BY article_id ORDER BY mentions DESC, country_fips) AS rn
    FROM silver.article_countries
) c ON c.article_id = a.article_id AND c.rn = 1;

-- Daily event fact: additive columns only (sums and counts), so any roll-up stays correct.
-- Averages are computed at query time from the semantic layer, e.g. avg_tone = SUM(tone_sum) / SUM(events).
-- Dated by REPORTED day (when it was in the news), not by event day: an article today can mention a 2016 event,
-- and a news hub tracks today's coverage. Named event_date so every tool keeps one simple date column.
CREATE OR REPLACE TABLE gold.fct_events_daily AS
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
CREATE OR REPLACE TABLE gold.fct_event_sources AS
SELECT
    global_event_id, reported_date AS event_date, country_fips, event_root_code, quad_class,
    actor1_name, actor2_name, action_geo_name, num_articles, avg_tone, goldstein, source_url
FROM silver.events
WHERE country_fips IS NOT NULL;
