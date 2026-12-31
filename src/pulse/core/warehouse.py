"""One tiny interface for both engines, so quality checks and agents do not care where data lives.

    wh = DuckDBWarehouse(path)          # laptop demo
    wh = DatabricksWarehouse(...)       # Databricks demo (SQL warehouse)
    rows = wh.query("SELECT ...")       # -> list of dicts, same shape on both
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Protocol


class Warehouse(Protocol):
    name: str

    def query(self, sql: str) -> list[dict[str, Any]]: ...


class DuckDBWarehouse:
    """Opens the DuckDB file. read_only=True is what agents get: the engine itself refuses writes."""

    name = "duckdb"

    engine = "duckdb"                  # which contracts apply (a contract may list `engines`)

    def __init__(self, path: Path | None = None, read_only: bool = True, con: Any = None) -> None:
        import duckdb

        # Either open the file, or reuse a connection the pipeline already holds.
        self.con = con if con is not None else duckdb.connect(str(path), read_only=read_only)

    def query(self, sql: str) -> list[dict[str, Any]]:
        cur = self.con.execute(sql)
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, row, strict=True)) for row in cur.fetchall()]


class DatabricksWarehouse:
    """Runs SQL on a Databricks SQL warehouse with the databricks-sql-connector package.

    Reads DATABRICKS_HOST, DATABRICKS_HTTP_PATH and DATABRICKS_TOKEN from the environment
    (inside a Databricks notebook, use spark instead: see SparkWarehouse).
    `catalog` is set as default, so the shared SQL can say bronze.events, gold.dim_country, ...
    """

    name = "databricks"

    engine = "databricks"              # which contracts apply (a contract may list `engines`)

    def __init__(self, catalog: str) -> None:
        from databricks import sql as dbsql  # pip install databricks-sql-connector

        self.con = dbsql.connect(
            server_hostname=os.environ["DATABRICKS_HOST"].removeprefix("https://"),
            http_path=os.environ["DATABRICKS_HTTP_PATH"],
            access_token=os.environ["DATABRICKS_TOKEN"],
            catalog=catalog,
        )

    def query(self, sql: str) -> list[dict[str, Any]]:
        with self.con.cursor() as cur:
            cur.execute(sql)
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, row, strict=True)) for row in cur.fetchall()]


class SparkWarehouse:
    """Inside a Databricks notebook: same interface on top of the notebook's `spark` session."""

    name = "databricks"

    engine = "databricks"              # which contracts apply (a contract may list `engines`)

    def __init__(self, spark: Any, catalog: str) -> None:
        self.spark = spark
        spark.sql(f"USE CATALOG {catalog}")

    def query(self, sql: str) -> list[dict[str, Any]]:
        return [r.asDict() for r in self.spark.sql(sql).collect()]

    def query_bound(self, sql: str, params: list[Any]) -> list[dict[str, Any]]:
        """Bound parameters: each ? in the SQL takes the next value, as data, never as SQL text (Spark 3.5+)."""
        return [r.asDict() for r in self.spark.sql(sql, args=params).collect()]
