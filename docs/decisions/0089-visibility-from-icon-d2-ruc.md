# 0089. DWD's new folders: visibility from ICON-D2-RUC, maps from the native grid

- Date: 2026-12-03
- Status: built while the owner's pick on how far ahead is open (thread "Fix missing fog visibility after DWD change", card of 3 Dec 2026 18:1x CET). Built as the recommended option: ICON-D2-RUC to 27 hours, nothing after. Supersedes the "where it is read" part of 0087.
- Where: `backend/rowfrog/sources/icon_native.py` (new), `dwd_visibility.py`, `icon_d2_maps.py`; `scripts/interpolation_check.py`.

## Why

On 3 Dec 2026 DWD stopped filling the folders 0087 read (weather/nwp/icon-d2/grib/, icon-eu/grib/). The last runs there are ICON-D2 3 Dec 03 UTC and ICON-EU 3 Dec 00 UTC. The 06 to 15 UTC ICON-D2 runs give 404, and only the 00/, 03/, 18/ and 21/ folders are left (checked 3 Dec 17:13 UTC). New runs come only under weather/nwp/v1/m/<model>/p/<VAR>/r/<run>/s/<step>.grib2, on the native (triangular) grid. There, neither ICON-D2 nor ICON-EU has visibility. Only ICON-D2-RUC (and its ensemble) has `VIS`: a new run every hour, 0 to 27 hours, 15-minute steps, 542,040 cells (checked in the listings and one file the same day).

So since that morning the publisher served the frozen 03 UTC ICON-D2 run as if it were new, both as the forecasts' visibility and as the weather maps (`maps/index` said `"run":"2026-12-03T03:00:00Z"` at 17:3x UTC).

## Decision

- Visibility is read from the newest complete ICON-D2-RUC run (its 27-hour file published), whole hours from the current hour to the run's last. The cell centres come from the same run's CLAT and CLON files; each point takes its nearest cell (at most 0.05°, about 5 km, away).
- A run older than 6 hours is not used: visibility is then empty rather than an old forecast.
- After hour 27 of the run, visibility is empty (owner's pick pending; the other options add Met Office visibility from Open-Meteo at about +1 call per point per load).
- Cost: 0 Open-Meteo calls. About 31 DWD requests (some 25 MB) per load; 1.3 s CPU, 5.7 s wall time and 160 MB peak memory in the cloud on 3 Dec 2026 17:2x UTC (before: 77 requests, 9.8 s CPU).
- `newest_run()` answers the newest run's time with HEAD requests only, so a cache can compare it with a kept run without downloading.

### Weather maps

- The maps read ICON-D2's values (U_10M, V_10M, VMAX_10M, T_2M, RELHUM_2M, PMSL, TOT_PREC) from the new folders, plain GRIB2 on the native grid (no bz2). Each map pixel takes its nearest model cell, found once per run from CLAT/CLON (`icon_native.Grid.nearest_many`). ICON-D2 and ICON-D2-RUC share the grid (CLAT/CLON identical, checked 3 Dec).
- Visibility on the maps comes from the ICON-D2-RUC run of the same hour, to 27 hours; later map hours show no visibility (byte 255). If that RUC run is not complete, the maps go out without visibility.
- Live in the cloud, 3 Dec 2026 17:4x UTC, run 15 UTC, 9 tiles: 262 DWD requests, 23.5 s wall time, 10.6 s CPU (download, cell search and decoding all in one process: the worker processes could not start from a pasted script), 490 MB peak.

## Turned down

- Keep reading the old folders: frozen since 3 Dec 03 UTC.
- ICON-D2-RUC ensemble: 20 times the data for one value.
