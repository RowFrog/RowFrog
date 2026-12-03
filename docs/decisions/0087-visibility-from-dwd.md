# 0087. Visibility comes from DWD's own ICON-D2 and ICON-EU files

- Date: 2026-12-03
- Status: decided (owner, thread "Fix missing fog visibility after DWD change", 3 Dec 2026 09:37 CET (08:37 UTC): "Then let's go with option A for now").
- Superseded in part by 0089 (3 Dec 2026): DWD stopped filling the old folders, visibility now comes from ICON-D2-RUC.
- Where: `backend/rowfrog/sources/dwd_visibility.py`; `scripts/publish_static.py` (`_batched`, `club_outlooks`, `_without_visibility`, `_dwd_visibility`).

## Why

On 30 Nov 2026 Open-Meteo moved DWD's ICON models to their native grids, and its ICON models have had no visibility since: "Visibility is no longer available following DWD's feed migration" (open-meteo.com/en/docs/dwd-api, read 2 Dec 2026). Before that, `icon_seamless` visibility was ICON-D2's own: it matched `icon_d2` in all 130 hours checked from 27 Nov to 2 Dec. After that, `icon_seamless` kept serving the last runs that still had visibility: ICON-D2 30 Nov 15 UTC up to 2 Dec 15 UTC, then ICON-EU 30 Nov 12 UTC up to 5 Dec 12 UTC. After that it had none, and the app would never show fog.

DWD still publishes `vis` for ICON-D2 (every 3 h, 0 to 48 h) and `VIS` for ICON-EU (every 6 h, hourly to 78 h) on a regular grid. A one-day check on 2 Dec 2026 (00 to 16 UTC) at München-Flughafen, München-Stadt and Garmisch against DWD's station reports had ICON-D2 in the right class (fog / 1 to 5 km / clear) in 39 of 51 hours. Open-Meteo's frozen ICON-EU got 25, ECMWF IFS 16, UKMO 27, DMI 30 and KNMI 27.

## Decision

- The publisher no longer asks Open-Meteo for `visibility` for clubs, lake views and outlooks (13 variables instead of 14: 1.3 instead of 1.4 calls per club point).
- Once per run, the first time weather is loaded, it reads the newest complete ICON-D2 run (all 49 hours) and, for the hours after it up to the forecast's end, the newest ICON-EU run (cut to 43–57° N, 2–20° E). Each point takes its nearest grid value. ICON-D2 comes first, then ICON-EU. Where neither has the hour, visibility is empty, as are hours 79 and later of the 8-day outlook.
- If DWD cannot be reached, visibility is empty for that run and the forecasts go on. `RW_DWD_VISIBILITY=off` turns the reading off (the tests).
- Cost: 0 Open-Meteo calls. About 75 to 80 DWD downloads (some 75 MB) and about 10 s CPU per load, measured in the cloud on 3 Dec 2026. It's held in memory only, nothing is written to the SD card.
- The other models of the hidden model picker keep Open-Meteo's visibility; they have their own.

## Turned down

- B: another model's visibility from Open-Meteo: at least 1 call per point per load (about +70 % for clubs), and worse in the check.
- C: fog worked out from humidity, dew point and low cloud: no distance for the Sicht tile.
