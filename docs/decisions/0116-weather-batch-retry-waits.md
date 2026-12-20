# 0116. Weather batches: a short wait after a busy answer, none while Open-Meteo is down

- Date: 2026-12-13
- Status: accepted (owner, 13 Dec 2026, project thread "Restore run time text in club top tile")
- Where: `scripts/publish_static.py` (`_batched`, `batch_retry_wait`, `RETRY_WAITS`, `BUSY_RETRY_WAITS`), `backend/rowfrog/sources/open_meteo.py` (`resting`)

## Decision

A failed Open-Meteo weather batch (clubs and lakes) is tried again:

- after a 503, a timeout or a broken answer: after 10 s, then 30 s;
- after "429 too many requests": after 65 s, then 120 s, past Open-Meteo's per-minute limit, as before;
- not at all while Open-Meteo counts as down (outage rule 0071, or open_meteo's own count of failures in a row): the batch keeps its last weather at once.

Failed batches still count toward the outage rule as agreed.

## Why

From 23 Nov to 13 Dec 2026 (985 forecast runs, Pi journal) a batch failed in 4 runs: three times once (two 503s, one timeout) with the second attempt working, after 65 s of waiting each; once all attempts in the 24 Nov internet outage (run 55 min, before the outage rule). No 429 at all. The 65 s wait was meant for 429. During an outage every batch would still have waited 65 + 120 s, though the outage rule says to stop waiting.
