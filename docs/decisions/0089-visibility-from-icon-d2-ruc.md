# 0089. Visibility comes from DWD's ICON-D2-RUC (DWD's new folders)

- Date: 2026-12-03
- Status: built while the owner's pick on how far ahead is open (thread "Fix missing fog visibility after DWD change", card of 3 Dec 2026 18:1x CET). Built as the recommended option: ICON-D2-RUC to 27 hours, nothing after. Supersedes the "where it is read" part of 0087.
- Where: `backend/rowfrog/sources/dwd_visibility.py`.

## Why

On 3 Dec 2026 DWD stopped filling the folders 0087 read (weather/nwp/icon-d2/grib/, icon-eu/grib/). The last runs there are ICON-D2 3 Dec 03 UTC and ICON-EU 3 Dec 00 UTC. The 06 to 15 UTC ICON-D2 runs give 404, and only the 00/, 03/, 18/ and 21/ folders are left (checked 3 Dec 17:13 UTC). New runs come only under weather/nwp/v1/m/<model>/p/<VAR>/r/<run>/s/<step>.grib2, on the native (triangular) grid. There, neither ICON-D2 nor ICON-EU has visibility. Only ICON-D2-RUC (and its ensemble) has `VIS`: a new run every hour, 0 to 27 hours, 15-minute steps, 542,040 cells (checked in the listings and one file the same day).

So since that morning the publisher served the frozen 03 UTC ICON-D2 run as if it were new.

## Decision

- Visibility is read from the newest complete ICON-D2-RUC run (its 27-hour file published), whole hours from the current hour to the run's last. The cell centres come from the same run's CLAT and CLON files; each point takes its nearest cell (at most 0.05°, about 5 km, away).
- A run older than 6 hours is not used: visibility is then empty rather than an old forecast.
- After hour 27 of the run, visibility is empty (owner's pick pending; the other options add Met Office visibility from Open-Meteo at about +1 call per point per load).
- Cost: 0 Open-Meteo calls. About 31 DWD requests (some 25 MB) per load; 1.3 s CPU, 5.7 s wall time and 160 MB peak memory in the cloud on 3 Dec 2026 17:2x UTC (before: 77 requests, 9.8 s CPU).
- `newest_run()` answers the newest run's time with HEAD requests only, so a cache can compare it with a kept run without downloading.

## Turned down

- Keep reading the old folders: frozen since 3 Dec 03 UTC.
- ICON-D2-RUC ensemble: 20 times the data for one value.
