# 0111. GKD: two pages at a time

- Date: 2026-12-12
- Status: accepted (owner, 12 Dec 2026, project thread "Speed up the Pi forecast run": "Make 2 the default")
- Where: `backend/rowfrog/sources/gkd.py` (`AT_ONCE`, `at_once`)

## Decision

When clubs load side by side, GKD (Bavaria's water pages) now gets at most two requests at a time, not one. `GKD_AT_ONCE=<n>` still overrides it; `1` goes back to one at a time. The Pi's trial line `GKD_AT_ONCE=2` in `~/.config/rowfrog.env` can go once this is on the Pi.

## Why

The Pi ran two at a time from 6 Dec 2026 21:30 CET to 12 Dec (owner 6 Dec, trial extended 9 Dec). From the forecast run's `GKD:` journal lines:

| | Runs | Runs with a failure | Failed requests | Firewall-pause skips | Values |
|---|---|---|---|---|---|
| 1 at a time, 3-6 Dec | 144 | 26 | 36/252 (14 %) | 5 | 223 |
| 2 at a time, 6-9 Dec | 148 | 31 | 41/264 (16 %) | 26 | 253 |
| 2 at a time, 9-12 Dec | 143 | 5 | 15/239 (6 %) | 6 | 231 |

The same setting gave 16 % one week and 6 % the next, so GKD's own days matter more than the setting; over the six days two at a time was not worse (56/503, 11 %) and brought slightly more readings per run. It saves at most about 2 s a run. One at a time had been the rule since 29 Nov 2026, when the firewall turned away about 4 % of the runs.
