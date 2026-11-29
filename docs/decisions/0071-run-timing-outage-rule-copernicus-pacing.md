# 0071. The forecast run logs where its time goes, stops waiting for services that are down, and paces Copernicus by the minute

- Date: 2026-11-29
- Status: decided (owner, thread "Speed up the Pi forecast run", 27-29 Nov 2026; go 29 Nov 00:42 CET (28 Nov 23:42 UTC)). Proposal docs: timing logs https://claude.ai/artifact/9ziqKFCuy23W6BT6apQw5a, outages https://claude.ai/artifact/92xSqNGsHyrDzin8HRKXcV
- Where: `backend/rowfrog/timing.py`, `backend/rowfrog/outage.py`, `backend/rowfrog/source_status.py` (the request hook), `backend/rowfrog/sources/sentinel2.py`, `scripts/publish_static.py`, handbook "Timing logs", "Outage rule", "Copernicus pacing".

## Decision

- **Timing logs, level 2 by default.** Each run ends with a `times:` line per step (wall, net, wait, CPU; since 29 Nov side by side, without the earlier "=" and idle, because they overlap), a `net:` line per source, a `wait:` line per named pause, the 5 slowest items of each kind (club builds, lake views, map steps, pictures, inputs) and per-source answer times. The numbers also go to `timing_YYYY-MM.csv` (one row per run, Date local and UTC_Offset first, the Pi monitors' pattern) and `items-<UTC>.csv` (one row per club, lake, map step and picture; 14 days). `RW_TIMING=trace` adds one row per request in `trace-<UTC>.tsv` (7 days). systemd's own accounting is already on for the whole Pi, so nothing is added there.
- **Outage rule.** Connect timeout 3 s. A source is down after 2 failed connects or 3 timeouts or 5xx in a row (4xx and 429 never count); while down, its requests fail at once, with a test request after 30 s, 60 s, then every 2 min. At the first failed connect the network is checked (the Pi monitor's `services-state.json` if it says down or lan and is under 6 min old, else router, DNS and two TCP connects within 3 s). A source that failed in the last run starts on trial. A dropped GET is tried once more after 0.5 s, a timeout never. The modules' own retries stop while the rule runs. Warnings that weren't sent are not asked again in the run. A used club's radar is kept from its last forecast while under 2 h old. One `outage:` line.
- **Changed 29 Nov 2026 (owner).** In the 10:00 UTC all-clubs run two warnings requests to DWD's map server did not connect within 3 s at the start of the radar burst; DWD counted as down for 43 s, and 606 clubs, whose last check was 6 h old, got no warnings. Now: connect timeout 10 s, down after 3 failed connects in a row, and a club checked only every 6 h keeps its last warnings check until an hour past its next one (at most 7 h; 3 h as before for clubs checked every 30 min).
- **Copernicus pacing.** No fixed 2 s pause. At most 275 requests and 275 estimated processing units in any 60 s (the free limit is 300 of each). A 429 waits for Retry-After, else until the window frees, and asks once more; a second 429 waits 60 s, lowers the limits by 10 % for the run and moves the lake to the end of the queue; still refused, it goes first in the next run. `sentinel2.units_spent` counts the units (Copernicus's own figure when the answer has it, else the estimate) for the budget check. A `copernicus:` line compares estimated and reported units.

## Why

On 25 Nov the 17:00 run took 13.8 min and nothing showed what inside its steps was network, waiting or CPU; 2.7 of its 4.4 picture minutes were the fixed Copernicus pause. On 24 Nov a 75-minute outage of part of the internet (07:41-08:56 CET; router and DNS fine) made the 08:00 run take 55 min, because every club waited for DWD's warnings on its own.

## Turned down

- A second request hook beside `source_status.py`'s.
- "2 sources down = network down" (the Pi's own network state is known better).
- Giving up on a request Copernicus refused twice (it is deferred instead).
