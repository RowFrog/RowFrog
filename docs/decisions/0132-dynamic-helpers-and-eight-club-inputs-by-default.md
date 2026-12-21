# 0132. Dynamic helpers and eight club inputs at once by default

- Date: 2026-12-21
- Status: decided (owner, 21 Dec 2026 11:56 CET (10:56 UTC), project thread "Speed up the Pi forecast run": "let's keep it dynamic for now", review again in a few weeks)
- Where: `backend/rowfrog/helper_plan.py` (`mode`), `backend/tests/test_helper_plan.py`, `docs/handbook.md`.

## Decision

### Helpers: dynamic

`RW_HELPERS` now defaults to `dynamic` (decision 0101). `RW_HELPERS=fixed` brings back the table of decision 0099. Any other value, also the trial's `alternate`, counts as `dynamic`, so the Pi's env line can go at any time after this is live.

## Why

### Helpers

The Pi ran both rules for two weeks (`alternate`: dynamic on even days, fixed on odd ones; 696 runs from 6 Dec 22:30 UTC to 21 Dec 10:00 UTC, timing CSVs). The two rules picked the same helpers everywhere except the lake views of the regular runs, where fixed started 4 helpers and dynamic 1. There dynamic was never slower:

| Lake views, regular runs | Fixed (4 helpers) | Dynamic (1 helper) |
|---|---|---|
| Median | 3.2 s | 0.9 s |
| Slowest | 13.9 s | 2.9 s |
| Runs above 3.2 s | 156 of 314 | 0 |
| Whole run, median | 65.8 s | 61.3 s |

That is about 8 CPU seconds less per run. The slowest all-clubs runs (192 to 1,055 s) were slow because of Open-Meteo pacing, lake weather and club weather, and both rules picked the same helpers there.

## Next

Review again in mid-January 2027 with the timing CSVs since this change (reminder set for 18 Jan 2027).
