"""Data contracts -> quality checks -> results. The same code runs on DuckDB and on Databricks.

Every file in 2-contracts/ describes tables. From each table we build checks:
  1. schema    : every promised column exists              (generated from `properties`)
  2. required  : no NULLs in a column marked required: true  (generated)
  3. unique    : no duplicates in a column marked unique: true (generated)
  4. quality   : the extra SQL rules written in the contract (as written)
Every check is one SQL query returning one number, `bad`. 0 = pass.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

import yaml

from pulse.core.config import CONTRACTS_DIR
from pulse.core.warehouse import Warehouse


@dataclass
class Check:
    id: str
    contract: str        # the contract file it came from, e.g. silver.events
    layer: str           # ingest | bronze | silver | gold
    severity: str        # error | warn
    description: str
    sql: str
    remedy: str


@dataclass
class CheckResult:
    id: str
    contract: str
    layer: str
    severity: str
    passed: bool
    bad: int             # number of violations (0 = pass); -1 if the query itself failed
    description: str
    remedy: str


def load_contracts() -> list[dict[str, Any]]:
    """Every *.yaml in 2-contracts/, sorted by name so the order is always the same."""
    contracts = []
    for path in sorted(CONTRACTS_DIR.glob("*.yaml")):
        with open(path, encoding="utf-8") as f:
            contracts.append(yaml.safe_load(f))
    return contracts


def checks_for_table(contract_id: str, table: dict[str, Any]) -> list[Check]:
    """Turn one table entry of a contract into checks."""
    name, layer = table["name"], table.get("layer", "")
    schema, tbl = name.split(".")
    props = table.get("properties", [])
    out: list[Check] = []

    if props:   # 1. schema: the promised columns exist (information_schema works the same on both engines)
        expected = ", ".join(f"('{p['name'].lower()}')" for p in props)
        out.append(Check(
            f"{name}.schema", contract_id, layer, "error", f"{name} has all {len(props)} columns the contract promises.",
            f"SELECT COUNT(*) AS bad FROM (VALUES {expected}) AS expected(col) "
            f"WHERE col NOT IN (SELECT lower(column_name) FROM information_schema.columns "
            f"WHERE table_schema = '{schema}' AND table_name = '{tbl}')",
            "A column was renamed or dropped upstream. Fix the SQL, or change the contract on purpose (new version).",
        ))
    for p in props:
        col = p["name"]          # plain names only: quoting differs between DuckDB ("x") and Spark (`x`)
        if p.get("required"):   # 2. required -> no NULLs
            out.append(Check(f"{name}.{col}.required", contract_id, layer, "error", f"{col} is never NULL.",
                             f"SELECT COUNT(*) AS bad FROM {name} WHERE {col} IS NULL",
                             f"Find the rows with {col} IS NULL and the _source_file they came from."))
        if p.get("unique"):     # 3. unique -> no duplicates
            out.append(Check(f"{name}.{col}.unique", contract_id, layer, "error", f"{col} is unique.",
                             f"SELECT COUNT(*) - COUNT(DISTINCT {col}) AS bad FROM {name}",
                             "The de-duplication step is missing or wrong (ROW_NUMBER in the silver SQL)."))
    for q in table.get("quality", []):   # 4. hand-written rules
        out.append(Check(q["id"], contract_id, layer, q.get("severity", "error"),
                         q["description"], q["query"], q.get("remedy", "")))
    return out


def load_checks(engine: str | None = None) -> list[Check]:
    """Every check of every contract. With `engine`, skip contracts whose `engines` list does not name it.

    `engines` is optional in a contract: a new table that exists on DuckDB only (not yet on Databricks) says
    `engines: [duckdb]`, so the Databricks job is not failed by tables it was never asked to build.
    """
    return [c for contract in load_contracts() if engine is None or engine in contract.get("engines", [engine])
            for table in contract["schema"] for c in checks_for_table(contract["id"], table)]


def run_checks(wh: Warehouse) -> list[CheckResult]:
    """Execute every check. A query that errors counts as a failed check, not a crash."""
    results = []
    for c in load_checks(getattr(wh, "engine", None)):
        remedy = c.remedy
        try:
            bad = int(wh.query(c.sql)[0]["bad"] or 0)
        except Exception as err:  # noqa: BLE001 - a broken table must show up as a failed check
            bad, remedy = -1, f"check query failed: {err}. {c.remedy}"
        results.append(CheckResult(c.id, c.contract, c.layer, c.severity, bad == 0, bad, c.description, remedy))
    return results


def summary(results: list[CheckResult]) -> dict[str, Any]:
    """Counts for the app and the CLI: passed, failed errors, failed warnings."""
    return {
        "total": len(results),
        "passed": sum(r.passed for r in results),
        "errors": [asdict(r) for r in results if not r.passed and r.severity == "error"],
        "warnings": [asdict(r) for r in results if not r.passed and r.severity == "warn"],
    }
