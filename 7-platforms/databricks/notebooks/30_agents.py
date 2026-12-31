# Databricks notebook source
# MAGIC %md
# MAGIC # 30 · Agents on Databricks: the same three agents, a different warehouse
# MAGIC
# MAGIC > **Status:** tested on Databricks Free Edition (serverless), 2026-12-30 (offline agents; live Claude not run).
# MAGIC
# MAGIC **Lesson.** The agent code (`src/pulse/agents/team.py`, `src/pulse/agents/harness.py`, prompts in `5-agents/prompts/`) does not
# MAGIC know which engine it talks to. On the laptop it gets a DuckDB connection; here it gets `SparkWarehouse(spark)`.
# MAGIC Same tools, same SQL guard, same approval gate, same trace. Only the `Context` changes:
# MAGIC
# MAGIC | Context field | laptop (`src/pulse/apps/local.py`) | Databricks (this notebook) |
# MAGIC |---|---|---|
# MAGIC | `wh` | `DuckDBWarehouse(read_only=True)` | `SparkWarehouse(spark, catalog)` |
# MAGIC | `sandbox` | `sandbox/` | `/Volumes/<catalog>/meta/files/sandbox` |
# MAGIC | `file_dirs` | `data/faults`, `data/online`, `data/sample` | volume `faults/`, volume `raw/`, `data/sample` (each with `events/` and `gkg/`) |
# MAGIC | `reingest` | `pipeline.reingest` (DuckDB) | `spark_ingest.reingest` (re-stage into the volume) |
# MAGIC
# MAGIC * `live_agents = false` (default): the scripted planner plays the model. Free, repeatable, no key needed.
# MAGIC * `live_agents = true`: Claude decides which tools to call. Needs the key in a secret scope (never in code):
# MAGIC   `databricks secrets create-scope gdelt_pulse` then `databricks secrets put-secret gdelt_pulse anthropic_api_key`.
# MAGIC
# MAGIC **Read-only on Databricks** is enforced by permissions, not by code: run this job as a principal that has only
# MAGIC `SELECT` on `gold` and `meta` (Unity Catalog `GRANT`). The SQL guard is the second line of defence.

# COMMAND ----------

# MAGIC %pip install --quiet anthropic pyyaml

# COMMAND ----------

import os
import sys

ROOT = os.path.abspath(os.path.join(os.getcwd(), "..", "..", ".."))   # bundle root: see 00_setup
sys.path.insert(0, os.path.join(ROOT, "src"))

from pulse.agents.harness import run_agent
from pulse.agents.planner import ScriptedLLM
from pulse.agents.team import AGENTS, Context
from pulse.core.config import SAMPLE_DIR
from pulse.core.warehouse import SparkWarehouse
from pulse.platforms import spark_ingest as si

dbutils.widgets.text("catalog", "iti_gdelt")
dbutils.widgets.text("secret_scope", "gdelt_pulse")
dbutils.widgets.text("live_agents", "false")
dbutils.widgets.text("approve_reingest", "false")     # a human sets this to true when re-running interactively
catalog = dbutils.widgets.get("catalog")
live = dbutils.widgets.get("live_agents").lower() == "true"
approved = dbutils.widgets.get("approve_reingest").lower() == "true"

if live:
    from pulse.agents.llm import ClaudeLLM

    os.environ["ANTHROPIC_API_KEY"] = dbutils.secrets.get(dbutils.widgets.get("secret_scope"), "anthropic_api_key")
    make_llm = lambda agent_name: ClaudeLLM()                       # noqa: E731
else:
    make_llm = lambda agent_name: ScriptedLLM(agent_name)           # noqa: E731

vols = si.Volumes(catalog)
# In a scheduled job nobody can click "approve", so the default answer is NO (safe default).
approve = lambda tool, args: approved                               # noqa: E731
ctx = Context(
    wh=SparkWarehouse(spark, catalog),
    sandbox=vols.sandbox,                                           # /Volumes/<catalog>/meta/files/sandbox
    file_dirs=[vols.faults, vols.raw, SAMPLE_DIR],                  # faults first: the broken copy wins, like on the laptop
    reingest=lambda name: si.reingest(spark, name, SAMPLE_DIR, vols),
    make_llm=make_llm,
    approve=approve,
)


def show(trace):
    """Print every tool call (name, risk, status), then the answer and its sources."""
    print(f"[{trace.agent}] {trace.llm}")
    for s in trace.steps:
        if s["kind"] == "tool":
            print(f"  -> {s['name']} ({s.get('risk', '')}, {s.get('status', '')}) {str(s.get('input', ''))[:120]}")
    for p in trace.pending:
        print("  waiting for approval:", p)
    displayHTML(f"<pre style='white-space:pre-wrap'>{trace.answer}</pre>")

# COMMAND ----------

# MAGIC %md ## Analyst: a news question answered with SQL on gold, with article links

# COMMAND ----------

show(run_agent(AGENTS["analyst"](ctx), "Latest technology news in Egypt", make_llm("analyst"), approve))

# COMMAND ----------

show(run_agent(AGENTS["analyst"](ctx), "Which regions have the most news?", make_llm("analyst"), approve))

# COMMAND ----------

# MAGIC %md ## Briefing supervisor: delegates questions to the analyst, saves the briefing in the sandbox volume

# COMMAND ----------

show(run_agent(AGENTS["briefing"](ctx), "Write today's briefing on Egypt and MENA.", make_llm("briefing"), approve))

# COMMAND ----------

# MAGIC %md ## Pipeline-ops: diagnoses failing checks; re-loading data waits for `approve_reingest = true`

# COMMAND ----------

task = "Data quality checks are failing. Diagnose and fix."
show(run_agent(AGENTS["pipeline-ops"](ctx), task, make_llm("pipeline-ops"), approve))
