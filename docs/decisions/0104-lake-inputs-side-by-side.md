# 0104. Lake view inputs load side by side

- Date: 2026-12-09
- Status: proposed (agreed as a fixed network count "lake inputs 4" on 6 Dec 2026, project thread "Speed up the Pi forecast run"; built 9 Dec 2026 after a 21-minute lake reload)
- Where: `scripts/publish_static.py` (`lake_view_inputs`, `lake_views`)

## Decision

Before the lake views are built, each lake's inputs (its DWD warning area and warnings, its water reading; the weather is loaded in the step before) now load `LAKE_INPUTS_AT_ONCE` lakes side by side in one event loop. Default 4; `1` loads them one lake after another, as before. The result keeps the order of the lakes; a lake that fails is left out with a line saying why, as before. Loaders that several lakes share (warning areas, the lake warnings, stations) still send one request (the shared loaders in `api.py`, decision 0080).

## Why

The step is almost all waiting. In the 9 Dec 2026 07:00 CET lake reload on the Pi it took 877 s, 804 s of it network (DWD answered slowly: 801 requests, 832 s), so one slow answer held up every lake behind it. Pi run study 5 (6 Dec 2026, simulator) cut the step from 1,996 to 361 s with 4 at once; the simulator overstates waits about threefold, so the Pi's timing file before and after decides how much it gains there. The same count as `CLUB_INPUTS_AT_ONCE` (decision 0080).
