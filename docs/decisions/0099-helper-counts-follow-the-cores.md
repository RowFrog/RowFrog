# 0099. Helper and thread counts follow the machine's cores

- Date: 2026-12-06
- Status: accepted (owner, 6 Dec 2026, project thread "Speed up the Pi forecast run": CPU counts follow `os.process_cpu_count()`; simulate 2 and 8 cores first, then PR)
- Where: `backend/rowfrog/cores.py` (new), `scripts/publish_static.py` (`lake_view_workers`, `CLUB_POOL_FROM`), `backend/rowfrog/sources/icon_d2_maps.py` (`_workers`, `MAP_POOL_FROM`), `backend/rowfrog/sources/dwd_store.py` (`DECODE_THREADS`).

## Decision

With cores = `os.process_cpu_count()`:

| Setting | Default | 2 cores | 4 cores (Pi) | 8 cores |
|---|---|---|---|---|
| Club and lake-view helpers (`CLUB_WORKERS`, `LAKE_VIEW_WORKERS`) | cores − 1, at least 1 | 1 | 3 (the Pi sets 4) | 7 |
| Club builds in the publishing process only | below 40 clubs (`CLUB_POOL_FROM`, was 30) | | | |
| Map helpers (`MAP_WORKERS`) | cores − 1, at least 1 | 1 | 3 (the Pi sets 4) | 7 |
| Map steps in the publishing process only | below 10 steps (`MAP_POOL_FROM`, was 2) | | | |
| DWD decode threads (`RW_DWD_DECODE_THREADS`, new) | cores, at most 4 | 2 | 4 | 4 |

1 means no helpers: the work runs in the publishing process. Each setting can still be set by its environment variable. Before, the helpers were the cores, at most 4, and the DWD run store decoded one file at a time.

## Why

Pi run study 5 (6 Dec 2026) simulated machines with 2, 4 and 8 cores, each Python thread held to one Raspberry Pi core and network answers taking the times measured on the Pi. All-clubs runs, old setup / DWD ladder, in s:

| Helpers | 2 cores | 4 cores | 8 cores |
|---|---|---|---|
| 1 (none) | 301 / 350 | 267 / 301 | 300 / 353 |
| cores − 1 | 301 / 350 | 180 / 220 | 157 / 196 |
| best measured | 301 / 341 | 180 / 216 | 154 / 196 |

Cores − 1 was within 3 % of the best on every machine; more helpers than cores was always slower (2 cores, 8 helpers: 348 / 431 s). Below about 40 clubs one process was as fast or faster on every machine (10 clubs, 8 cores: 49 s alone, 53 s with 2 helpers). Map steps: below 10 steps one process was faster (8 cores, 5 steps: 5.8 s alone, 7.6 s with 4 helpers; 10 steps: 11.4 s alone, 7.9 s with 7). Decoding DWD files on threads (eccodes releases the GIL): a ladder first fill on 4 cores 373 s with 1 thread, 258 s with 4; 2 cores gain up to 2 threads; on 8 cores 4 threads 223 s, 8 threads 221 s for 14 MB more memory.

On the Pi's 4 cores, 3 and 4 helpers measured within 2 % (180 vs 181 s old setup, 220 vs 216 s ladder). The owner keeps 4 there (6 Dec 2026): the Pi's run script sets `CLUB_WORKERS`, `LAKE_VIEW_WORKERS` and `MAP_WORKERS` to 4, so on the Pi only the decode threads (1 to 4) and the points where helpers start (40 clubs, 10 map steps) change.

## Turned down

- Helpers = cores: on 2 cores 2 helpers were no faster than none, and on 8 cores 8 were slower than 6 or 7.
- Keeping "at most 4": on 8 cores 4 helpers took 161 / 220 s against 157 / 196 s with 7.

## Open

These numbers come from the simulator, not from other real machines. The network counts (clubs at once 4, DWD downloads 8) do not depend on the cores and are re-checked separately. The whole study is re-run in March 2027.
