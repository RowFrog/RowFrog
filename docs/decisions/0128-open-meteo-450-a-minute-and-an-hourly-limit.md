# 0128. Open-Meteo: 450 calls a minute, and an hourly limit of 4,000 / 4,500

- Date: 2026-12-20
- Status: decided (owner, 20 Dec 2026: "I think we should go to a hourly limit of 4000 out of 5000 and to limit per minute of 450 out of 600"; the GitHub backup uses the same limits, with a note to go back to 300 a minute if needed; card "How should a run handle the hourly Open-Meteo limit?", option A, 22:51 CET (21:51 UTC))
- Where: `backend/rowfrog/sources/open_meteo.py` (`MAX_CALLS_PER_MINUTE`, `HOUR_SOFT`, `HOUR_HARD`, `HourLimit`), `scripts/publish_static.py` (`open_meteo_last_hour`, `batch_retry_wait`, `report_run_calls`), `backend/rowfrog/limits.py` (`calls_since`, `WINDOW_LEVELS`), `backend/rowfrog/call_log.py` (`current_part`)

## Context

Open-Meteo's free API allows 600 calls a minute, 5,000 an hour and 10,000 a day. The publisher paced itself at 300 a minute, half of 600, because the publish job then ran on GitHub's shared runners. Since the Pi publishes, every lake reload spends about 460 s of its 10-11 minutes waiting for that pacing (Pi journal, 13-20 Dec 2026). The busiest 60 minutes reached 3,792 calls on 20 Dec 2026 (the all-clubs run and the lake reload an hour later), and nothing in the code watched the hour.

## Decision

- **Minute:** at most 450 weighted calls in any 60 seconds (75 % of 600). The GitHub backup workflow uses the same value; if it gets 429 answers on GitHub's runners, 300 is the value to go back to (comment at `MAX_CALLS_PER_MINUTE`).
- **Hour, soft limit 4,000:** each publish run starts with the calls of the runs in the Pi's call log that ended in the last 60 minutes (each run counted whole, so the figure is never too low) and adds its own. Above 4,000, a request for a club or lake nobody uses (call log part "other") is not sent: it fails like a failed batch, the old file stays, and the next run loads it. Requests for places in use (part "used") and requests the run does not split by place (part "all", for example a run without usage data) still go out.
- **Hour, hard limit 4,500:** above it no request is sent. That still leaves 10 % below Open-Meteo's 5,000.
- A held-back batch is not tried again in the same run (the hour does not free up within the retry waits).
- The run log says how many requests the limit held back: `Open-Meteo hour limit: N requests for places not in use held back above 4,000, M held back above 4,500; K calls in the 60 minutes before this run`.
- **Monitoring (changes decision 0077 for this one window):** the budget check's busiest 60 minutes for Open-Meteo warns from 80 % (4,000) and alerts from 90 % (4,500), matching these limits. Everything else keeps 70 / 85 %.

## Limits of this

- Another job that runs at the same time (the model check) is only counted once it has finished and written its call log line.
- The GitHub backup has no call log, so there it only counts its own calls.

## Alternatives

- Hold back everything above 4,000, places in use too: simpler, but a club somebody looks at could then keep an old forecast.
- No hourly rule, only heavy runs scheduled at least an hour apart: nothing in the code would stop a run that is heavier than planned.
