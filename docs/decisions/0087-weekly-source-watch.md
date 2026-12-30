# 0087. A weekly watch for unannounced changes at Open-Meteo and DWD, on GitHub Actions

- Date: 2026-12-02
- Status: decided (owner, thread "Fix missing forecast refreshes since Monday", 2 Dec 2026 18:27 CET (17:27 UTC): "Yes, build a weekly check. Can't/Shouldn't it be done by the Pi, GitHub, Cloudflare worker instead?!")
- Where: `scripts/source_watch.py`, `.github/workflows/source-watch.yml`, `backend/tests/test_source_watch.py`; the "Source changes" issue.

## Decision

Every Monday 06:50 CET (05:50 UTC) the workflow "Source watch" checks:

- **Model runs:** meta.json of every model the forecast runs (icon_seamless: ICON-D2, ICON-EU, ICON global) and the model check use. A new redirect, an error, or a newest run older than twice the model's update interval plus 2 hours is named. Metadata calls are free at Open-Meteo.
- **Variables:** a 48-hour forecast at MRC 1880's launch point with the forecast runs' variables, for icon_seamless and each ICON model alone. A variable empty in more than half of the hours is named. About 1.4 calls per request, 4 requests: about 6 Open-Meteo calls a week, counted on the Costs page as job "source-watch".
- **Pages:** the text of Open-Meteo's DWD docs page (the lines under "Data Sources" are shown when it changes) and DWD's open-data news page, including new links to news items.
- **Releases:** new entries in Open-Meteo's GitHub releases feed, with the words that touch us (icon, dwd, native, visibility, meta.json, seamless, metadata).

The state between runs is a hidden comment in the "Source changes" issue. The run rewrites the issue text each week and comments only when something is new (GitHub then e-mails the owner); the thread "Run recurring background tasks" reads the issue in the Monday health check. On a pull request that changes the script, the workflow only prints.

## Why

From 30 Nov to 2 Dec 2026 no fresh forecasts loaded. Open-Meteo moved dwd_icon_d2 to the native ICON grid on 30 Nov; the old meta.json stopped updating and later redirected (fixed by #759), and visibility went missing from ICON-D2. Open-Meteo announced it only in a paragraph on its DWD docs page, DWD on an open-data news page, and neither has a feed; Open-Meteo's releases feed had nothing.

## Machine

GitHub Actions: it is not the forecast machine, so a broken Pi or a stopped forecast run does not hide the warning, the issue gives an e-mail without new setup, and the public repository's minutes are free. The Pi would need its own way to tell the owner and runs the very code that broke; a Cloudflare Worker cron could do the meta.json part but not easily keep page texts and diffs.

## Turned down

- A watch every day: the changes come weeks apart, and the forecast run itself now notices a frozen run (#759).
- Hashing the whole HTML: scripts and styles can change without any change in what the page says; only the visible text is compared.
