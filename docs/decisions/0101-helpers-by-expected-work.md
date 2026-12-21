# 0101. Helpers by the work expected, as a switchable trial

- Date: 2026-12-06
- Status: trial ended, `dynamic` is the default (decision 0132, 21 Dec 2026); accepted for a trial (owner, 6 Dec 2026, project thread "Speed up the Pi forecast run": a work-based rule on top of the fixed table, never below 40 clubs or 10 map steps; history by kind of run; switch `RW_HELPERS=fixed|dynamic`; simulate 2, 4 and 8 cores first; on the Pi dynamic on even days and fixed on odd days for two weeks; log the mode, the count and the other rule's count in the new log style)
- Where: `backend/rowfrog/helper_plan.py` (new), `scripts/publish_static.py` (`club_forecasts`, `lake_views`, `State`), `backend/rowfrog/sources/icon_d2_maps.py` (`_cuts_of_steps`).

## Decision

`RW_HELPERS` picks how the club-build, lake-view and map-step helpers are counted:

| Value | Helpers |
|---|---|
| `fixed` (default) | decision 0099: one per core, none on 2 cores or fewer |
| `dynamic` | expected work ÷ start cost of one helper, at most the fixed count; 1 (none) when that is below 2 |
| `alternate` | dynamic on even days of the month, fixed on odd ones |

Both rules keep the floors: no helpers below 40 clubs, 2 lakes or 10 map steps. `CLUB_WORKERS`, `LAKE_VIEW_WORKERS` and `MAP_WORKERS` still win.

- Expected work = the items × the median CPU seconds of one item in the last 10 runs of the same kind. The kind is the pool (club builds, lake views, map steps), all or used clubs, and the DWD ladder on, shadow or off. So a half-hourly run is never sized by an all-clubs run, nor the lake reload by a half-hourly one.
- Start cost = the median of the last 10 measured ones: the CPU seconds a helper used before its first item (start-up and imports), as each helper measures itself. Measuring from the publishing process (all helpers' CPU minus the items') was turned down: the uploads (rclone) run as child processes during the pools and would count too.
- Only runs with helpers add to the history; in the publishing process an item's CPU would include the other threads'. With no history yet, the fixed table.
- The history is kept in the state (`helpers`).
- Journal, for each pool that reaches its floor: `  helpers: club builds 3 dynamic, fixed 4 (13.5 s work ÷ 4.1 s start)`. Timing CSV, every run: `helpers_dynamic` (1 or 0) and, per pool, `<pool>_helpers` and `<pool>_helpers_other` (what the other rule would have used; 0 when the pool did not run).

## Why

The fixed table (0099) starts every core's helper as soon as a pool reaches its floor, also for a handful of lakes, where starting the helpers costs more than the work. A rule from the measured work and start cost adapts to the run and to the machine without new constants.

Study 6 (6 Dec 2026, simulator of study 5: each Python thread held to one Pi core; one fixed run, then one dynamic run with the fixed run's history), wall time in s:

| Run | Cores | Fixed | Dynamic | Dynamic chose |
|---|---|---|---|---|
| All clubs | 2 | 322 | 320 | none everywhere (2 cores) |
| 40 clubs | 4 | 83 | 78 (−6 %) | lake views: none for the first few lakes, 4 for the rest |
| 60 clubs | 4 | 94 | 90 (−4 %) | same; club builds 4 |
| 100 clubs | 4 | 108 | 103 (−5 %) | same; club builds 4 |
| All clubs | 4 | 209 | 202 (−3 %) | same; club builds 4 |
| Lake reload + maps | 4 | 2183 | 2187 (0 %) | lake views 4, map steps 4 |
| 40 clubs | 8 | 83 | 77 (−7 %) | lake views: none, then 4 |
| 60 clubs | 8 | 91 | 88 (−3 %) | club builds 3, lake views 7 |
| 100 clubs | 8 | 104 | 101 (−3 %) | club builds 5, lake views 8 |
| All clubs | 8 | 175 | 175 (0 %) | club builds 8, lake views 8 |
| Lake reload + maps | 8 | 2156 | 2153 (0 %) | lake views 8, map steps 8 |

The gain comes from the lake views of the first part (the used clubs' few lakes): 11.6 s instead of 15.8 s with 40 clubs on 4 cores. For big pools both rules choose the same. In the simulator one helper's start cost was 0.2 to 0.3 s CPU, one club 0.015 s and one lake view about 0.04 s (cloud CPU; both scale alike, about 1/0.112 for Pi seconds). The differences of 3 % or less are within run-to-run noise (single runs).

## Open

The Pi trial (`RW_HELPERS=alternate` in `~/.config/rowfrog.env`, 6 to 21 Dec 2026) ended with `dynamic` as the default: see decision 0132. Raw data: project files `pi-study6/`.
