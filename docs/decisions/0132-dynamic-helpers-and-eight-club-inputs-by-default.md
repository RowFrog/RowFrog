# 0132. Dynamic helpers and eight club inputs at once by default

- Date: 2026-12-21
- Status: decided (owner, 21 Dec 2026 11:56 CET (10:56 UTC), project thread "Speed up the Pi forecast run": "let's keep it dynamic for now", review again in a few weeks; "let's move to 8 at once as default")
- Where: `backend/rowfrog/helper_plan.py` (`mode`), `scripts/publish_static.py` (`CLUB_INPUTS_AT_ONCE`), `backend/tests/test_helper_plan.py`, `backend/tests/test_publish.py`, `docs/handbook.md`.

## Decision

### Helpers: dynamic

`RW_HELPERS` now defaults to `dynamic` (decision 0101). `RW_HELPERS=fixed` brings back the table of decision 0099. Any other value, also the trial's `alternate`, counts as `dynamic`, so the Pi's env line can go at any time after this is live.

### Club inputs: 8 at once

`CLUB_INPUTS_AT_ONCE` now defaults to 8 (was 4, decision 0080). Lake inputs (`LAKE_INPUTS_AT_ONCE`, decision 0104) stay at 4, and GKD keeps its own cap (`GKD_AT_ONCE`, 2).

## Why

### Helpers

The Pi ran both rules for two weeks (`alternate`: dynamic on even days, fixed on odd ones; 696 runs from 6 Dec 22:30 UTC to 21 Dec 10:00 UTC, timing CSVs). The two rules picked the same helpers everywhere except the lake views of the regular runs, where fixed started 4 helpers and dynamic 1. There dynamic was never slower:

| Lake views, regular runs | Fixed (4 helpers) | Dynamic (1 helper) |
|---|---|---|
| Median | 3.2 s | 0.9 s |
| Slowest | 13.9 s | 2.9 s |
| Runs above 3.2 s | 156 of 314 | 0 |
| Whole regular run | 65.8 s | 61.3 s |

That is about 8 CPU seconds less per run. The slowest all-clubs runs (192 to 1,055 s) were slow because of Open-Meteo pacing, lake weather and club weather, and both rules picked the same helpers there.

### Club inputs

The Pi ran a trial with `CLUB_INPUTS_AT_ONCE=8` in its env, compared with the runs at 4 before it (timing CSVs and call log, all-clubs runs, analysed 21 Dec 2026):

| All-clubs runs | 4 at once (32 runs) | 8 at once (14 runs) |
|---|---|---|
| Step "club inputs", median | 72 s | 56 s |
| Step, slowest tenth (p90) | 94 s | 98 s |
| One club's inputs, median | 0.17 s | 0.32 s |
| Items' seconds ÷ step | 3.24 | 5.99 |
| Failed requests: Open-Meteo | 0.7 % | 0.2 % |
| Failed requests: GKD | 1.5 % | 5.0 % (15 of 299) |
| Failed requests: PEGELONLINE | 0.4 % | 0.6 % |

About 6 of the 8 really run side by side, and each takes about twice as long, so more than 8 would mostly add waiting at the sources. GKD's failures were HTTP 502 and timeouts (1 to 8 a day, 10 to 20 Dec), with GKD already capped at 2 requests at a time.

## Next

Review again in mid-January 2027 with the timing CSVs since this change (reminder set for 18 Jan 2027).
