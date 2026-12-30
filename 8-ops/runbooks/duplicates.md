# Runbook: duplicate flood

**Symptom.** Check `bronze.events.no_duplicate_flood` (or `bronze.gkg.no_duplicate_flood`) fails, severity
**warn**. A file holds many more rows than distinct IDs (more than 1.5 rows per `GlobalEventID` or `GKGRECORDID`).

**Why only a warning?** Silver removes duplicates with `ROW_NUMBER() ... WHERE rn = 1`, so answers stay
right. The `*.unique` checks on silver prove it. Bronze is still bloated and should be cleaned.

**Likely causes**
- The source sent the same rows again (a re-publish or an upstream bug).
- A download step appended to a file instead of replacing it.
- In the lab: `python run.py chaos duplicate_flood` repeated every row three times.

**Confirm** (SQL with the one-liner in [../README.md](../README.md); agent tools in brackets)
```sql
-- files with more rows than distinct events [profile_files]
SELECT _source_file, COUNT(*) AS rows_in_file, COUNT(DISTINCT GlobalEventID) AS distinct_events
FROM bronze.events GROUP BY _source_file
HAVING COUNT(*) > 1.5 * COUNT(DISTINCT GlobalEventID);
-- silver is still clean: both must pass [get_quality_results]
SELECT id, passed FROM meta.dq_results WHERE id LIKE 'silver.%.unique';
```
The ingest log shows the file as `loaded`, because a duplicated file is a valid file. That is why the
agent needs `profile_files` here, not `get_ingest_log`.

**Fix**
1. Write the proposal [write_fix_proposal]: file, rows vs distinct events, "silver unaffected".
2. Re-load the clean copy with human approval: `python run.py triage` -> `y` at `APPROVAL NEEDED`, or Approve
   on the app's Chaos lab + Ops page. The re-load deletes the file's bronze rows first (`DELETE ... WHERE _source_file = ?`), so
   nothing is appended twice. Lab shortcut for a person: `python run.py chaos clear`.
3. If silver `*.unique` checks fail too, treat it as an **error**: the de-duplication SQL is broken.
   A person fixes `4-pipelines/duckdb/20_silver.sql`.

**Verify**
```bash
python run.py build        # "failing": []
```

**Prevent**
- Ingest replaces a file's rows; it never appends twice (idempotency).
- Keep de-duplication in silver even when the source looks clean.
