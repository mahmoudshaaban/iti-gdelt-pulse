# Runbook: null spike

**Symptom.** Check `silver.events.actor_country_null_spike` fails (severity **warn**). In at least one file
with 20 or more events, `actor1_country` is empty in more than 95% of the rows. Normal files sit near 50%
(many actors have no country, e.g. "police" or "protesters").

**Why it matters.** The file loads, the schema is right, every row looks valid on its own. Only the
**distribution** is wrong. Questions about which countries act (Actor1) would quietly lose that slot.

**Likely causes**
- The source stopped filling one column for a while (an upstream bug).
- A step between download and load blanked the field.
- In the lab: `python run.py chaos null_spike` blanked `Actor1CountryCode` in every row of an events file.

**Confirm** (SQL with the one-liner in [../README.md](../README.md); agent tools in brackets)
```sql
-- share of missing Actor1 country per file; the bad file stands out near 1.0 [profile_files]
SELECT _source_file, COUNT(*) AS events,
       ROUND(AVG(CASE WHEN actor1_country IS NULL THEN 1.0 ELSE 0 END), 2) AS null_share
FROM silver.events GROUP BY _source_file ORDER BY null_share DESC LIMIT 5;
```
Open the file [inspect_file]: it opens, has 61 columns, and the preview shows an empty `Actor1CountryCode`.
The ingest log says `loaded`, as for duplicates: use the profile, not the log.

**Fix**
1. Write the proposal [write_fix_proposal]: file, null share vs the normal ~0.5, columns affected.
2. Re-load the clean copy with human approval: `python run.py triage` -> `y` at `APPROVAL NEEDED`, or Approve
   on the app's Chaos lab + Ops page. Lab shortcut for a person: `python run.py chaos clear`.
3. If every new file shows the spike, it is an upstream change: tell the data owner, and mark answers that use
   Actor1 country as incomplete until it is resolved. Do not fill the values with guesses.

**Verify**
```bash
python run.py build        # "failing": []
```
Re-run the confirm query: no file above 0.95.

**Prevent**
- Add distribution checks (share of NULLs, share of a value) for the columns your users rely on,
  not only "is this column ever NULL".
- On Databricks, the expectation `has_actor_country` counts these rows in the pipeline event log.
