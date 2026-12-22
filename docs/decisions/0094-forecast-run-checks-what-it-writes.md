# 0094. The forecast run checks each file it writes against its schema

- Date: 2026-12-04
- Status: accepted (plan row 12; owner's pick on 4 Dec 2026, 21:25 CET)
- Where: `backend/rowfrog/file_schema.py`, `scripts/publish_static.py` (`write`, `check_schema`, `schema_info`).

## Decision

- `publish_static.py` checks every /v1 file it writes (only files that changed, as only those are written) against its schema in `testdata/schema/v1`. A file's schema is found by the schema's title, such as `/v1/clubs/{id}/forecast`. Files no schema names are not checked.
- Report only for now: a file that doesn't fit is still published. The first three problems are printed in the run's log as `schema: <file> <problem>`.
- The run's info (Costs page, job runs) gets `schema` ("ok", "no-schemas" or "DIFF <file> <first problem>"), `schema_checked`, `schema_bad`, `schema_skipped` and `schema_s`. An alert can use `schema` the way it uses `model_run`.
- The check stops after 10 s in a run (`SCHEMA_BUDGET_S`); the files after that are counted as skipped, so the check never slows the run noticeably. Raised to 30 s on 12 Dec 2026 (#936, owner: every file checked), since an all-club run's ~935 files need about 17 s on the Pi. Raised to 60 s on 19 Dec 2026 (second week below).
- The checker moved from the tests into the app (`rowfrog.file_schema`), so CI, the website tests' twin and the run all agree on what "fits" means.

## Next step (not yet)

After one to two weeks of runs, the owner sees the results (runs with "ok" vs "DIFF", seconds per run). Only then: a file that doesn't fit is not uploaded, and the last good one stays online, as with kept forecasts.

## First week (5-12 Dec 2026, owner 12 Dec)

353 of 354 runs said DIFF, all from null where the schema wanted a number: `hours[].nearby.visM` (DWD stopped publishing visibility; humidity can be missing) and, from 12 Dec, `outlook[].precipitationMm` at the outlook's end. These are real data and the app reads them as optional, so the schema now allows null for `hours[].precipitationMm`, `hours[].visibilityM`, `hours[].nearby.visM` and `outlook[].precipitationMm` (frozen.json `widened`: widening only, no /v2). To still catch a bug that empties them, every field marked `x-count-null` is counted per run in the run info (`schema_nulls`: null and all values per field). All-club runs hit the 10 s limit and skipped about 370 files, so the limit is 30 s (#936). One more report-only week, then keep-last-good is decided.

## Second week (12-19 Dec 2026, owner 19 Dec)

97 of 314 runs said ok, 217 DIFF. The check names only a file's first problem; reading the positions and one file on the Pi showed two of the causes are bugs of ours, not data to allow:

- `outlook[191].weatherCode` null (123 runs): the outlook's last hour never has rain, since `rain_to_hour_start` takes it from the next hour (decision 0043), and a rain symbol there turns to null with it.
- `outlook[176..189].apparentTemperatureC` null (87 runs, "+47 more" problems in the file): only in outlooks loaded at 04 and 16 UTC, while Open-Meteo is still loading DWD's newest global run and the run before ends a few hours short of the 168. Those hours came back empty; files from other hours had no null there.

Both are fixed at the source: the outlook now ends at its last hour with temperature and rain (`open_meteo.without_empty_end`), so the schema stays as it was for these fields. Since 20 Dec 2026 club outlooks come from the DWD ladder (decision 0096), which ends the outlook where its models end, up to 3 hours short twice a day; in such a short outlook the last hour has the same missing rain, so `LadderWeather.outlook` drops it too, and the Open-Meteo fix stays for when Open-Meteo serves outlooks again (fallback or by choice). Only `warnings.items[].instruction` may now be null (a DWD warning can come without one; the app reads it as `String?`), counted in `schema_nulls` (frozen.json `widened`). The all-club runs (~994 files) still hit the 30 s limit after the faster checker (#1007) and skipped 181 to 267 files each, so the limit is 60 s: about 7 to 12 s more on four runs a day, and keep-last-good needs every file checked. One more report-only week, then keep-last-good is decided.

## Quicker checker (22 Dec 2026, owner)

All-club runs on the Pi needed about 36 to 41 s to check all files (estimate from the skipped counts above). Each schema is now turned once into small yes/no functions, and long arrays of plain values (a lake view's grids) are checked in C loops instead of one Python call per value. Only a file that doesn't fit goes through the old checker, which writes its problem lines and null counts, so every result stays the same: same problems per file, same `schema`, `schema_checked`, `schema_bad` and `schema_nulls`. Checked on the 1,004 files of an offline all-club run and 5,020 broken copies: same results, about 2 to 3 times faster (cloud). The rules, the 60 s budget and the next step (keep-last-good) are unchanged. What changes in the run info: all-club runs should no longer skip files, so `schema_skipped` goes to 0 and `schema_checked` rises.

## Why

The file contract (`testdata/schema/files/README.md`) says the side that writes a file checks what it writes. The forecast files are written by this app's code running on the Pi, so the check belongs here, tested in CI, and reaches the Pi through follow. The result sits next to `model_run` in the run info instead of only in a Pi log.

## Turned down

- A `SCHEMA:` line in the Pi's run script (the Pi project's first proposal): the check would live in another repository, check files this app writes, and need changes in both when a schema changes.
- A cloud job reading the published files: reads live data from outside the run (no live checks).
- jsonschema: not in the app's lock; the files use only a few keywords.
