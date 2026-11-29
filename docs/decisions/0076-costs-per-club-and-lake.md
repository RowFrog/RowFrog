# 0076. What each club and lake costs, per UTC day

- Date: 2026-11-29
- Status: decided (owner, calls-by-category thread, 29 Nov 2026 11:04 CET (10:04 UTC): filters for a single club or lake, used/unused and club runs vs lake views "sound good", with a proposal for what is left and a check that the writes stay within Cloudflare's free limit)
- Where: `backend/rowfrog/place_log.py`, `backend/rowfrog/usage.py` (`report_places`), `scripts/publish_static.py`, `cloudflare/usage/src/index.js` (`POST /places`), `cloudflare/usage/src/costs.js` (`/costs/places`), `cloudflare/usage/src/costs-page.js` ("Clubs and lakes"), `cloudflare/usage/src/retention.js`, `cloudflare/usage/schema.sql` (`places`, `place_months`).

## Decision

- The forecast run notes every club and lake whose weather it loaded fresh, with a weight: a club's share of its launch point (clubs at one point share it, #680), a lake's number of grid points. At the end of the run its Open-Meteo calls for club weather (club-48h, sleet) and lake views (lake-views) are split over those places by weight. A place's calls are therefore a calculated share, not a measurement: one request carries many points. Outlook, UV, daily-mean and other-model calls are not split per place.
- The Pi adds the shares up per place and UTC day in one file (`places-YYYY-MM-DD.json` in the call-log folder). The first run after the day ended sends it once (`POST /places`); a day the counter did not take is sent again by the next run (up to 100 days back). Sent files stay 35 days on the Pi.
- The usage counter keeps the day rows 13 months; monthly totals (`place_months`, made again each night for this and last month) for good.
- The Costs page gets "Clubs and lakes": loaded only when opened, for the page's period; search, clubs/lakes, used/unused, the 50 places with the most calls with their share, days used, app loads and fresh loads; a click opens the place's days (or months), kept in the address (`/costs?place=club/mrc-1880`). It is part of the Markdown export.

## Cost (checked 29 Nov 2026)

- Writes: about 990 places a day, sent once (sending after every run would be about 47,000 rows a day); the nightly monthly totals about 2,000 more. Together a few thousand of D1's free 100,000 a day (reset 00:00 UTC).
- Size: about 990 rows a day of about 60 bytes, about 25 MB for 13 months, plus about 12,000 monthly rows a year: within D1's free 500 MB.
- Reads: only when "Clubs and lakes" is opened. A 35-day view reads about 35,000 rows; periods over 93 days use per-month sums; free are 5 million a day.

## Later

- Split the outlook, UV, daily-mean and other-model calls per place too.
- Free variables / load unused lakes less often (owner's pick pending).
