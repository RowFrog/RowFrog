# 0127. Lake views from the DWD ladder: a shadow first

- Date: 2026-12-20
- Status: accepted (owner, 20 Dec 2026: "start with doing the shadow PR for a few days", to compare the current and the intended lake weather)
- Where: `backend/rowfrog/dwd_lakes.py`, `scripts/publish_static.py` (step "dwd lakes", and the ladder step registers the lake points), `scripts/dwd_download.py` (registers them too), `backend/tests/test_dwd_lakes.py`

## Context

Lake views take wind, gusts, wind direction, rain, CAPE and the weather code at 1,275 points on 378 lakes from Open-Meteo (`open_meteo.LAKE_HOURLY`): about 2,750 calls a day (Pi call log, 12 Dec 2026), and 458-469 s of each lake reload's 10-11 minutes is spent waiting for Open-Meteo's rate limit (Pi journal, 13-20 Dec 2026). All of these values are in the DWD files the ladder keeps (decision 0096, on for clubs since 20 Dec 2026), for every hour the lake views use (0-78 h: ICON-D2-RUC, ICON-D2, ICON-EU). The Open-Meteo lake request also leaves out the 2 m humidity, so lake fog today is ECMWF IFS alone, not the blend of decision 0106; the DWD files have the humidity.

An offline simulation (19 Dec 2026) found no extra decoding (each DWD file is decoded once for all registered cells), about 3 s of cloud CPU for today's points to turn the files into hourly forecasts, and the same lake view build time with more points.

## Decision

Phase 1, shadow only (`RW_DWD_LAKES=shadow`, the default; `off` stops it): at the end of each publish run, after everything the app reads, the run builds the 78 hours from the ladder for every lake whose Open-Meteo weather is new in this run and compares them per lead band (0-27, 27-48, 48-78 h): the weather at the points (`dwd_ladder.compare`) and, for up to 40 lakes a run (`RW_DWD_LAKES_LIGHTS`; used lakes first, the others in turn), the lake view's cell lights without warnings or water temperature. The ladder's fog uses the IFS series the Open-Meteo load has just kept, so the shadow asks Open-Meteo for nothing. One line in the run log (`dwd lakes shadow: ...`), one JSON line per run in `<state folder>/dwd_lakes/compare_YYYY-MM.jsonl`, and the step's time in the "dwd lakes" column of the timing CSV.

The lake points go to `lake_points.npy` in the run store's folder and are only ever added to (the store keeps every cell it was ever asked for). The download job and the publish run's ladder step register them with the clubs' points. Each time points are added (the first time, and the first time a lake is used: 15 points instead of 12), the store fetches its newest runs again for the larger set of cells (a first fill took 2.2 GB and 196 s on the Pi, 5 Dec 2026); until then the shadow says it waits and compares nothing.

Addendum, 21 Dec 2026 (owner: "implement the small change to the shadow"): the first full shadow (Pi, 21 Dec 05:30 CET reload) had the same light in 70/70/86 % of cell-hours and far more red on Open-Meteo at 0-27 h (175,625 against 49,359 cell-hours). To see why, each light lake's view is also built from the ladder's weather with Open-Meteo's visibility, and once more with Open-Meteo's visibility, CAPE, rain and weather code. A changed cell-hour counts as `fog` when the first mix gives Open-Meteo's light, as `storm_rain` when only the second does, and as `wind_waves` otherwise; `om_worse` and `dwd_worse` count which source has the stricter light. The counts are in each band of the JSON line and the run log line says `(changed: fog N, storm_rain N, wind_waves N)`. Two more views per light lake, about 0.6 s Pi CPU each lake, so about 25 s more in a reload run with 40 light lakes (estimate from the 20 Dec harness run, not measured).

Phase 2 (a later PR, after the owner has seen the shadow's numbers): lake views take their weather from the ladder, and the lake points may become one per ICON-D2 cell on the water.
