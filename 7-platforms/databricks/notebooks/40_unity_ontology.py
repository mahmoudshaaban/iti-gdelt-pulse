# Databricks notebook source
# MAGIC %md
# MAGIC # 40 · Unity Ontology: publish our business meaning into Unity Catalog
# MAGIC
# MAGIC > **Status:** written for Databricks Free Edition / serverless, **not yet tested on a workspace**. Unity Ontology may
# MAGIC > not be enabled on every workspace or on Free Edition, and its API may change; check the docs before running.
# MAGIC > Docs: https://docs.databricks.com/unity-ontology/
# MAGIC
# MAGIC **Lesson.** Unity Ontology (Unity Catalog's governed context layer) stores *Pages*: short, reviewed definitions of
# MAGIC business terms that Genie, agents and people all read. `3-semantics/build.py` generates one page per:
# MAGIC
# MAGIC * **metric** (formula + which metric view to query, e.g. `MEASURE(article_count)` on `gold.mv_articles`)
# MAGIC * **news domain** (meaning, the GKG theme patterns behind it, how to filter "any" vs "primary" domain)
# MAGIC * **CAMEO event type** (code, quad class, how to filter)
# MAGIC * **world region** (its countries with their FIPS codes)
# MAGIC
# MAGIC into `3-semantics/generated/unity_pages.json`. Pages are created as **DRAFT**: a domain expert reviews and publishes
# MAGIC them in the Ontology Manager UI. That is the human-in-the-loop for *meaning*, the same idea as the approval gate
# MAGIC for *actions* in the agents.

# COMMAND ----------

import json
import os

import requests
from databricks.sdk import WorkspaceClient

ROOT = os.path.abspath(os.path.join(os.getcwd(), "..", "..", ".."))   # bundle root: see 00_setup
dbutils.widgets.text("catalog", "iti_gdelt")
catalog = dbutils.widgets.get("catalog")

with open(os.path.join(ROOT, "3-semantics", "generated", "unity_pages.json"), encoding="utf-8") as f:
    pages = json.loads(f.read().replace("iti_gdelt.", f"{catalog}."))   # generated for the default catalog
print(f"{len(pages)} pages to publish, e.g.:", json.dumps(pages[0], indent=2)[:400])

# COMMAND ----------

w = WorkspaceClient()                          # inside a notebook it authenticates as you automatically
headers = w.config.authenticate()              # {'Authorization': 'Bearer ...'}
url = f"{w.config.host}/api/2.0/knowledge/pages"

for page in pages:
    resp = requests.post(url, headers=headers, json=page, timeout=30)
    print(resp.status_code, page["display_name"], "" if resp.ok else resp.text[:200])
