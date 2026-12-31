# Runbook: corrupt file

**Symptom.** Check `ingest.no_corrupt_files` fails (severity **error**). One or more files could not be
opened, so their rows are missing from bronze, silver and gold.

**Likely causes**
- The download was cut off (network drop, disk full), so the zip is truncated.
- The file on the server was damaged or replaced while we read it.
- In the lab: `python run.py chaos corrupt_zip` cut a copy of the file in half.

**Confirm** (SQL with the one-liner in [../README.md](../README.md); agent tools in brackets)
```sql
-- which files, and the error [get_ingest_log]
SELECT file, feed, status, reason FROM meta.ingest_log WHERE status = 'corrupt';
-- the failing check and its count [get_quality_results]
SELECT id, bad, remedy FROM meta.dq_results WHERE id = 'ingest.no_corrupt_files';
```
Then open the file itself [inspect_file]: a corrupt file reports `opens: false` and an error such as
"File is not a zip file". Note its size: a truncated file is much smaller than its neighbours.
Check `data/faults/<feed>/` first: if the file is there, it is a chaos-lab copy.

**Fix**
1. Write the proposal: cause, evidence (reason + size), fix, risk [write_fix_proposal -> `sandbox/fix-<file>.md`].
2. Re-load the file from its clean source. This changes the warehouse, so a human must approve:
   `python run.py triage` -> answer `y` at `APPROVAL NEEDED: reingest_file(...)`, or press Approve on the app's Chaos lab + Ops page.
   The re-load drops the broken copy, loads the clean file with `force=True`, rebuilds silver and gold, and re-runs every check.
3. Lab shortcut for a person (not for the agent): `python run.py chaos clear` removes every broken copy and rebuilds.
4. Real outage with no clean copy: download the slot again (`python run.py build --online N` covers the latest N slots),
   or wait for GDELT to republish. Until then, report that this 15-minute slot is missing.

**Verify**
```bash
python run.py build        # "checks_passed": "101/101", "failing": []
```
```sql
SELECT status, COUNT(*) FROM meta.ingest_log GROUP BY status;   -- only 'loaded'
```

**Prevent**
- `src/pulse/pipelines/fetch.py` opens each downloaded zip in memory before saving it, so a truncated download fails instead of being saved.
- Keep the ledger: a corrupt file is retried on every build until it loads, so it cannot be forgotten.
