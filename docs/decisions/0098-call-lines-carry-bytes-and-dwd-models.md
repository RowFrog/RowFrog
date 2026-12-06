# 0098. Call lines carry their bytes; DWD model files by model

- Date: 2026-12-06
- Status: accepted (owner, 6 Dec 2026, project thread "Review the logging doc": "Generally agreed" to splitting DWD by kind and model)
- Where: `backend/rowfrog/call_log.py` (`RULES["dwd"]`, `Line.bytes_in` / `bytes_out`, `Log.counter`), `backend/rowfrog/source_status.py` (a listener may return a byte counter), `backend/rowfrog/call_costs.py` ("MB in" column).

## Decision

- Every call line (per day, job, service, category and part) also carries `bytes_in` and `bytes_out`, counted the same way as `sources-status.json`'s bytes: request line, headers and body sent; answer headers and body as they cross the network (compressed where the server compresses); no TLS, TCP or DNS overhead. Nothing new is fetched for this.
- DWD model files (`weather/nwp/v1/m/<model>/`) get one category per model: `icon-d2-ruc`, `icon-d2`, `icon-eu`, `icon-global`. Other files under `weather/nwp/` stay `weather-maps`.
- The budget check's "Calls by category" table gets an "MB in" column; `call-costs-latest.json` gets `bytes_in` per service.
- `sources-status.json` stays one `dwd` entry: it tells the Pi's connection monitor whether DWD answers.

## Why

DWD downloads went from a few MB to an estimated 13 GB a day with the DWD ladder trial (0096). The trial is to show whether the ladder is worth its download volume against option 1, so the volume is needed per model and per kind (radar, warnings, model files), per day. Before, call lines had requests only and all model files were one category.

## Turned down

- Splitting a model's files further by use (ladder, visibility, maps): each caller would have to say what it fetches for; the model is enough for the trial question.
- One `sources-status.json` entry per DWD kind: that file is an up/down signal, not a cost report.

## Open

The usage counter (Worker, D1 `calls` and `call_months`) stores and shows the bytes only after a schema change and a Worker deploy, in a separate PR. Until then the bytes are kept in the Pi's call-log day files only; the Worker ignores the extra fields.
