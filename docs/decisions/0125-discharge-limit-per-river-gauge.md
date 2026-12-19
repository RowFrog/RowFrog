# 0125. Discharge limit per river gauge, and old discharge counts as missing

- Date: 2026-12-18
- Status: accepted (owner's pick, 18 Dec 2026, after the Heidelberg Up 404s)
- Where: `backend/rowfrog/river.py` (`q_min_from_remark`, `discharge_expected`, `now_at`, `speedNote`), `backend/rowfrog/api.py` (`_gauge_readings`, `_missing_discharge`), `scripts/river_gauge_survey.py` (`qMinCm`), `scripts/river_gauge_compare.py`, `data/river-gauges.json`.

## Decision

- Some PEGELONLINE stations say in their remark below which level they give no discharge ("Abflussermittlung unter W=221cm nicht möglich"). The survey keeps that level as `qMinCm` in the gauge file. On 17 Dec 2026 three of our gauges had one: Heidelberg Up 221 cm, Duisburg-Ruhrort 120 cm, Wesel 70 cm.
- The publisher still asks for Q at every level, because the cut is not exact.
- Below `qMinCm`, a missing Q is expected: logged as info, and the river block says `speedNote: "low_water"`.
- At or above `qMinCm`, or with no limit known, a missing Q is a fault: logged as a warning, and the river block says `speedNote: "no_discharge"`.
- Q older than 6 hours (`river.MAX_AGE`, as for the level) counts as missing, so no old flow speed is shown as current.
- The weekly health check runs `scripts/river_gauge_compare.py` (one read-only call for all PEGELONLINE stations). It lists gauges or series added or gone, changed limits, and Q more than 6 hours behind the level. A difference becomes a small PR to the gauge file.

## Why

From 13 Dec 2026 the Pi logged a warning every 6 hours: PEGELONLINE answered 404 for Heidelberg Up's discharge. The station's level (203 cm) was below its 221 cm limit, and PEGELONLINE drops the Q series then. On the same day the two Fulda gauges (Guntershausen, Bonaforth) served a level from 18:45 but discharge only up to 05:00, and the publisher took that 14-hour-old value as current.

## Turned down

- Not asking for Q below the limit: the owner pointed out that the switch happens around the limit, not exactly at it.
- Dropping Q for Heidelberg Up from the gauge file: Q comes back when the level rises.
- Only silencing the warning: the owner wants to know beforehand when a missing Q is expected.
