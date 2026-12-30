# Databricks notebook source
# MAGIC %md
# MAGIC # 25 · Semantic layer: two Unity Catalog metric views built from the ontology
# MAGIC
# MAGIC > **Status:** written for Databricks Free Edition / serverless, **not yet tested on a workspace**.
# MAGIC > Metric views need a recent runtime (YAML version 1.1, DBR 17.2+); serverless is on a recent one.
# MAGIC
# MAGIC **Lesson.** "Average tone" must mean the same thing in the dashboard, in Genie and in the agents' answers.
# MAGIC `3-semantics/generated/metric_view.sql` is **generated** from `3-semantics/ontology.yaml` by `3-semantics/build.py`,
# MAGIC so each formula is written once:
# MAGIC
# MAGIC | metric view | fact (one per view) | joined dimensions (many-to-one) | measures |
# MAGIC |---|---|---|---|
# MAGIC | `gold.mv_events` | `gold.fct_events_daily` | `dim_country`, `dim_cameo_root` | event_count, event_coverage, avg_tone, avg_goldstein, conflict_share |
# MAGIC | `gold.mv_articles` | `gold.fct_articles` | `dim_country` (primary country), `dim_domain` (primary domain) | article_count, source_count, article_tone |
# MAGIC
# MAGIC Why not join `gold.bridge_article_domain` into `mv_articles`? An article can cover several domains, so that join is
# MAGIC many-to-many and would count the article once per domain. The metric view uses the **primary** domain; Genie and the
# MAGIC agents use the bridge for "any article that touches Technology". The comment at the top of the SQL file explains it.

# COMMAND ----------

import os

ROOT = os.path.abspath(os.path.join(os.getcwd(), "..", "..", ".."))   # bundle root: see 00_setup
dbutils.widgets.text("catalog", "iti_gdelt")
catalog = dbutils.widgets.get("catalog")

with open(os.path.join(ROOT, "3-semantics", "generated", "metric_view.sql"), encoding="utf-8") as f:
    ddl = f.read().replace("iti_gdelt.", f"{catalog}.")          # the file is generated for the default catalog

# The file holds two CREATE statements, each ending with a line `$$;`. spark.sql runs one statement at a time.
body = "\n".join(line for line in ddl.splitlines() if not line.startswith("--"))
statements = [s.strip() + "\n$$" for s in body.split("\n$$;") if s.strip()]
for stmt in statements:
    spark.sql(stmt)
    print("created", stmt.splitlines()[0].replace("CREATE OR REPLACE VIEW ", ""))

# COMMAND ----------

# MAGIC %md ## Query them like Genie does: pick dimensions, ask for measures by name with `MEASURE(...)`

# COMMAND ----------

display(spark.sql(f"""
    SELECT region, MEASURE(event_count) AS events, MEASURE(avg_tone) AS tone, MEASURE(conflict_share) AS conflict
    FROM {catalog}.gold.mv_events
    GROUP BY ALL ORDER BY events DESC"""))

# COMMAND ----------

display(spark.sql(f"""
    SELECT domain, MEASURE(article_count) AS articles, MEASURE(source_count) AS outlets, MEASURE(article_tone) AS tone
    FROM {catalog}.gold.mv_articles
    WHERE region = 'Middle East & North Africa'
    GROUP BY ALL ORDER BY articles DESC"""))
