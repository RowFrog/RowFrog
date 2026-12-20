# 0096. Trial: club forecasts from DWD's own model runs, one model after the other

- Date: 2026-12-05
- Status: trial, phase 2 since 7 Dec 2026 (club weather from the ladder by default); phase 1 shadow 5-7 Dec (owner, 5 Dec 2026, project thread; data plan https://claude.ai/artifact/TqorsuDC6Zz3MgrE29hRaH). If it does not work as intended (models, Pi CPU or network), the fallback is "option 1": DWD to 78 h, Open-Meteo after.
- Where: `backend/rowfrog/sources/dwd_ladder.py`, the run store `dwd_store.py` (#839), `scripts/publish_static.py` (`dwd_ladder_shadow`, step "dwd ladder").

## Decision

Every forecast hour comes from the finest ICON model whose newest complete run has it, all from DWD's open data (weather/nwp/v1/m/):

| Hours | Model | Runs used | Steps |
|---|---|---|---|
| 0–27 | ICON-D2-RUC (2 km) | every hour | hourly |
| 27–48 | ICON-D2 (2 km) | every 3 h | hourly |
| 48–120 | ICON-EU (7 km) | 00/06/12/18 UTC | hourly to 78 h, then 3-hourly |
| 120–168 | ICON global (13 km) | 00/12 UTC | 3-hourly |

Open-Meteo stays for what DWD does not give: visibility after 27 h, UV, past days for the ice estimate, and as the fallback.

The rows are built the way Open-Meteo sends them and go through `open_meteo.parse`, so rain-to-hour-start, Schneeregen, dew point and feels-like work unchanged. Hours between 3-hourly steps are filled in as Open-Meteo does (linear; rain spread evenly; gusts and weather code of the 3 hours).

**Phase 1 (this change): shadow only.** At the end of each publish run on the Pi the ladder is built for every club point and compared with the Open-Meteo forecasts the app shows (0–78 h) and the used clubs' outlooks (to 168 h), per lead band (0–27, 27–48, 48–78, 78–120, 120–168 h). Nothing the app reads changes. `RW_DWD_LADDER=off` switches it off (tests, GitHub backup workflow). `RW_DWD_LADDER_BUDGET_S` (default 420) caps the seconds of downloads per publish run; the rest comes in the next one.

**Phase 2** (owner, 5 Dec 2026: switch after 2 days of shadow, about Mon 7 Dec): `RW_DWD_LADDER=on`. The ladder is built before the club weather; every club whose launch point has all 78 hours from a model takes them in every run, without an Open-Meteo call (`weatherRun.model` "ICON-D2-RUC"). A club with any hour missing goes to Open-Meteo as before. The used clubs' outlooks take the ladder's 168 hours, the 24 hours before now from the last outlook, and UV from one small Open-Meteo call (DWD has none). A falling weather code in an hour without rain becomes the cloud code, as Open-Meteo does. Lakes, the model picker and the ice estimate stay on Open-Meteo. The code is in from #846 on; the default became `on` on 7 Dec 2026. `RW_DWD_LADDER=shadow` (or `off`) on the Pi goes back to Open-Meteo for the club weather without a code change. In `on` the Open-Meteo comparison file is no longer written, because Open-Meteo is not fetched for those clubs.

**8 Dec 2026: DWD stopped publishing VIS.** From about 8 Dec, `icon-d2-ruc/p/` on opendata.dwd.de has no `VIS` folder (checked 12 Dec 2026; no other ICON model has one either). Because the ladder needed all of RUC's variables before it used a run, every RUC run stayed incomplete (28 failed files a run), and hours 0–27 fell back to ICON-D2 or none. RUC is now used without VIS; visibility in the ladder rows stays empty, as it does in the app's DWD visibility (decision 0089) until there is a new source.

## What the trial measures

- Pi CPU, memory, time: the "dwd ladder" column in timing_YYYY-MM.csv and the run's `times:` lines.
- Network: per model requests, MB and failures (`dwd ladder ICON-…` lines, from the store).
- Freshness: each model's run and age (`dwd ladder: ICON-D2-RUC … h old, …`).
- Model differences and seams: `<state folder>/dwd-ladder/compare-YYYY-MM.jsonl`, one line per run.

## Measured before the trial (cloud container, 5 Dec 2026, 563 club points)

- First fill of all four models: 1,995 files, 2.2 GB (RUC 448 files 276 MB, ICON-D2 391 / 207 MB, ICON-EU 782 / 615 MB, ICON global 374 / 1,135 MB), 67 s of downloads, 652 MB peak memory (first process, builds the grids). A later run with everything kept: 4 s, 133 MB. Store on disk 45 MB.
- Expected per day: RUC 24 × 276 MB + ICON-D2 8 × 207 + ICON-EU 4 × 615 + ICON global 2 × 1,135 ≈ 13 GB.
- ICON-D2-RUC has no WW at step 0, so its steps start at 1 (the sums start from zero).
- All 168 hours of all points had a model. Seams seen at one point near Starnberg: 27 h (RUC → D2) 0.6 °C, 48 h (D2 → EU) 2.1 °C.

## Turned down for now

- Option 1 (Open-Meteo after 78 h): about 4 GB a day less and less code, but a change of route at 78 h; kept as the fallback.
- Fetching ICON-D2 from step 0 as a stand-in when RUC is missing: about 1.4 GB a day more; the store keeps the last good RUC run for up to 6 hours instead, then Open-Meteo fills (phase 2).

## Before switching on (19-20 Dec 2026)

- Station comparison (20 DWD stations, 12-18 Dec): the ladder is about as accurate as Open-Meteo's ICON; slightly worse temperature at the shortest lead times, better wind and better humidity at 48 h. Pi load review (701 runs, 5-19 Dec): no objection.
- Outlook: twice a day (about 14-15 and 02-03 UTC) the newest complete ICON global run is 14-15 hours old and ends 1-2 hours short of 168. The outlook then ends where the ladder ends (up to `OUTLOOK_SHORT_OK` = 3 hours short; since #1025 the last of those hours goes too, as its rain would come from the missing hour after it, so up to 4); there is no Open-Meteo backup for those hours (owner, 20 Dec 2026). Loading only those last hours from Open-Meteo was looked at and dropped: Open-Meteo counts at least one call per request, so it would cost about as much as a whole outlook (about 2-5 calls a day) and mix two sources in one chart.
- Rain and snow for Schneeregen come from DWD (RAIN_GSP/SNOW_GSP, RAIN_CON/SNOW_CON) with the same rule; UV stays with Open-Meteo's default models, which take it from NOAA GFS (checked 19 Dec).
- Next: the ladder as a permanent entry in the model check (own PR).

