# 0069. Every outside call is logged by category, used or other, on D1 and the Pi

- Date: 2026-11-28
- Status: decided (owner, thread "Track API call costs by category", 28 Nov 2026 17:14 CET (16:14 UTC): option D = C (categories, used/other, points and variables for all services) + the app side + the Pi mirror + a Costs page; yes to the Pi connection monitor's `services-state.json`; free variables and other savings after this). Proposal doc: https://claude.ai/artifact/L84fioJqpGcpcRfzqgLmdR
- Where: `backend/rowfrog/call_log.py`, `backend/rowfrog/call_costs.py`, `backend/rowfrog/cloudflare_usage.py` (app side), `backend/rowfrog/source_status.py` (listeners), `scripts/publish_static.py`, `scripts/model_check.py`, `scripts/budget_check.py`, `cloudflare/usage/` (`/calls`, tables `calls` and `call_runs`), handbook "Calls by category".

## Decision

- Every request the jobs make to an outside service is counted on a line per day, job, service, category and part (`used`, `other`, `all`). Open-Meteo lines also carry the points, Open-Meteo's own count and the variables asked for. Schneeregen keeps its own line (decision 0042).
- No request is made for counting. Each run sends its lines in one POST to the usage counter (D1, 120 days).
- The Pi keeps the same lines: appended once per run to a day file in STATE, packed per month into `~/data/rowfrog/archive/<year>/`; unsent lines wait in an outbox file that is written whole (the Pi project's answers in the proposal doc, 28 Nov).
- Failures while the Pi's connection monitor says the network is down or LAN-only count as `offline` too.
- The app side (requests to api.rowfrog.com by kind) comes from Cloudflare's own request analytics once a day, not from a count in the Worker, so it costs no D1 writes.
- The daily budget check shows "Calls by category" and writes `call-costs-latest.json` for the Pi's tile.
- Used and other clubs and lakes are fetched in batches of their own, so their costs can be told apart. Open-Meteo counts per point, so the calls stay the same; at most a few more requests per run.
- A Costs page at api.rowfrog.com/costs, behind Cloudflare Access (the Worker checks the Access token itself and answers 404 until Access is set up), shows the lines from D1.
- Clubs that share a launch point share one Open-Meteo point: asked once per run; a club there that is not due yet comes along with a due one in the same cold band (part 3, the first saving after the logging; 611 clubs, 563 points).

## Why

Until now only the daily total per service and job was known, not which part of a run spent it. On 19 Nov test traffic made 37 clubs "used" and Open-Meteo reached 69 % of its free day; a used/other split would have shown it the same day. Open-Meteo has no meter on the free plan, so our count is the only one. Calls to services without a hard limit (DWD, GKD) become visible before one of them blocks us.

## Turned down

- A: a log on the Pi only (needs Pi access to read).
- B: categories without used/other, points and variables.
- Counting the app side in the Worker (a D1 write per app request).
- The mirror file written whole on every run (grows to over 1 GB of SD writes a day by month end).
