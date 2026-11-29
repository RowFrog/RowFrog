# 0073. Costs page: limits, Day / Month switch and export

- Date: 2026-11-29
- Status: decided (owner, calls-by-category thread, 29 Nov 2026 10:42 and 10:44 CET (09:42 and 09:44 UTC): an easy export to share the page, one view with the website's figures and the budget report together, and a switch between daily and monthly limits)
- Where: `cloudflare/usage/src/costs.js` (page and `/costs/data`), `cloudflare/usage/src/index.js` (`/reports`), `cloudflare/usage/schema.sql` (table `reports`), `backend/rowfrog/usage.py` (`report_budget`), `scripts/budget_check.py`.

## Decision

- The daily budget check also sends its report (the numbers of `budget-latest.json` and the text of `budget-latest.md`) to the usage counter, one D1 row per day. The files on the Pi stay the source; the row is a copy for the page.
- The Costs page shows the limits from that report next to the calls, with a Day / Month switch: daily limits with the chosen day's lines, monthly limits (projected to the month's end) with the month's lines summed.
- Buttons "Copy as text" (Markdown of the shown view plus the budget report), "Download .md" and "Download .json". Printing hides the controls and opens the whole report.

## Cost

One POST a day from the Pi: 1 Worker request and 1 D1 row written, under 1 % of any free limit. Opening the page reads up to 62 days of lines and reports.

## Turned down for now

- Sending full logs: several MB a day, mostly noise; they stay on the Pi.
- A summary of every Pi run: offered to the owner as a next step.
