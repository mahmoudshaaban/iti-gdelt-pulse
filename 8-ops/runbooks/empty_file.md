# Runbook: empty file

**Symptom.** Check `ingest.no_empty_files` fails (severity **warn**). A file opened correctly but had no
rows, so that 15-minute slot adds nothing. Answers are still allowed, but counts for that slot are low.

**Likely causes**
- GDELT sometimes publishes an empty slot (a quiet moment or a hiccup on their side).
- The download saved the file before the content arrived.
- In the lab: `python run.py chaos empty_file` replaced a copy of the file with an empty one.

**Confirm** (SQL with the one-liner in [../README.md](../README.md); agent tools in brackets)
```sql
-- which files [get_ingest_log]
SELECT file, feed, status, rows_loaded, reason FROM meta.ingest_log WHERE status = 'empty';
-- is it one slot or many? compare with the neighbours
SELECT file, rows_loaded FROM meta.ingest_log WHERE feed = 'events' ORDER BY file DESC LIMIT 6;
```
Open the file [inspect_file]: it opens and reports `rows: 0`. One empty file among full ones is a
glitch; many empty files in a row means the download step is broken.

**Fix**
1. One file: write the proposal [write_fix_proposal], then re-load the clean copy with human approval:
   `python run.py triage` -> `y` at `APPROVAL NEEDED`, or Approve on the app's Chaos lab + Ops page.
   Lab shortcut for a person: `python run.py chaos clear`.
2. No clean copy exists (the real slot is empty on GDELT): accept it and note the gap. Do not invent rows.
3. Many files: stop and check the download step (`src/pulse/pipelines/fetch.py`, network, disk space) before re-loading anything.

**Verify**
```bash
python run.py build        # "failing": []
```
```sql
SELECT COUNT(*) FROM meta.ingest_log WHERE status = 'empty';   -- 0, or only accepted gaps
```

**Prevent**
- Keep this check at `warn`: an empty slot is normal now and then, a run of them is not.
- Watch the trend of `rows_loaded` per file (`meta.ingest_log`, shown on the app's Data trust page).
