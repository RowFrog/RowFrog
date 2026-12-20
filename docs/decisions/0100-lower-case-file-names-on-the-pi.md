# 0100. The Pi's RowFrog files get lower-case names, old months included

- Date: 2026-12-06
- Status: accepted (owner, 6 Dec 2026: shared Pi and RowFrog plan, picks N2 B and N2b "lower case everywhere, RowFrog included (date, utc_offset)"; in the project thread "Review the logging doc": "Rename the earlier months as well … I want a clean setup for all files, regardless if old or new", and "Agreed to all of them, do so")
- Where: `backend/rowfrog/file_names.py` (the one-time move), `timing.py`, `water_log.py`, `call_log.py`, `place_log.py`, `source_status.py` (`FILE_NAME`), `app_check.py` (`log_path`), `scripts/publish_static.py`, `scripts/model_check.py`, `scripts/timing_trace_report.py`, `testdata/schema/files/` (`sources_status.*`).

## Decision

- Every file and folder RowFrog writes on the Pi is lower case with "_" between words; monthly files are `<kind>_YYYY-MM.csv`; time series start with `date, utc_offset`.
- New names: `sources_status.json`; `call_log/` with `places_YYYY-MM-DD.json` and month packs `archive/<year>/call_log_YYYY-MM.jsonl.gz` (day files stay `YYYY-MM-DD.jsonl`); `water_log/` with `satellite_water_YYYY-MM.csv`, `station_water_YYYY-MM.csv` (off-Pi copy: `archive/water_log/` in the bucket); `lake_grids/`; `dwd_ladder/compare_YYYY-MM.jsonl`; `copernicus_deferred.json`, `site_files.txt.gz`, `deleted_files.txt`, `publish_weather.pickle`; `timing/publish_YYYY-MM.csv` (was `timing_YYYY-MM.csv`) and `<job>_YYYY-MM.csv` with "_" in the job's name (`model_check_`, `gkd_log_`, `budget_check_`), `items_<job>_<UTC>.csv`, `trace_<job>_<UTC>.tsv`; the model check's `summary_history.jsonl`, `measured/gkd/<kind>_<station>.csv` and `forecasts/YYYY/MM/DD-HH_app.csv.gz` (owner, 6 Dec 2026 20:25 CET: "Do the _app as well to be consistent").
- The first job run after the update moves what is there under an old name, old months included, and rewrites `Date, UTC_Offset` to `date, utc_offset` in every timing file (`file_names.migrate_state`, called by `source_status.start`; `migrate_store` by the model check). It runs under a lock, does only what is still to do, and never stops a job.
- Where something outside RowFrog may still read the old name (the Pi's connection monitor and script folder: `sources-status.json`, `call-log/`, `water-log/`, `dwd-ladder/`, `deleted-files.txt`, `summary-history.jsonl`), a link with the old name stays 30 days, then the first job run after that removes it. While `SOURCES_STATUS` still names the old file, that file stays where it is; it moves once the Pi's script folder names the new one.
- The model check's store is a git clone (branch `model-check`) that commits all it holds: there the files are moved without links, and the lock sits beside the store. The Pi's script folder reads both names of `summary_history.jsonl`, and moves the store folder itself (`model-check-store` → `model_check_store`).
- Values inside the files (job names such as `model-check` in a column or a call line) do not change: only file and column names do.

## Why

One naming style for all of the Pi's data (shared plan, pick N2 B) keeps files readable in any tool and lets one set of readers take both projects' files. The owner wants old and new files alike in the new style, without a command to run. Links for 30 days give the Pi project's readers time to switch without a day when they find nothing.

## Turned down

- Leaving older months under the old names: the owner wants one clean setup.
- A script to run by hand: the move needs no decision at run time, and the first run after the update is the moment nothing else writes those files.

## Open

- The old off-Pi water log copy (`archive/water-log/` in the bucket) stays until the owner deletes it; the copies go to `archive/water_log/` from now on.
- The Pi's script folder: `runs.csv` → `runs_YYYY-MM.csv`, `SOURCES_STATUS` → `sources_status.json`, `summary_history.jsonl` and `lake_grids` in its scripts (own PR there).
- Report files: RowFrog writes `REPORTS/budget_<date>.md/.json`, `budget_latest.md` and `call_costs_latest.json`, and `model_check_latest.md` (`scripts/local/pi/run.sh`); the Pi's script folder copies the rest. The Pi project's pages read the new names first and the old ones as fallback (agreed 6 Dec 2026), so the old files are left to age out.
- `services-state.json` belongs to the Pi project's connection monitor, which renames it to `services_state.json`; RowFrog reads the new name first and the old one until then.
- 14 Dec 2026: the one-time move (`file_names.py`) was removed once the Pi's readers no longer used the old names (transition code T1, decision 0115).
