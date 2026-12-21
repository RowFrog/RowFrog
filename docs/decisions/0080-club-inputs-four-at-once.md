# 0080. Four clubs' inputs load side by side

- Date: 2026-11-29
- Status: superseded by decision 0132 (8 at once by default, 21 Dec 2026); decided (owner, Pi forecast run thread, 29 Nov 2026 18:24 CET (17:24 UTC): "For the rest let's go with 4 at once for now", GKD stays as is; to be reviewed later)
- Where: `scripts/publish_static.py` (`CLUB_INPUTS_AT_ONCE`, `_inputs_side_by_side`), `backend/rowfrog/api.py` (shared loaders one call per key at a time), `backend/rowfrog/sources/gkd.py` (one GKD request at a time), `backend/tests/test_publish.py`.

## Decision

The publisher loads the inputs of up to 4 clubs side by side (water readings, gauges, local warnings) instead of one club after another. `CLUB_INPUTS_AT_ONCE=<n>` changes it; 1 is the old way.

- Clubs that share a station, gauge or lake still send one request: the second club waits for the first and takes its cached answer.
- GKD still gets one request at a time. Its firewall turned away a request in about 13 of 302 Pi runs (23 to 29 Nov 2026), even at one or two requests per run.
- Open-Meteo, the radar, the maps and the pictures are separate steps and keep their order and pacing.

## Why

The 17:00 CET all-clubs run on 29 Nov 2026 (timing trace) spent 78.8 s loading 611 clubs' inputs, 48.5 s of it waiting for answers: PEGELONLINE 179 requests (28.9 s), DWD 3 (10.1 s), GeoSphere 48 (6.4 s), GKD 10 (2.0 s), BAFU 8 (0.9 s), Meteoalarm 1 (0.2 s).

On the simulated Pi with that run's answer times (p50/p95 per service), the club builds step took:

| At once | Club builds | Waiting for answers |
|---|---|---|
| 1 | 63.5 s | 47.2 s |
| 2 | 43.6 s | 36.8 s |
| 4 | 38.4 s | 26.2 s |
| 8 | 37.8 s | 20.8 s |

All 1,004 published files were the same apart from build times, and the requests were the same, source by source. The simulation's club builds use less computing time than the Pi's (main process 2.7 s of the cloud's CPU, about 24 s on a Pi core, against 42.6 s on the Pi; the simulation has no real water data), so the expected gain on the Pi is the drop in waiting: about 20 s per all-clubs run, about 1 s per half-hourly run.

## Turned down

- 8 at once: about 5 s more, with twice as many requests at the same time to each service.
- GKD side by side too: about 2 s, against the firewall risk. To be tried for a few days later.
