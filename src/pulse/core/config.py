"""Paths and settings in one place. Change things here, not inside the modules.

The project folders are numbered in the order we teach them:
  1-specs  2-contracts  3-semantics  4-pipelines  5-agents  6-apps  7-platforms  8-ops
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]             # iti-gdelt-pulse/

# ---- declarative assets (what people read and change)
CONTRACTS_DIR = ROOT / "2-contracts"                    # one data contract per table (schema + quality checks)
SEMANTICS_DIR = ROOT / "3-semantics"                    # ontology, domains, regions, metrics
ONTOLOGY_FILE = SEMANTICS_DIR / "ontology.yaml"
DOMAINS_FILE = SEMANTICS_DIR / "domains.yaml"           # GKG themes -> news domains (Technology, Economy...)
REGIONS_FILE = SEMANTICS_DIR / "regions.yaml"           # FIPS country codes -> names and world regions
EDITIONS_FILE = SEMANTICS_DIR / "editions.yaml"         # versions of the News Hub (ai_data, world) and the focus rules
SOURCES_FILE = SEMANTICS_DIR / "sources.yaml"           # domain sources next to GDELT: blogs, Hacker News, arXiv, HF, GDELT DOC
SQL_DIR = ROOT / "4-pipelines" / "duckdb"               # silver and gold transformations (DuckDB SQL)
PROMPTS_DIR = ROOT / "5-agents" / "prompts"             # agent system prompts, one markdown file per agent
RUNBOOKS_DIR = ROOT / "8-ops" / "runbooks"              # what to do when a check fails

# ---- data
SAMPLE_DIR = ROOT / "data" / "sample"                   # committed GDELT files: sample/events/*.zip, sample/gkg/*.zip
ONLINE_DIR = ROOT / "data" / "online"                   # files pulled with --online (git-ignored), same layout
SOURCES_DIR = ROOT / "data" / "sample_sources"          # committed bronze files of the domain sources: <kind>/<feed>.json
HISTORY_DIR = ROOT / "data" / "history"                 # 6 months of daily topic counts (committed, small CSV files)
HISTORY_RAW = HISTORY_DIR / "raw"                       # GDELT files used to make them (git-ignored, maintainers only)
FAULTS_DIR = ROOT / "data" / "faults"                   # broken copies made by the chaos lab, same layout
WAREHOUSE = ROOT / "data" / "warehouse" / "gdelt.duckdb"  # the DuckDB database file (git-ignored)
SANDBOX = ROOT / "sandbox"                              # the only folder agents may write to (git-ignored)

# ---- agent limits
MAX_ROWS = 200                      # hard cap on rows any agent query can return
CLAUDE_MODEL = "claude-opus-5-6"    # live mode model (needs 30-day data retention on the API account)
FOCUS_REGION = "Middle East & North Africa"   # default filter in the app and the briefing
