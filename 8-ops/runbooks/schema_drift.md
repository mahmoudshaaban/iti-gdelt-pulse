# Runbook: schema drift

**Symptom.** Check `ingest.no_schema_drift` fails (severity **error**). A file does not have the expected
number of columns: **61** for events (`*.export.CSV.zip`), **27** for GKG (`*.gkg.csv.zip`). The file was
refused, so its rows are missing. Related checks that catch drift *inside* loaded rows:
`bronze.events.event_id_numeric`, `bronze.events.day_is_yyyymmdd`, `silver.events.quad_class_valid`.

**Likely causes**
- GDELT changed the file format (a column added or removed). Rare, but it happens to every source.
- The file was cut or edited by a tool that dropped a field.
- In the lab: `python run.py chaos schema_drift` removed the last column of every row.

**Confirm** (SQL with the one-liner in [../README.md](../README.md); agent tools in brackets)
```sql
-- the file and the widths found [get_ingest_log]
SELECT file, feed, status, reason FROM meta.ingest_log WHERE status = 'schema_drift';
-- e.g. reason = 'expected 61 columns, found [60]'
```
Open the file [inspect_file]: compare `column_counts` with `expected_columns`. One width that is
different for **every** row means a format change or a cut; several widths means broken lines.
Compare with the GDELT 2.0 codebook and with `src/pulse/core/gdelt.py` (`EVENT_COLUMNS`, `GKG_COLUMNS`).

**Fix**
1. Decide which case it is:
   - **The file is broken, the format is not** (one file, neighbours are fine): write the proposal
     [write_fix_proposal], then re-load the clean copy with human approval:
     `python run.py triage` -> `y` at `APPROVAL NEEDED`, or Approve on the app's Chaos lab + Ops page. Lab shortcut for a person: `python run.py chaos clear`.
   - **GDELT really changed the format** (every new file drifts): this is a contract change, not an
     incident. A person updates `src/pulse/core/gdelt.py`, the bronze contract (new `version`), and the silver SQL,
     in one reviewed change. Agents never change contracts or code.
2. Never "fix" drift by padding or cutting columns in bronze: raw stays raw (constitution rule 4).

**Verify**
```bash
python run.py build        # "failing": []
```
```sql
SELECT COUNT(*) FROM meta.ingest_log WHERE status = 'schema_drift';   -- 0
```

**Prevent**
- Bronze declares every column explicitly; nothing is inferred, so a new shape cannot slip in silently.
- On Databricks, `read_files` has a fixed schema and `mode => 'FAILFAST'` for the same reason.
