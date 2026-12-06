# 0099. Helper and thread counts follow the machine's cores

- Date: 2026-12-06
- Status: accepted (owner, 6 Dec 2026, project thread "Speed up the Pi forecast run": CPU counts follow `os.process_cpu_count()`; simulate 2 and 8 cores first, then PR; one helper per core from 4 cores up, none on 2 cores; decode threads one per core too)
- Where: `backend/rowfrog/cores.py` (new), `scripts/publish_static.py` (`lake_view_workers`, `CLUB_POOL_FROM`), `backend/rowfrog/sources/icon_d2_maps.py` (`_workers`, `MAP_POOL_FROM`), `backend/rowfrog/sources/dwd_store.py` (`DECODE_THREADS`).

## Decision

With cores = `os.process_cpu_count()`:

| Setting | Default | 2 cores | 4 cores (Pi) | 8 cores |
|---|---|---|---|---|
| Club and lake-view helpers (`CLUB_WORKERS`, `LAKE_VIEW_WORKERS`) | cores; none on 2 cores or fewer | 1 | 4 | 8 |
| Club builds in the publishing process only | below 40 clubs (`CLUB_POOL_FROM`, was 30) | | | |
| Map helpers (`MAP_WORKERS`) | cores; none on 2 cores or fewer | 1 | 4 | 8 |
| Map steps in the publishing process only | below 10 steps (`MAP_POOL_FROM`, was 2) | | | |
| DWD decode threads (`RW_DWD_DECODE_THREADS`, new) | cores | 2 | 4 | 8 |

1 means no helpers: the work runs in the publishing process. Each setting can still be set by its environment variable. Before, the helpers were the cores, at most 4 (also on 2 cores), and the DWD run store decoded one file at a time.

## Why

Pi run study 5 (6 Dec 2026) simulated machines with 2, 4 and 8 cores, each Python thread held to one Raspberry Pi core and network answers taking the times measured on the Pi. All-clubs runs, old setup / DWD ladder, in s:

| Helpers | 2 cores | 4 cores | 8 cores |
|---|---|---|---|
| 1 (none) | 301 / 350 | 267 / 301 | 300 / 353 |
| 2 | 307 / 347 | 201 / 239 | 215 / 273 |
| 4 | 309 / 346 | **181 / 216** | 161 / 220 |
| 7 | – | – | 157 / 196 |
| 8 | 348 / 431 | 190 / 229 | **159 / 204** |
| best measured | 301 / 341 | 180 / 216 | 154 / 196 |

One helper per core (bold) was within 4 % of the best on 4 and 8 cores; on 4 cores it was the fastest ladder run. On 2 cores, helpers did not pay: none was as fast as 2 for all clubs and faster for 100 clubs (115 / 164 s vs 130 / 176 s with 2) and for maps (33 steps 35.5 s vs 59.9 s). More helpers than cores was always slower (2 cores, 8 helpers: 348 / 431 s). 3 cores was not simulated; it gets 3. Below about 40 clubs one process was as fast or faster on every machine (10 clubs, 8 cores: 49 s alone, 53 s with 2 helpers). Map steps: below 10 steps one process was faster (8 cores, 5 steps: 5.8 s alone, 7.6 s with 4 helpers; 10 steps: 11.4 s alone, 8.0 s with 8). Decoding DWD files on threads (eccodes releases the GIL): a ladder first fill on 4 cores 373 s with 1 thread, 258 s with 4; one thread per core was as fast as any count on every machine (2 cores: 289 s with 2 threads, 361 s with 1; 8 cores: 221 s with 8, 223 s with 4); 8 threads used 14 MB more memory than 4 (1,027 vs 1,013 MB peak).

On the Pi the helpers stay at 4; only the decode threads (1 to 4) and the points where helpers start (40 clubs, 10 map steps) change.

## Turned down

- Cores − 1 everywhere: within 3 % of the best on every machine too (4 cores 180 / 220 s, 8 cores 157 / 196 s), but on the Pi 3 helpers were 2 % slower on the ladder than 4; the owner keeps one per core from 4 cores up.
- Keeping "at most 4": on 8 cores 4 helpers took 161 / 220 s against 159 / 204 s with 8.

## Open

These numbers come from the simulator, not from other real machines. The network counts (clubs at once 4, DWD downloads 8) do not depend on the cores and are re-checked separately. The whole study is re-run in March 2027.
