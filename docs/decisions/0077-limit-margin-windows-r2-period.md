# 0077. Limits kept under 70 %, Open-Meteo also by any 60 minutes and 24 hours, R2 by its billing period

- Date: 2026-11-29
- Status: decided (owner, calls-by-category thread, 29 Nov 2026 12:23 CET (11:23 UTC): "Yes, do so" to adding the busiest 60 minutes and 24 hours with a 70 % margin; R2 dashboard screenshots 12:24 and 12:25 CET)
- Where: `backend/rowfrog/limits.py` (`window_check`, `month_period`, `storage_finding`), `backend/rowfrog/call_log.py` (`recent_entries`), `backend/rowfrog/cloudflare_usage.py` (`r2_storage`), `scripts/budget_check.py`, `cloudflare/usage/src/costs-page.js`.

## Decision

- Margin: every limit is kept under 70 % (warning from 70 %, alert from 85 %, as before), so a window that is counted differently than we think, extra runs or growth still fit.
- Open-Meteo publishes no reset time, and its status page gives times in UTC. So the daily budget check also measures its hour and day as **any 60 minutes** and **any 24 hours** of the last 7 days, from the runs the Pi keeps in its call log (start and end of each run). A run counts whole in every window it touches, so the figure is never too low.
- R2's free operations count per **billing period**, which for this account runs from the 10th to the 10th (dashboard: usage "November 10 - December 10"). The check and the Costs page project R2 over that period, not the calendar month.
- R2 storage is checked too: the bucket's size against the free 10 GB.

## Measured 29 Nov 2026

- Open-Meteo: busiest 60 minutes 2,672 calls (29 Nov 05:00 to 06:00 CET (04:00 to 05:00 UTC): all-clubs run, all-lakes run and model check) = 53 % of 5,000; per minute the code paces itself at 300 (50 % of 600); busiest day 6,494 (19 Nov) = 65 %, since 20 Nov 53 to 56 %; month about 52 %.
- R2 (dashboard, 12:24 CET): 204.7 MB in 1.9k files (2 % of 10 GB); since 10 Nov 181,760 class A (about 28 % projected for the period) and 250,310 class B (about 4 %). Last 24 hours: 9.01k class A, 14.31k class B.
- Workers 4,380 requests a day (4 %); D1 746 rows written in 24 hours (under 1 %), 143 kB.
