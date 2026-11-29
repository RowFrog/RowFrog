# 0086. Radar from DWD's open-data file; lake warning areas and ice masks kept between runs

- Date: 2026-11-30
- Status: decided (owner, Pi forecast run thread, 29 Nov 2026 22:01 CET (21:01 UTC): "Let's try it" for the radar file, the kept lake warning areas and the kept ice masks)
- Where: `backend/rowfrog/sources/dwd_radar.py` (`read_composite`, `from_file`, `RADAR_SOURCE`), `backend/rowfrog/api.py` (`kept_lake_areas`, `lake_areas_now`), `backend/rowfrog/sources/lake_ice_satellite.py` (`Kept`, `_hit`, `_apply`), `scripts/publish_static.py` (state key `lake_areas`, file `<state>-ice<suffix>`), tests `test_dwd_radar.py`, `test_lake_ice_kept.py`.

## Decision

1. **Radar.** The widget's radar line is read from DWD's open-data file `composite_rv_LATEST.tar` (opendata.dwd.de): the RV composite and its nowcast, 0 to 120 minutes in 5-minute steps, one HDF5 file each, about 4 MB. One download serves every club, and rasterio (already installed for the ice and weather maps) reads it, so there is no new package. If the file can't be had or read, the clubs are read from the WMS as before. `RADAR_SOURCE=wms` skips the file.
2. **Lake warning areas.** DWD's lake warning areas (fixed shapes, about 17 KB) are kept in the state and asked for again after 24 hours, as `LAKE_AREAS_CACHE_SECONDS` meant; until now that cache lived only inside one run. If DWD fails, the kept copy serves on.
3. **Ice map.** Each lake's pixel mask is kept under its window's grid and the outline it was made for, and each map file's passes under its product id and the outlines it was read with. A file read before is not downloaded again; a new grid or outline simply makes a new mask. Both live in their own file next to the state, written only when a look changed them.

## Why

The wall time of the half-hourly runs follows DWD's WMS (Pi journal, 29 Nov 2026): its answers took 1.1 s (p50) at 02:00 CET and 11 to 12 s at 13:00 and 19:00, for the same 56 to 58 requests, 50 of them the radar (10 per used club). The other services answered in 0.1 to 0.6 s all day, and CPU stayed at 28 to 30 s.

- Radar file against WMS, live, 29/30 Nov 2026: 300 of 300 readings with the same radar time identical; then 90 club blocks built both ways, 78 identical and 12 different only because the WMS failed on some steps (ServiceExceptionReport after 3 tries). The values match to the digit only in 32-bit floats, as DWD's WMS works. Download 0.3 to 2.0 s from the cloud; WMS for the same 30 points 54 to 138 s. Within one run the WMS moved to the next radar picture for 71 and 160 of 180 readings; the file is one picture.
- Lake warning areas: two offline runs each, old and new code, 1,004 of 1,004 published files identical; the second run sent no request for the areas.
- Ice map: the 07:00 and 19:00 CET runs spent 39.5 s of CPU (41.7 s) on it, almost all of it masks: 4 days × 113 lake outlines. Simulated Pi: 39.8 s today; with kept masks a new day takes 1.3 s and a look without a new file none; the very first look 9.7 s. Kept masks about 44 KB.

## Turned down

- The ice mask on several cores: 4 helpers cut the first build from 20.0 to 7.6 s (simulated Pi, one day) at about 40 % more CPU; with masks kept it is built only when a grid or outline changes.
- More WMS requests at once: DWD's server is already slow with many parallel requests (`PARALLEL = 4`).
