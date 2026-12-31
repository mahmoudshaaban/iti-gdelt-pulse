-- STATUS: TESTED on Databricks Free Edition (serverless), 2026-12-30: the whole job passed, 101/101 checks, row counts equal to DuckDB.
--
-- SILVER: typed, cleaned, de-duplicated. One table per business thing. SAME logic as 4-pipelines/duckdb/20_silver.sql.
--   silver.events            one row per event      (from bronze.events, 61 text columns)
--   silver.articles          one row per article    (from bronze.gkg, 27 text columns)
--   silver.article_themes    one row per article x GKG theme      (a list column, exploded into rows)
--   silver.country_centroids one row per country with an average lat/lon (for the dashboard map)
--   silver.article_countries one row per article x country it mentions
--
-- MATERIALIZED VIEW, not streaming table: removing duplicates needs to see ALL rows of an event (ROW_NUMBER over
-- the whole table). On serverless the pipeline refreshes an MV incrementally when it can.
--
-- DuckDB -> Spark SQL translation used below (the only differences between the two files):
--   TRY_STRPTIME(x, '%Y%m%d%H%M%S')   -> try_to_timestamp(x, 'yyyyMMddHHmmss')   (Java date patterns)
--   UNNEST(string_split(x, ';'))      -> explode(split(x, ';'))                   (split takes a regex; ';' and '#' are plain)
--   SELECT * EXCLUDE (rn)             -> SELECT * EXCEPT (rn)
--   regexp_extract, split_part, NULLIF, TRY_CAST, GROUP BY ALL: the same in both engines.
--
-- EXPECTATIONS = the data contracts (2-contracts/silver.*.yaml) enforced INSIDE the pipeline:
--   ON VIOLATION FAIL UPDATE  stop the whole update: the data would be unusable
--   ON VIOLATION DROP ROW     drop the bad row, count it in the pipeline event log
--   (no ON VIOLATION)         keep the row, only count it (a warning)
-- The contract checks still run afterwards (notebooks/20_quality.py, the SAME src/pulse/contracts/quality.py as DuckDB):
-- expectations PREVENT bad rows, checks DETECT what got through or what spans many rows. You want both.
-- Nullable columns say "IS NULL OR ..." explicitly, so each rule means exactly what its contract query means
-- (the contracts ignore a NULL tone or goldstein, but count a NULL quad_class as bad) and never depends on how
-- the engine treats a NULL condition.
-- On the committed sample no row violates any of them, so gold is row-for-row the DuckDB gold.

-- ---------------------------------------------------------------------------------------------- events
CREATE OR REFRESH MATERIALIZED VIEW silver.events (
  CONSTRAINT event_id_present    EXPECT (global_event_id IS NOT NULL)                         ON VIOLATION FAIL UPDATE,
  CONSTRAINT event_date_present  EXPECT (event_date IS NOT NULL)                              ON VIOLATION DROP ROW,
  CONSTRAINT quad_class_valid    EXPECT (quad_class IS NOT NULL AND quad_class BETWEEN 1 AND 4) ON VIOLATION DROP ROW,
  CONSTRAINT goldstein_in_range  EXPECT (goldstein IS NULL OR goldstein BETWEEN -10 AND 10)   ON VIOLATION DROP ROW,
  CONSTRAINT tone_in_range       EXPECT (avg_tone IS NULL OR avg_tone BETWEEN -100 AND 100)   ON VIOLATION DROP ROW,
  CONSTRAINT root_code_known     EXPECT (event_root_code RLIKE '^(0[1-9]|1[0-9]|20)$'),       -- warn: CAMEO 01..20
  CONSTRAINT source_url_present  EXPECT (source_url LIKE 'http%')                             -- warn: the contract check reports it
)
COMMENT 'One row per GDELT event, worldwide: typed, de-duplicated (latest DATEADDED wins), with the article URL.'
AS
WITH typed AS (
  SELECT
    TRY_CAST(GlobalEventID AS BIGINT)                              AS global_event_id,
    CAST(try_to_timestamp(Day, 'yyyyMMdd') AS DATE)                AS event_date,      -- the day it happened (can be years ago)
    CAST(try_to_timestamp(DATEADDED, 'yyyyMMddHHmmss') AS DATE)    AS reported_date,   -- the day it was in the news
    NULLIF(Actor1Name, '')                                         AS actor1_name,     -- empty text -> NULL
    NULLIF(Actor1CountryCode, '')                                  AS actor1_country,
    NULLIF(Actor2Name, '')                                         AS actor2_name,
    NULLIF(Actor2CountryCode, '')                                  AS actor2_country,
    EventCode                                                      AS event_code,
    EventRootCode                                                  AS event_root_code, -- CAMEO root, '01'..'20'
    TRY_CAST(QuadClass AS INT)                                     AS quad_class,      -- 1..4
    TRY_CAST(GoldsteinScale AS DOUBLE)                             AS goldstein,       -- -10..+10
    TRY_CAST(NumMentions AS INT)                                   AS num_mentions,
    TRY_CAST(NumSources AS INT)                                    AS num_sources,
    TRY_CAST(NumArticles AS INT)                                   AS num_articles,
    TRY_CAST(AvgTone AS DOUBLE)                                    AS avg_tone,        -- -100..+100
    NULLIF(ActionGeo_CountryCode, '')                              AS country_fips,    -- where it happened (FIPS)
    NULLIF(ActionGeo_FullName, '')                                 AS action_geo_name,
    NULLIF(SOURCEURL, '')                                          AS source_url,      -- the article we cite
    DATEADDED                                                      AS date_added,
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
SELECT * EXCEPT (rn) FROM ranked WHERE rn = 1;

-- ---------------------------------------------------------------------------------------------- articles
CREATE OR REFRESH MATERIALIZED VIEW silver.articles (
  CONSTRAINT article_id_present     EXPECT (article_id IS NOT NULL)                   ON VIOLATION DROP ROW,
  CONSTRAINT published_at_present   EXPECT (published_at IS NOT NULL)                 ON VIOLATION DROP ROW,
  CONSTRAINT tone_in_range          EXPECT (tone IS NULL OR tone BETWEEN -100 AND 100) ON VIOLATION DROP ROW,
  CONSTRAINT title_present          EXPECT (title IS NOT NULL)                        -- warn: some pages have no title
)
COMMENT 'One row per news article (URL), worldwide, from the GDELT GKG: title, outlet, tone, themes, places. Latest crawl wins.'
AS
WITH typed AS (
  SELECT
    GKGRECORDID                                                    AS article_id,
    try_to_timestamp(V21DATE, 'yyyyMMddHHmmss')                    AS published_at,
    NULLIF(V2SourceCommonName, '')                                 AS source_name,     -- e.g. ahram.org.eg
    NULLIF(V2DocumentIdentifier, '')                               AS url,
    NULLIF(regexp_extract(V2ExtrasXML, '<PAGE_TITLE>(.*)</PAGE_TITLE>', 1), '') AS title,
    TRY_CAST(split_part(V15Tone, ',', 1) AS DOUBLE)                AS tone,            -- first value = average tone
    NULLIF(V1Themes, '')                                           AS themes,          -- 'ECON_INFLATION;PROTEST;...'
    NULLIF(V1Locations, '')                                        AS locations,       -- 'type#name#FIPS#adm1#lat#lon#id;...'
    NULLIF(V1Persons, '')                                          AS persons,
    NULLIF(V1Organizations, '')                                    AS organizations,
    _source_file
  FROM bronze.gkg
  WHERE V2SourceCollectionIdentifier = '1'                         -- 1 = web news (others: broadcast, archives...)
),
ranked AS (
  -- The same URL can be re-crawled in a later file: keep the latest version of each article.
  SELECT *, ROW_NUMBER() OVER (PARTITION BY url ORDER BY published_at DESC, article_id DESC) AS rn
  FROM typed
  WHERE url IS NOT NULL
)
SELECT * EXCEPT (rn), CAST(published_at AS DATE) AS published_date FROM ranked WHERE rn = 1;

-- A list inside one column breaks the first normal form. Explode it into rows, so SQL can join on it.
CREATE OR REFRESH MATERIALIZED VIEW silver.article_themes
COMMENT 'One row per article x GKG theme (V1Themes exploded). Input of the domain bridge in gold.'
AS
SELECT DISTINCT article_id, theme
FROM (SELECT article_id, explode(split(themes, ';')) AS theme FROM silver.articles)
WHERE theme <> '';

-- Where is each country on a map? GDELT gives coordinates for country-level places (type 1): average them.
CREATE OR REFRESH MATERIALIZED VIEW silver.country_centroids
COMMENT 'Average latitude/longitude of each country, from country-level GKG locations. Used by the dashboard map.'
AS
SELECT split_part(loc, '#', 3)                                AS country_fips,
       AVG(TRY_CAST(split_part(loc, '#', 5) AS DOUBLE))       AS lat,
       AVG(TRY_CAST(split_part(loc, '#', 6) AS DOUBLE))       AS lon
FROM (SELECT explode(split(locations, ';')) AS loc FROM silver.articles)
WHERE split_part(loc, '#', 1) = '1' AND split_part(loc, '#', 3) <> ''
GROUP BY ALL;

CREATE OR REFRESH MATERIALIZED VIEW silver.article_countries
COMMENT 'One row per article x country it mentions, with the number of mentions.'
AS
SELECT article_id, split_part(loc, '#', 3) AS country_fips, COUNT(*) AS mentions
FROM (SELECT article_id, explode(split(locations, ';')) AS loc FROM silver.articles)
WHERE split_part(loc, '#', 3) <> ''
GROUP BY ALL;
