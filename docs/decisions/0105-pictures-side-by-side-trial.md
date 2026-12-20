# 0105. Satellite pictures side by side

- Date: 2026-12-10
- Status: accepted, default 2 (owner chose "Trial 2 at once anyway" on 10 Dec 2026 and "Make 2 the default" on 17 Dec 2026, project thread "Speed up the Pi forecast run")
- Where: `scripts/publish_static.py` (`publish_pictures`, `pictures_at_once`), `backend/rowfrog/sources/sentinel2.py` (pacer lock, `units_here`)

## Decision

The publisher can look at `PICTURES_AT_ONCE` lakes' satellite pictures side by side. Default 2 since 17 Dec 2026 (it was 1 during the trial); `PICTURES_AT_ONCE=1` looks at one lake after another, as before. With 2 or more, the lakes due this run are looked at by that many threads; each thread has its own Copernicus sign-in client, and a 401 renews the shared sign-in once for all of them. The Copernicus pacer (275 requests and 275 units in any 60 s, decision 0071) is shared and now guarded by a lock, so the limits hold across the threads. The sharp-tile budget is counted under a lock too. Lakes refused twice (429) are asked again one after another at the end, and kept in `copernicus_deferred.json` if still refused, as before. The order lakes start in stays: held over first, then used lakes, then by name.

## Why

Pi timing 26 Nov to 10 Dec 2026: 35 runs had picture items, 20 of them took 5 s or more, median 1.9 s per lake, almost all of it waiting on Copernicus. The four big runs (the 5-day refresh) are held by the units pacer, so side by side does not help there. The other 16 runs took 287 s together; estimated about 184 s at 2 at once and about 135 s at 4, so roughly 10 s a day. That is small, so it is a trial on the Pi (`PICTURES_AT_ONCE=2` in `~/.config/rowfrog.env`) and the default stays 1. Copernicus' FAQ names a concurrency limit of 4 for a free (General) account, without saying for which API; 2 stays below it.

## Review

After a few days of the trial, compare picture seconds per run in the Pi's timing files with the 16 runs above, and look for 429s in the `copernicus:` lines. Then either keep 2 (change the default) or take the line out again.

## Result (17 Dec 2026)

Pi timing files and journal, trial 10 Dec 15:00 CET to 17 Dec (2 at a time) against 3-10 Dec (1 at a time):

| | 1 at a time | 2 at a time |
|---|---|---|
| Runs without pacer wait: seconds per lake | 2.68 (12 runs, 72 lakes) | 2.48 (8 runs, 86 lakes) |
| A 31-lake run | 58.8 s (5 Dec) | 46.9 s, 44.7 s (10, 15 Dec) |
| Big refresh runs (pacer) | 103-115 s | 81-109 s |

No 429s and no deferred lakes in 20 runs. Two lakes overlap only in part (their seconds add up to 1.2 times the step), and each lake takes a little longer (median 1.7 to 2.0 s). The gain is small, but nothing got worse, so 2 became the default and the Pi's trial line can go.
