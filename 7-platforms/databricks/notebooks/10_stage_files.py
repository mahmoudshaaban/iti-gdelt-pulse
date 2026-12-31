# Databricks notebook source
# MAGIC %md
# MAGIC # 10 · Stage files: zip → tsv.gz in a volume, with an ingest ledger
# MAGIC
# MAGIC > **Status:** tested on Databricks Free Edition (serverless), 2026-12-30.
# MAGIC
# MAGIC **Lesson.** GDELT publishes two zips every 15 minutes: an **events** file (61 columns) and a **gkg** file
# MAGIC (27 columns, one row per news article). Spark cannot read zip, so this step checks each file with the
# MAGIC **same** `read_rows()` the DuckDB pipeline uses and puts good ones into the volume, one folder per feed:
# MAGIC
# MAGIC ```
# MAGIC data/sample/events/*.zip ─┐  check: opens? rows? 61 columns?  ──► /Volumes/<catalog>/meta/files/landing/events/*.tsv.gz
# MAGIC data/sample/gkg/*.zip    ─┘  check: opens? rows? 27 columns?  ──► /Volumes/<catalog>/meta/files/landing/gkg/*.tsv.gz
# MAGIC                               bad file? ──► one row in meta.ingest_log (status + reason), nothing staged
# MAGIC ```
# MAGIC
# MAGIC Bad files are **recorded, not loaded**. Re-running is safe: files already loaded are skipped (idempotency).
# MAGIC
# MAGIC Parameters: `online_files` > 0 also pulls the latest N x 15-minute slots from GDELT, worldwide (needs internet
# MAGIC access from serverless); `inject_fault` = `corrupt_zip` or `schema_drift` breaks the newest events file on purpose
# MAGIC (the chaos lab), so you can watch a contract check turn red and the pipeline-ops agent react.

# COMMAND ----------

import os
import sys
from collections import Counter

ROOT = os.path.abspath(os.path.join(os.getcwd(), "..", "..", ".."))   # bundle root: see 00_setup
sys.path.insert(0, os.path.join(ROOT, "src"))

from pulse.core.config import SAMPLE_DIR  # <bundle root>/data/sample, uploaded by `databricks bundle deploy`
from pulse.platforms import spark_ingest as si

dbutils.widgets.text("catalog", "iti_gdelt")
dbutils.widgets.text("online_files", "0")
dbutils.widgets.text("inject_fault", "none")
catalog = dbutils.widgets.get("catalog")
online_files = int(dbutils.widgets.get("online_files"))
fault = dbutils.widgets.get("inject_fault")

spark.sql(f"USE CATALOG {catalog}")
vols = si.Volumes(catalog)
si.setup_ledger(spark)

# COMMAND ----------

# The workspace unpacks .zip files when the bundle uploads them, so zip the sample again into raw/<feed>/.
# (A real lesson: a platform can change your files in transit. Check what actually arrived.)
print("re-packed", si.repack_sample(SAMPLE_DIR, vols), "sample files into", vols.raw)

# Optional: the live feed, for the whole world. Same download code as `python run.py build --online N` on the laptop.
if online_files > 0:
    from pulse.core.gdelt import recent_timestamps
    from pulse.pipelines.fetch import download_slot

    for ts in recent_timestamps(online_files):
        got = download_slot(ts, vols.raw)            # writes raw/events/*.zip and raw/gkg/*.zip
        print(ts, [p.name for p in got] or "not published yet")

# Optional: the chaos lab.
if fault != "none":
    print("broke", si.inject_fault(spark, fault, SAMPLE_DIR, vols), "with", fault)

# COMMAND ----------

files = si.input_files(SAMPLE_DIR, vols)
if not files:                  # fail loudly: an empty run would "succeed" and leave every table empty
    raise RuntimeError(f"no GDELT files found in {SAMPLE_DIR}, {vols.raw} or {vols.faults}")
statuses = Counter(si.stage_file(spark, path, vols) for path in files)
print(dict(statuses))          # first run: {'loaded': 56} (28 events + 28 gkg); second run: {'skipped': 56}
display(spark.sql("""SELECT feed, status, COUNT(*) AS files, SUM(rows_loaded) AS rows_loaded
                     FROM meta.ingest_log GROUP BY ALL ORDER BY feed, status"""))
