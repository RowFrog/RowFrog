# 0074. Each job run goes to the usage counter, with its failures and the network state

- Date: 2026-11-29
- Status: decided (owner, calls-by-category thread, 29 Nov 2026 10:54 CET (09:54 UTC): "1) Do it 2) Do it 3) Do it" for run summaries, short failure reasons, and the connection state and model-check summary)
- Where: `backend/rowfrog/call_log.py` (`run_info`, `info_for`, `services_state`, `Log.failures`), `scripts/publish_static.py` (`run_counts`), `scripts/model_check.py`, `scripts/budget_check.py`, `cloudflare/usage/src/index.js` (`/calls` info, `/runs`), `cloudflare/usage/src/costs.js`, `cloudflare/usage/schema.sql` (table `runs`).

## Decision

- The POST each job run already makes to `/calls` also carries the run itself: start, duration, how it ended, the Pi's connection state, the job's own summary and the failed requests by service and category with their reasons. The counter keeps one row per run (table `runs`, 120 days like the call lines).
- The Costs page shows the runs and a "Failed requests and why" table, and both go into "Copy as text".
- Days stay UTC days; clock times on the page are German time with UTC in brackets (owner question 29 Nov 10:56 CET).

## Why

Reading the Pi's journal over ssh was the only way to see whether runs worked, how long they took and why requests failed (e.g. DWD radar: 53 of 955 requests failed on 29 Nov up to 10:40 CET, the reasons unknown without ssh).

## Cost

About 50 more D1 rows written a day (one per run; the forecast run every 30 minutes plus the model check, GKD log and budget check), against 100,000 free. No extra request: the info rides on the POST each run already makes.

## Turned down

- Full logs to D1: several MB a day, mostly noise; they stay in the Pi's journal.
