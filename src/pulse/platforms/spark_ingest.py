"""Databricks staging: GDELT .zip files -> .tsv.gz in a Unity Catalog volume, plus the ingest ledger.

STATUS: tested on Databricks Free Edition (serverless), 2026-12-30.

Why this step exists: Spark (and so Auto Loader) cannot read .zip files. So a small Python step opens each zip,
checks it with the SAME read_rows() the DuckDB pipeline uses (src/pulse/pipelines/ingest.py), and:
  - good file -> writes its lines, unchanged, to  /Volumes/<catalog>/meta/files/landing/<feed>/<zip name>.tsv.gz
                 (one folder per feed: the pipeline has one streaming table per folder, bronze.events and bronze.gkg)
  - bad file  -> writes nothing there, only a ledger row in meta.ingest_log (status corrupt / empty / schema_drift)

Volume layout (one volume, meta.files, one sub-folder per purpose, each split by feed):
    landing/events/  landing/gkg/     staged good files, read by the Lakeflow pipeline (Auto Loader)
    raw/events/      raw/gkg/         zips pulled from GDELT (online_files > 0) and the sample, re-packed (see below)
    faults/events/   faults/gkg/      broken copies made by the chaos lab (they win over the clean twin)
    sandbox/                          the only place agents write (fix proposals, briefings)

A Databricks surprise worth teaching: when `databricks bundle deploy` uploads data/sample/, the workspace UNPACKS
every .zip (20261215060000.export.CSV.zip arrives as the plain file 20261215060000.export.CSV). So repack_sample()
zips them again into raw/<feed>/, and every check downstream still sees the real GDELT format.

Used by 7-platforms/databricks/notebooks/10_stage_files.py and, for the approved re-load, 30_agents.py.
Everything here needs a live `spark` session, so it only runs inside Databricks.
"""
from __future__ import annotations

import gzip
import io
import zipfile
from pathlib import Path
from typing import Any

from pulse.core.gdelt import FEEDS, feed_of
from pulse.pipelines.ingest import read_rows


class Volumes:
    """The folders of the demo. Volumes look like normal folders to Python, so Path, open() and glob() just work."""

    def __init__(self, catalog: str) -> None:
        base = Path(f"/Volumes/{catalog}/meta/files")
        self.landing = base / "landing"      # landing/<feed>/*.tsv.gz  (good files only)
        self.raw = base / "raw"              # raw/<feed>/*.zip         (online files)
        self.faults = base / "faults"        # faults/<feed>/*.zip      (chaos lab)
        self.sandbox = base / "sandbox"      # agent output

    def feed_dirs(self, folder: Path) -> list[Path]:
        """folder/events, folder/gkg: the per-feed sub-folders of landing, raw or faults."""
        return [folder / feed for feed in FEEDS]


def setup_ledger(spark: Any) -> None:
    """meta.ingest_log with the SAME columns as the DuckDB ledger, so 2-contracts/meta.ingest_log.yaml runs unchanged."""
    spark.sql("""CREATE TABLE IF NOT EXISTS meta.ingest_log (
                   file STRING, feed STRING, status STRING, rows_loaded INT, reason STRING, loaded_at TIMESTAMP)""")
    if "feed" not in spark.table("meta.ingest_log").columns:        # a ledger from the older events-only draft
        spark.sql("ALTER TABLE meta.ingest_log ADD COLUMNS (feed STRING)")


def already_loaded(spark: Any, name: str) -> bool:
    rows = spark.sql("SELECT status FROM meta.ingest_log WHERE file = :f", args={"f": name}).collect()
    return bool(rows) and rows[0]["status"] == "loaded"


def record(spark: Any, name: str, feed: str, status: str, rows: int, reason: str) -> None:
    """Upsert one ledger row. MERGE = 'insert or replace' in Delta Lake (DuckDB: INSERT OR REPLACE)."""
    spark.sql(
        """MERGE INTO meta.ingest_log t
           USING (SELECT :f AS file, :feed AS feed, :s AS status, CAST(:n AS INT) AS rows_loaded, :r AS reason,
                         current_timestamp() AS loaded_at) s
           ON t.file = s.file
           WHEN MATCHED THEN UPDATE SET *
           WHEN NOT MATCHED THEN INSERT *""",
        args={"f": name, "feed": feed, "s": status, "n": str(rows), "r": reason},
    )


def stage_file(spark: Any, path: Path, vols: Volumes, force: bool = False) -> str:
    """Check one zip and stage it. Returns the status. Safe to call again (skips files already loaded)."""
    if already_loaded(spark, path.name) and not force:
        return "skipped"                                            # idempotency, like the DuckDB ledger
    feed = feed_of(path.name).name                                  # events | gkg, from the file name
    status, rows, reason = read_rows(path)                          # the same checks as DuckDB: opens? rows? width?
    if status == "loaded":
        out_dir = vols.landing / feed
        out_dir.mkdir(parents=True, exist_ok=True)
        # The lines go out exactly as they came in: TAB-joined, no quoting. Bronze splits them on TAB again.
        text = "".join("\t".join(r) + "\n" for r in rows)
        (out_dir / f"{path.name}.tsv.gz").write_bytes(gzip.compress(text.encode("utf-8")))   # one whole-file write
    record(spark, path.name, feed, status, len(rows), reason)
    return status


def zip_bytes(inner_name: str, data: bytes) -> bytes:
    """Build a zip in memory. Volumes accept whole-file writes only: zipfile writing straight to /Volumes
    fails with 'Input/output error', because it jumps back to fix the header. So build it here, write once."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(inner_name, data)
    return buf.getvalue()


def repack_sample(sample_dir: Path, vols: Volumes) -> int:
    """Zip again the sample files the workspace unpacked on upload; write them to raw/<feed>/. Returns how many.

    On a laptop (or if the zips arrived intact) there is nothing to do and it returns 0.
    """
    count = 0
    for feed in FEEDS.values():
        inner_suffix = feed.suffix.removesuffix(".zip")                # .export.CSV or .gkg.csv
        for plain in sorted((sample_dir / feed.name).glob(f"*{inner_suffix}")):
            target = vols.raw / feed.name / f"{plain.name}.zip"        # back to the GDELT name
            if target.exists() and zipfile.is_zipfile(target):
                continue                                               # already re-packed on an earlier run
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(zip_bytes(plain.name, plain.read_bytes()))   # same inner name as the original zip
            count += 1
    return count


def input_files(sample_dir: Path, vols: Volumes) -> list[Path]:
    """Sample + online files for both feeds; a broken copy (chaos lab) replaces its clean twin of the same name."""
    files: dict[str, Path] = {}
    for folder in (sample_dir, vols.raw, vols.faults):              # later folders override earlier ones
        for feed in FEEDS:
            if (folder / feed).exists():
                files.update({p.name: p for p in sorted((folder / feed).glob("*.zip"))})
    return list(files.values())


def inject_fault(spark: Any, fault: str, sample_dir: Path, vols: Volumes) -> str:
    """Chaos lab on Databricks (corrupt_zip or schema_drift): break a copy of the newest EVENTS sample file.

    The next staging run sees the broken copy, records it as failed, and a contract check turns red
    (ingest.no_corrupt_files or ingest.no_schema_drift). Rows already in bronze stay: Auto Loader never re-reads a file.
    """
    clean = [p for folder in (sample_dir, vols.raw) for p in (folder / "events").glob("*.zip")]   # never a broken copy
    src = max(clean, key=lambda p: p.name)                          # the newest clean events zip (sample or re-packed)
    out_dir = vols.faults / "events"
    out_dir.mkdir(parents=True, exist_ok=True)
    data = src.read_bytes()
    if fault == "corrupt_zip":
        (out_dir / src.name).write_bytes(data[: len(data) // 2])     # half a zip cannot be opened
    elif fault == "schema_drift":
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            inner = zf.namelist()[0]
            lines = zf.read(inner).decode("utf-8").splitlines()
        short = "\n".join("\t".join(line.split("\t")[:-1]) for line in lines)   # drop the last column
        (out_dir / src.name).write_bytes(zip_bytes(inner, (short + "\n").encode("utf-8")))   # one write: see zip_bytes
    else:
        raise ValueError(f"unknown fault {fault!r}: use corrupt_zip or schema_drift")
    spark.sql("DELETE FROM meta.ingest_log WHERE file = :f", args={"f": src.name})   # so staging looks at it again
    return src.name


def reingest(spark: Any, name: str, sample_dir: Path, vols: Volumes) -> dict[str, Any]:
    """The pipeline-ops agent's EXTERNAL action (after a human approves): drop the broken copy, stage the clean one."""
    if "/" in name or ".." in name:
        return {"ok": False, "reason": "give a file name, not a path"}
    try:
        feed = feed_of(name).name
    except ValueError as err:
        return {"ok": False, "reason": str(err)}
    (vols.faults / feed / name).unlink(missing_ok=True)
    clean = next((d / feed / name for d in (vols.raw, sample_dir) if (d / feed / name).exists()), None)
    if clean is None:
        return {"ok": False, "reason": f"no clean copy of {name}"}
    status = stage_file(spark, clean, vols, force=True)
    return {"ok": status == "loaded", "status": status,
            "next_step": "Run the job again (or the pipeline + quality tasks) to refresh silver, gold and the checks."}
