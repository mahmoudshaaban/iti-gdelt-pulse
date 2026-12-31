-- SILVER: typed, cleaned, de-duplicated. One table per business thing.
--   silver.events            one row per event      (from bronze.events, 61 text columns)
--   silver.articles          one row per article    (from bronze.gkg, 27 text columns)
--   silver.article_themes    one row per article x GKG theme      (a list column, unnested)
--   silver.article_countries one row per article x country it mentions
-- Rebuilt fully on every run: the sample is small, and a full rebuild is the simplest correct choice.
-- Databricks version of the same logic: 7-platforms/databricks/pipeline/02_silver.sql

-- ---------------------------------------------------------------------------------------------- events
CREATE OR REPLACE TABLE silver.events AS
WITH typed AS (
    SELECT
        TRY_CAST(GlobalEventID AS BIGINT)               AS global_event_id,
        TRY_CAST(TRY_STRPTIME(Day, '%Y%m%d') AS DATE)   AS event_date,      -- the day the event happened (can be years ago)
        TRY_CAST(TRY_STRPTIME(DATEADDED, '%Y%m%d%H%M%S') AS DATE) AS reported_date,  -- the day it was in the news
        NULLIF(Actor1Name, '')                          AS actor1_name,     -- empty text -> NULL
        NULLIF(Actor1CountryCode, '')                   AS actor1_country,
        NULLIF(Actor2Name, '')                          AS actor2_name,
        NULLIF(Actor2CountryCode, '')                   AS actor2_country,
        EventCode                                       AS event_code,
        EventRootCode                                   AS event_root_code, -- CAMEO root, '01'..'20'
        TRY_CAST(QuadClass AS INTEGER)                  AS quad_class,      -- 1..4
        TRY_CAST(GoldsteinScale AS DOUBLE)              AS goldstein,       -- -10..+10
        TRY_CAST(NumMentions AS INTEGER)                AS num_mentions,
        TRY_CAST(NumSources AS INTEGER)                 AS num_sources,
        TRY_CAST(NumArticles AS INTEGER)                AS num_articles,
        TRY_CAST(AvgTone AS DOUBLE)                     AS avg_tone,        -- -100..+100
        NULLIF(ActionGeo_CountryCode, '')               AS country_fips,    -- where it happened (FIPS)
        NULLIF(ActionGeo_FullName, '')                  AS action_geo_name,
        NULLIF(SOURCEURL, '')                           AS source_url,      -- the article we cite
        DATEADDED                                       AS date_added,
        _source_file
    FROM bronze.events
),
ranked AS (
    -- The same event can arrive in several files (updates, duplicate floods).
    -- Keep the most recently added version of each GlobalEventID.
    SELECT *, ROW_NUMBER() OVER (PARTITION BY global_event_id ORDER BY date_added DESC, _source_file DESC) AS rn
    FROM typed
    WHERE global_event_id IS NOT NULL
)
SELECT * EXCLUDE (rn) FROM ranked WHERE rn = 1;

-- ---------------------------------------------------------------------------------------------- articles
CREATE OR REPLACE TABLE silver.articles AS
WITH typed AS (
    SELECT
        GKGRECORDID                                              AS article_id,
        TRY_STRPTIME(V21DATE, '%Y%m%d%H%M%S')                    AS published_at,
        NULLIF(V2SourceCommonName, '')                           AS source_name,   -- e.g. ahram.org.eg
        NULLIF(V2DocumentIdentifier, '')                         AS url,
        NULLIF(regexp_extract(V2ExtrasXML, '<PAGE_TITLE>(.*)</PAGE_TITLE>', 1), '') AS title,
        TRY_CAST(split_part(V15Tone, ',', 1) AS DOUBLE)          AS tone,          -- first value = average tone
        NULLIF(V1Themes, '')                                     AS themes,        -- 'ECON_INFLATION;PROTEST;...'
        NULLIF(V1Locations, '')                                  AS locations,     -- 'type#name#FIPS#adm1#lat#lon#id;...'
        NULLIF(V1Persons, '')                                    AS persons,
        NULLIF(V1Organizations, '')                              AS organizations,
        -- Which sample a row came from: files of an edition's own sample are named <time>.focus.gkg.csv.zip
        -- (data/sample_focus/, on-topic rows only). Everything else (data/sample, Get latest news) is 'world'.
        CASE WHEN _source_file LIKE '%.focus.gkg.csv.zip' THEN 'focus' ELSE 'world' END AS origin,
        _source_file
    FROM bronze.gkg
    WHERE V2SourceCollectionIdentifier = '1'                     -- 1 = web news (others: broadcast, archives...)
),
ranked AS (
    -- The same URL can be re-crawled in a later file: keep the latest version of each article.
    -- A world copy always wins over a focus copy, so the world edition keeps exactly its own rows.
    SELECT *, ROW_NUMBER() OVER (PARTITION BY url ORDER BY origin = 'focus', published_at DESC, article_id DESC) AS rn
    FROM typed
    WHERE url IS NOT NULL
)
SELECT * EXCLUDE (rn), CAST(published_at AS DATE) AS published_date FROM ranked WHERE rn = 1;

-- A list inside one column breaks the first normal form. Unnest it into rows, so SQL can join on it.
CREATE OR REPLACE TABLE silver.article_themes AS
SELECT DISTINCT article_id, theme
FROM (SELECT article_id, UNNEST(string_split(themes, ';')) AS theme FROM silver.articles)
WHERE theme <> '';

-- Where is each country on a map? GDELT gives coordinates for country-level places (type 1): average them.
CREATE OR REPLACE TABLE silver.country_centroids AS
SELECT split_part(loc, '#', 3) AS country_fips,
       AVG(TRY_CAST(split_part(loc, '#', 5) AS DOUBLE)) AS lat,
       AVG(TRY_CAST(split_part(loc, '#', 6) AS DOUBLE)) AS lon
FROM (SELECT UNNEST(string_split(locations, ';')) AS loc FROM silver.articles)
WHERE split_part(loc, '#', 1) = '1' AND split_part(loc, '#', 3) <> ''
GROUP BY ALL;

CREATE OR REPLACE TABLE silver.article_countries AS
SELECT article_id, split_part(loc, '#', 3) AS country_fips, COUNT(*) AS mentions
FROM (SELECT article_id, UNNEST(string_split(locations, ';')) AS loc FROM silver.articles)
WHERE split_part(loc, '#', 3) <> ''
GROUP BY ALL;
