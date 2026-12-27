# 0139. TLS key log for the map server while the Pi records its traffic

- Date: 2026-12-26
- Status: ended 27 Dec 2026 (accepted by the owner 26 Dec 2026, in the thread on DWD connection errors: "Yes, do so", after asking whether the key log helps in the first round). The capture ended by itself on 26 Dec 2026 at 23:10 CET after its third kept error; its kept folders were copied on 27 Dec 2026, and the key log code was removed in the next release.
- Where: `backend/rowfrog/tls.py` (`keylog_context`, `transport_for`, `close_twin`), `backend/rowfrog/source_status.py` (the async transport hook).
- Ends: transition code. It goes in the next release once the capture of the map server's traffic has ended (14 days, or 3 kept errors) and its kept folders are copied; every connection then uses the shared TLS setup again, as before this decision.

## Decision

- While the Pi records the traffic to maps.dwd.de (its capture script creates `/dev/shm/dwd-capture/keylog-on` and a key file `/dev/shm/dwd-capture/keys` the forecast run may write), requests to maps.dwd.de go through a twin of their client's transport whose TLS setup logs the session keys to that file. The twin has the same certificate checks, authorities and pool settings; only the key log differs.
- Requests to every other host never log keys. Without the two files nothing changes. The files are read once per run, so a run that starts after the capture ended (the script removes `keylog-on`) uses the shared setup alone.

## Why

- `[SSL: RECORD_LAYER_FAILURE]` means a TLS record failed its checks. The capture alone shows the record headers; with the keys it also shows whether the record's contents failed the integrity check (bad MAC) and what they held: damaged bytes, a cut record, or data of another connection. That is the evidence a report to DWD needs, and errors come in clusters, so it is taken from the first episode on.
- A key log for all hosts (`SSLKEYLOGFILE`) would also hold the keys of the uploads to R2 and the Cloudflare and Open-Meteo calls.

## Effect

- One extra TLS setup per run while the capture runs (about 6 ms of CPU) and one key line per new connection to maps.dwd.de. The download job (opendata.dwd.de, its own sync client) is not touched.
- A connection only ever serves one host, so connection reuse is as before. The findings note when the key log was on, so a change in the error rate is not read wrongly.
