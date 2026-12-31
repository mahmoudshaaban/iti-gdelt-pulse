-- TRENDS: how much of the news each topic and country gets, day by day, for six months.
--
--   silver.topic_daily_live     counts from the articles loaded now (the sample, plus --online / "Get latest news")
--   silver.topic_daily_history  counts made once by `python run.py history` (data/history/topic_daily.csv)
--   gold.fct_topic_daily        both, one row per day x domain x subtopic, with the SHARE of that day's articles
--   gold.fct_country_daily      the same per country (an article counts for every country it mentions)
--
-- Roll-up rows use the word 'All': (domain 'All', subtopic 'All') = every article that day,
-- (domain 'Economy', subtopic 'All') = every Economy article. That keeps one simple table for every chart.
-- Shares, not counts: GDELT is sampled (4 slots a day), so "12% of the news" compares days fairly, "812 articles" does not.
-- The forecast on top of this table is computed in Python: src/pulse/pipelines/forecast.py.
-- Live counts use the WORLD sample only (origin = 'world'): the focus sample keeps only on-topic rows, so adding it
-- would inflate Technology's share. History is the world too, so live and history stay comparable.

CREATE OR REPLACE TABLE silver.topic_daily_live AS
WITH a AS (SELECT article_id, published_date AS day FROM gold.fct_articles
           WHERE published_date IS NOT NULL AND origin = 'world')
SELECT day, 'All' AS domain, 'All' AS subtopic, COUNT(*) AS articles FROM a GROUP BY day
UNION ALL
SELECT a.day, b.domain, 'All', COUNT(DISTINCT a.article_id)
FROM a JOIN gold.bridge_article_domain b USING (article_id) GROUP BY ALL
UNION ALL
SELECT a.day, s.domain, s.subtopic, COUNT(DISTINCT a.article_id)
FROM a JOIN gold.bridge_article_subtopic s USING (article_id) GROUP BY ALL;

CREATE OR REPLACE TABLE silver.country_daily_live AS
WITH a AS (SELECT article_id, published_date AS day FROM gold.fct_articles
           WHERE published_date IS NOT NULL AND origin = 'world')
SELECT a.day, c.country_fips, 'All' AS domain, COUNT(DISTINCT a.article_id) AS articles
FROM a JOIN gold.bridge_article_country c USING (article_id) GROUP BY ALL
UNION ALL
SELECT a.day, c.country_fips, d.domain, COUNT(DISTINCT a.article_id)
FROM a JOIN gold.bridge_article_country c USING (article_id) JOIN gold.bridge_article_domain d USING (article_id)
GROUP BY ALL;

-- Live data wins: a day that has live rows takes none from history.
CREATE OR REPLACE TABLE gold.fct_topic_daily AS
WITH unioned AS (
    SELECT day, domain, subtopic, articles, 'live' AS source FROM silver.topic_daily_live
    UNION ALL
    SELECT day, domain, subtopic, articles, 'history' FROM silver.topic_daily_history
    WHERE day NOT IN (SELECT day FROM silver.topic_daily_live)
)
SELECT u.day, u.domain, u.subtopic, u.articles, t.articles AS day_articles,
       u.articles * 1.0 / t.articles AS share, u.source
FROM unioned u
JOIN unioned t ON t.day = u.day AND t.domain = 'All' AND t.subtopic = 'All';

CREATE OR REPLACE TABLE gold.fct_country_daily AS
WITH unioned AS (
    SELECT day, country_fips, domain, articles, 'live' AS source FROM silver.country_daily_live
    UNION ALL
    SELECT day, country_fips, domain, articles, 'history' FROM silver.country_daily_history
    WHERE day NOT IN (SELECT day FROM silver.country_daily_live)
)
SELECT u.day, u.country_fips, u.domain, u.articles, t.day_articles, u.articles * 1.0 / t.day_articles AS share, u.source
FROM unioned u
JOIN gold.fct_topic_daily t ON t.day = u.day AND t.domain = 'All' AND t.subtopic = 'All';
