# 0114. Model run check: keep the run, ask again, and a busy Open-Meteo is not down

- Date: 2026-12-13
- Status: accepted (owner, 13 Dec 2026, project thread "Restore run time text in club top tile")
- Where: `scripts/publish_static.py` (`check_model_run`, `last_seen_run`, `MODEL_RUN_ASKS_AT_S`, `MODEL_RUN_CHECK_S`), `backend/rowfrog/outage.py` (point 8, `BUSY_IS_NOT_DOWN`)

## Decision

1. When Open-Meteo's `meta.json` does not answer, the run seen last stands in while it is under 6 h old (#966), so the club header keeps "Modelllauf … UTC" (decision 0039) and the used clubs are not loaded again by the clock.
2. After a 503 or a timeout the check asks again at 10 s and 30 s from the first ask; an ask that ran past its time is followed at once, and the check never holds a run longer than 40 s in all (#967). Only this one request; the weather calls and other services keep their own handling.
3. The check's 503s do not count toward the outage rule's "down" for Open-Meteo (0071, new point 8). Its timeouts do, so it stops one short of the rule's limit; failed connects and requests the rule held back are not asked again. Every other request counts as agreed in November.

## Why

On 13 Dec 2026 the MRC 1880 header showed only "Aktualisiert 13:02": at 13:00 CET the check got a 503, the Pi fell back to the clock, reloaded the used clubs and wrote their files without the run. The Pi's journal (29 Nov to 13 Dec, 704 runs) had 14 such 503s, all in :00 runs, never twice in a row; the :30 run always got through. A 503 there means busy, not down.

The owner did not want longer runs: a background retry was measured first (only 2-5 s before the club weather in 97 % of 608 runs, so nothing to hide behind), and the retry costs 10-40 s only in the runs that get a 503 (about 2 %). #967's three counted asks could have taken Open-Meteo down for the run's weather calls; point 3 closes that.
