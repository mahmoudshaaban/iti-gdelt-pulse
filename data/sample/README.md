# Committed GDELT sample

`events/` and `gkg/` hold one GDELT 2.0 slot every 6 hours for 2026-12-24 to 2026-12-30 (28 slots per feed),
for the whole world. One row in two is kept, the same share for every country (`thin_lines` in
`src/pulse/pipelines/fetch.py`), so the sample is global and unbiased. Remake it with `python run.py sample`.
