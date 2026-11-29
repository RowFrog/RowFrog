# 0075. Costs data kept 25 months; periods, comparison, filters and limits over time

- Date: 2026-11-29
- Status: decided (owner, calls-by-category thread, 29 Nov 2026 11:04 CET (10:04 UTC): retention as suggested if within Cloudflare's free limits, periods, filters and a block for every service with a limit "sound good"; check the limits' reset times)
- Where: `cloudflare/usage/src/retention.js`, `cloudflare/usage/src/index.js` (nightly clean-up), `cloudflare/usage/src/costs.js` (`/costs/data?from=&to=`), `cloudflare/usage/src/costs-page.js` (the page), `cloudflare/usage/schema.sql` (`call_months`), `backend/rowfrog/limits.py` (`daily`), `backend/rowfrog/call_log.py` (calls per run), `scripts/budget_check.py`.

## Decision

- Keep the call lines, daily totals, budget reports and club/lake loads 25 months, so a month can be compared with the same month a year before; monthly totals of the call lines for good. Job runs stay 120 days.
- The Costs page gets quick periods and from–to, a comparison (period before, same days a year before), filters (service, category, job, used/unused, clubs/lakes/other) and "Limits over time": one block per free limit with bars per day or month.
- Days stay UTC days; clock times show German time with UTC in brackets.

## Limit resets (checked 29 Nov 2026)

- Cloudflare Workers requests (100,000 a day) and D1 (100,000 rows written, 5 million read a day): 00:00 UTC; D1 queries fail above the free daily limits since 1 Sep 2026.
- Cloudflare R2 (1 million class A, 10 million class B a month): monthly; calendar month or billing period not stated.
- Copernicus (10,000 requests and 10,000 processing units a month): reset on the 1st of the month; time zone not stated.
- Open-Meteo (600 a minute, 5,000 an hour, 10,000 a day, 300,000 a month, per IP): no reset time published; the monthly limit is not enforced yet. So the page also shows the busiest hour from the job runs.

## Cost

D1 free: 500 MB per database, 5 GB per account. Measured 29 Nov: 98.3 kB for 467 rows (about 210 bytes a row); about 120 rows a day without per-place data, about 20 MB for 25 months. Writes: about 120 a night more for the monthly totals. A 12-month view reads about 18,000 rows of 5 million a day.

## Later

- Per-place data (a single club or lake): the Pi adds up per place and UTC day and sends once a day (about 990 rows, never per run: about 47,000); daily rows 13 months, then monthly.
