# 0105. Satellite pictures side by side (trial setting)

- Date: 2026-12-10
- Status: trial (owner chose "Trial 2 at once anyway" on 10 Dec 2026, project thread "Speed up the Pi forecast run")
- Where: `scripts/publish_static.py` (`publish_pictures`, `pictures_at_once`), `backend/rowfrog/sources/sentinel2.py` (pacer lock, `units_here`)

## Decision

The publisher can look at `PICTURES_AT_ONCE` lakes' satellite pictures side by side. Default 1: one lake after another, exactly as before. With 2 or more, the lakes due this run are looked at by that many threads; each thread has its own Copernicus sign-in client, and a 401 renews the shared sign-in once for all of them. The Copernicus pacer (275 requests and 275 units in any 60 s, decision 0071) is shared and now guarded by a lock, so the limits hold across the threads. The sharp-tile budget is counted under a lock too. Lakes refused twice (429) are asked again one after another at the end, and kept in `copernicus_deferred.json` if still refused, as before. The order lakes start in stays: held over first, then used lakes, then by name.

## Why

Pi timing 26 Nov to 10 Dec 2026: 35 runs had picture items, 20 of them took 5 s or more, median 1.9 s per lake, almost all of it waiting on Copernicus. The four big runs (the 5-day refresh) are held by the units pacer, so side by side does not help there. The other 16 runs took 287 s together; estimated about 184 s at 2 at once and about 135 s at 4, so roughly 10 s a day. That is small, so it is a trial on the Pi (`PICTURES_AT_ONCE=2` in `~/.config/rowfrog.env`) and the default stays 1. Copernicus' FAQ names a concurrency limit of 4 for a free (General) account, without saying for which API; 2 stays below it.

## Review

After a few days of the trial, compare picture seconds per run in the Pi's timing files with the 16 runs above, and look for 429s in the `copernicus:` lines. Then either keep 2 (change the default) or take the line out again.
