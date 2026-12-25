# 0098. Call lines carry their bytes; DWD model files by model; R2 uploads by kind

- Date: 2026-12-06
- Status: accepted (owner, 6 Dec 2026, project thread "Review the logging doc": "Generally agreed" to splitting DWD by kind and model)
- Where: `backend/rowfrog/call_log.py` (`RULES["dwd"]`, `Line.bytes_in` / `bytes_out`, `Log.counter`, `upload_kind`, `uploaded`), `backend/rowfrog/source_status.py` (a listener may return a byte counter), `backend/rowfrog/call_costs.py` ("MB in" column), `scripts/publish_static.py` (`Uploader`), `scripts/model_check.py` and `scripts/budget_check.py` (`timing.start`), `backend/rowfrog/cloudflare_usage.py` (`MONITOR_HOST`, now `MONITOR_HOSTS`: decision 0137).

## Decision

- Every call line (per day, job, service, category and part) also carries `bytes_in` and `bytes_out`, counted the same way as `sources-status.json`'s bytes: request line, headers and body sent; answer headers and body as they cross the network (compressed where the server compresses); no TLS, TCP or DNS overhead. Nothing new is fetched for this.
- DWD model files (`weather/nwp/v1/m/<model>/`) get one category per model: `icon-d2-ruc`, `icon-d2`, `icon-eu`, `icon-global`. Other files under `weather/nwp/` stay `weather-maps`.
- The budget check's "Calls by category" table gets an "MB in" column; `call-costs-latest.json` gets `bytes_in` per service.
- The forecast run's uploads to R2 while it runs (`Uploader`, rclone) become call lines of service `r2`: one request per file (each file is one R2 write, a class A operation), the files' bytes as `bytes_out`, by kind of file as on the app side: `club-forecast`, `club-models`, `lake-view`, `maps`, `pictures`, `status`, `other-files`.
- The model check, the GKD log and the budget check start `timing` as the forecast run does: one row per run (wall, CPU, peak memory, disk read and written, net per source) in `timing/<job>_YYYY-MM.csv` next to `sources-status.json` (the Pi only).
- The budget check counts the requests to the Pi's monitor page (`monitor.rowfrog.com`, owner yes 6 Dec 2026; replaced by four addresses in decision 0137) from Cloudflare's request analytics, as it does the app side: one daily line, service `monitor`, category `page`. The page gets no Worker in front just to count it, so it uses no Worker requests and no D1 writes beyond that line.
- `sources-status.json` stays one `dwd` entry: it tells the Pi's connection monitor whether DWD answers.

## Why

The owner wants each job's network, CPU, memory and disk use split where it helps decide something (6 Dec 2026), not every figure there is. DWD downloads went from a few MB to an estimated 13 GB a day with the DWD ladder trial (0096). The trial is to show whether the ladder is worth its download volume against option 1, so the volume is needed per model and per kind (radar, warnings, model files), per day. Before, call lines had requests only and all model files were one category. R2 writes were the busiest Cloudflare limit (about 20 % on 29 Nov 2026), with no split by kind; the other Python jobs had only systemd's "Consumed" line.

## Turned down

- Splitting a model's files further by use (ladder, visibility, maps): each caller would have to say what it fetches for; the model is enough for the trial question.
- One `sources-status.json` entry per DWD kind: that file is an up/down signal, not a cost report.

## Open

- The full copy after the run (`run-publish.sh` in the Pi's script folder: `rclone sync`, its list and head requests) stays one `r2` entry in `sources-status.json`; splitting it needs rclone's own statistics.
- The usage counter (Worker, D1 `calls` and `call_months`) stores the bytes and the Costs page shows them ("MB in", "MB out") after the second PR: D1 migration `cloudflare/usage/migrations/0098-call-bytes.sql` first, then the Worker deploy (owner's written OK). Until then the bytes are kept in the Pi's call-log day files only; the old Worker ignores the extra fields.
