# Databricks notebook source
# MAGIC %md
# MAGIC # 00 · Setup: catalog, schemas, volume, reference tables
# MAGIC
# MAGIC > **Status:** tested on Databricks Free Edition (serverless), 2026-12-30.
# MAGIC
# MAGIC **Lesson.** Unity Catalog organises data as `catalog.schema.table`. We use one catalog with one schema per layer,
# MAGIC the same names as the DuckDB file, so every SQL file and data contract works on both engines:
# MAGIC
# MAGIC | schema | holds | written by |
# MAGIC |---|---|---|
# MAGIC | `meta` | ingest ledger, check results, the `files` volume | 10_stage_files, 20_quality |
# MAGIC | `ref` | reference data from the semantic layer (countries, domains, CAMEO codes) | **this notebook** |
# MAGIC | `bronze`, `silver`, `gold` | the medallion layers | the Lakeflow pipeline |
# MAGIC
# MAGIC The `ref` tables come from `3-semantics/*.yaml` through `src/pulse/semantics/ontology.py`, the **same code** the DuckDB
# MAGIC pipeline calls (`load_reference` in `src/pulse/pipelines/build.py`). Meaning is written once, in YAML.
# MAGIC
# MAGIC Safe to run again and again: everything is `IF NOT EXISTS` or overwritten with the same content.

# COMMAND ----------

# MAGIC %md PyYAML is usually preinstalled on serverless; installing it makes the notebook independent of the environment version.

# COMMAND ----------

# MAGIC %pip install --quiet pyyaml

# COMMAND ----------

import os
import sys

# This notebook lives in <bundle root>/7-platforms/databricks/notebooks/. On serverless the working directory is the
# notebook's own folder, so the bundle root (iti-gdelt-pulse/) is three levels up. src/ holds the shared `pulse` package.
ROOT = os.path.abspath(os.path.join(os.getcwd(), "..", "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))

from pulse.core.gdelt import FEEDS
from pulse.semantics import ontology as semantics

dbutils.widgets.text("catalog", "iti_gdelt")     # the job passes its `catalog` parameter into this widget
catalog = dbutils.widgets.get("catalog")

# COMMAND ----------

# MAGIC %md ## 1. Catalog, schemas and the `meta.files` volume

# COMMAND ----------

try:
    spark.sql(f"CREATE CATALOG IF NOT EXISTS {catalog}")
except Exception as err:  # noqa: BLE001 - Free Edition or no permission: deploy with --var catalog=workspace instead
    print(f"could not create catalog {catalog} ({err}); it must exist already")
spark.sql(f"USE CATALOG {catalog}")
for schema in ["meta", "ref", "bronze", "silver", "gold"]:
    spark.sql(f"CREATE SCHEMA IF NOT EXISTS {schema}")

# One volume, one folder per purpose, each split by feed (events / gkg). See src/pulse/platforms/spark_ingest.py.
spark.sql("CREATE VOLUME IF NOT EXISTS meta.files "
          "COMMENT 'landing/<feed> staged files, raw/<feed> online zips, faults/<feed> chaos lab, sandbox agent output'")
base = f"/Volumes/{catalog}/meta/files"
for folder in ["landing", "raw", "faults"]:
    for feed in FEEDS:
        os.makedirs(f"{base}/{folder}/{feed}", exist_ok=True)   # volumes behave like normal folders in Python
os.makedirs(f"{base}/sandbox", exist_ok=True)

# COMMAND ----------

# MAGIC %md ## 2. Reference tables from the semantic layer (same names and columns as DuckDB)

# COMMAND ----------

ref_tables = {
    "countries": ("country_fips STRING, country_name STRING, region STRING", semantics.country_rows()),
    "domains": ("domain STRING, description STRING, sort_order INT, min_hits INT", semantics.domain_rows()),
    "domain_rules": ("domain STRING, theme_pattern STRING", semantics.domain_rule_rows()),
    "cameo_root": ("event_root_code STRING, event_root_name STRING, quad_class INT, quad_class_name STRING",
                   semantics.cameo_rows()),
}
for name, (schema, rows) in ref_tables.items():
    (spark.createDataFrame(rows, schema)                  # an explicit schema: no type guessing
          .write.mode("overwrite").option("overwriteSchema", "true")
          .saveAsTable(f"ref.{name}"))
    print(f"ref.{name}: {len(rows)} rows")

display(spark.sql("SELECT region, COUNT(*) AS countries FROM ref.countries GROUP BY region ORDER BY countries DESC"))
