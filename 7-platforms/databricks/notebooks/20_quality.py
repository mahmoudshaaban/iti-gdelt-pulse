# Databricks notebook source
# MAGIC %md
# MAGIC # 20 · Data contracts: the same checks as the laptop demo
# MAGIC
# MAGIC > **Status:** written for Databricks Free Edition / serverless, **not yet tested on a workspace**.
# MAGIC
# MAGIC **Lesson.** The pipeline's expectations already dropped bad rows *inside* silver. These checks look at the
# MAGIC result from the outside: is bronze complete, did any file fail, does gold reconcile with silver, is every
# MAGIC domain and country known?
# MAGIC
# MAGIC They are generated from `2-contracts/*.yaml` by `src/pulse/quality.py`, the **same files and the same code**
# MAGIC DuckDB uses: one contract, two engines. That works because the gold tables have identical names and columns,
# MAGIC and every check is portable SQL (`information_schema.columns`, `COUNT`, `CASE`).
# MAGIC Results go to `meta.dq_results`, where the pipeline-ops agent, the dashboard's *Data trust* page and Genie read them.

# COMMAND ----------

# MAGIC %pip install --quiet pyyaml

# COMMAND ----------

import os
import sys

ROOT = os.path.abspath(os.path.join(os.getcwd(), "..", "..", ".."))   # bundle root: see 00_setup
sys.path.insert(0, os.path.join(ROOT, "src"))

from pulse.quality import run_checks, summary
from pulse.warehouse import SparkWarehouse

dbutils.widgets.text("catalog", "iti_gdelt")
catalog = dbutils.widgets.get("catalog")

# SparkWarehouse runs `USE CATALOG <catalog>`: the contracts say gold.fct_articles (two parts), and
# information_schema.columns then means <catalog>.information_schema.columns, exactly like DuckDB's.
results = run_checks(SparkWarehouse(spark, catalog))

rows = [(r.id, r.contract, r.layer, r.severity, r.passed, r.bad, r.description, r.remedy) for r in results]
(spark.createDataFrame(rows, "id STRING, contract STRING, layer STRING, severity STRING, passed BOOLEAN, bad INT, "
                             "description STRING, remedy STRING")      # same columns as the DuckDB meta.dq_results
      .write.mode("overwrite").option("overwriteSchema", "true").saveAsTable("meta.dq_results"))

s = summary(results)
print(f"checks passing: {s['passed']}/{s['total']}  errors: {len(s['errors'])}  warnings: {len(s['warnings'])}")
display(spark.sql("""SELECT id, contract, layer, severity, passed, bad, description
                     FROM meta.dq_results ORDER BY passed, severity, id"""))
# The job does NOT fail here on purpose: the next task (agents) is what reacts to failing checks.
