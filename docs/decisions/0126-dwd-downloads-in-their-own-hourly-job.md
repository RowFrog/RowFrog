# 0126. DWD downloads in their own job, twice an hour

- Date: 2026-12-20
- Status: accepted (owner, Pi speed thread, 6 Dec 2026: the ladder's downloads in their own job at :50, the lake reload moved to 05:00 and 17:00 UTC once that job exists; started after the ladder was switched on, #884, 20 Dec 2026 17:05 CET (16:05 UTC))
- Where: `scripts/dwd_download.py`, `backend/rowfrog/source_status.py` (`EXPECT`), `backend/tests/test_dwd_download.py`; step 4: `backend/rowfrog/sources/dwd_ladder.py` (`top_up`), `scripts/publish_static.py` (`build_ladder`). The unit and timer live in the Pi's script folder.

## Decision

The DWD ladder's downloads (decision 0096: ICON-D2-RUC, ICON-D2, ICON-EU, ICON global, plus the fog-inputs test's fields, decision 0107) get their own job, `scripts/dwd_download.py`, started on the Pi at :25 and :50 UTC (owner, 20 Dec 2026 18:42 CET (17:42 UTC)): DWD's file times of 19-20 Dec 2026 show ICON-D2-RUC complete at :40-:47, ICON-D2 at :06, ICON-EU at :10 and ICON global at :21-:22, so :50 serves RUC and :25 the other three before the forecast runs at :00 and :30. It registers every club's launch point and the test points in the run store (`dwd_store`), exactly as the publish run's "dwd ladder" step does, and fills the newest runs within 600 s (`RW_DWD_DOWNLOAD_BUDGET_S`). The publish runs at :00 and :30 then find the files there.

Rollout, one step at a time (plan agreed with the Pi project, 6 Dec 2026):

1. This job in RowFrog (nothing starts it yet).
2. The unit and timer in the Pi's script folder; the Pi project adds the timer on the Pi.
3. A few :50 runs are checked on the Pi.
4. The publish runs stop starting downloads of their own. They only fetch again the files of a run the job has already started that are still missing (a download that failed in the job, a few minutes earlier), within a short time budget. They never start a newer run (owner, 20 Dec 2026 17:34 CET (16:34 UTC)). Built 20 Dec 2026 after clean first runs at 20:25 and 20:50 CET (19:25 and 19:50 UTC; Pi project): `dwd_ladder.top_up`, budget `RW_DWD_TOP_UP_BUDGET_S` (default 60 s, shared with the fog inputs); `RW_DWD_PUBLISH_DOWNLOADS=full` goes back to full downloads in the publish runs without a code change.
5. The lake reload moves to the 05:00 and 17:00 UTC runs. Built 23 Dec 2026 after 120 clean job runs since step 4 (0 failed files, every publish run took all clubs from the ladder, Pi journal 20-23 Dec): the lakes nobody uses load in the first run from 05:00 and 17:00 UTC (`LAKE_OTHER_LOOKS`, fixed hours instead of 1 h 30 min after the 00/12 UTC model run became ready, which had put them in the 04:30 and 16:30 UTC D2 weather maps runs).

Until step 4 both download in full: the store writes every file through a temporary file and a rename, so a run never reads half a file, and a file the other job already has is not fetched again. Only if both work on the same new run at the same moment can a file be fetched twice (rare: the job normally ends within a few minutes).

## Logging

As the Pi's other jobs: one line per model and one summary line (`dwd download: N files, X MB in, K failed; models ...`), the shared timing lines (`times: run ...`), a failed download as a warning on stderr (the next run fetches it), a job failure as an error on stderr with exit 1. Requests go to `sources_status.json` and the call log as the job `dwd-download`; the timing row to `timing/dwd_download_YYYY-MM.csv`. With `RW_DWD_LADDER=off` the job does nothing.

## The Pi's RAM folders

The run store stays on the card (owner, 20 Dec 2026: no move of the DWD store to RAM for now). The job does not touch the published site folder, so moving that folder to RAM does not affect it. The job runs from a temporary copy of the code in /tmp, which is already in RAM. If the store ever moves to RAM, it is empty after a reboot, and the next job or publish run fills it again (a first fill took 196 s on the Pi, within the job's 600 s).

## Why

Downloads inside the publish runs make the club forecasts wait for DWD (ladder step median 37-45 s, up to 196 s on a first fill, Pi 5-19 Dec 2026). DWD's runs come at fixed times; fetching them at :25 and :50 means the :30 and :00 runs only read what is there. The lake reload can then move away from the D2 maps runs it collides with today.
