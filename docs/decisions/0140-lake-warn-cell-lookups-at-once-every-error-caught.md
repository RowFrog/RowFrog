# 0140. Lake warn cell lookups: several at once, every error caught

- Date: 2026-12-26
- Status: accepted (owner, 26 Dec 2026 18:52 CET, thread "Find the cause of DWD connection errors": "Parallel + catch only", no time limit)
- Where: `scripts/publish_static.py` (`_load_lake_cells`, `_look_up_lake_cells`, `LOOKUP_ERRORS`).
- Extends: decision 0130 (lake warnings per part of the lake).

## Decision

- The due lakes' warn cells are looked up `WARN_CELL_LOOKUPS` (8) lakes at once, as the clubs' warn cells have been since October 2026, instead of one lake after another.
- No time limit for the step (owner's pick); a very slow DWD can still stretch a reload run.
- A failed lookup of one lake, a broken TLS record included (`ssl.SSLError` is an `OSError`), skips that lake; the other lakes and the run go on. The same holds for the bulk warnings query of the lakes' cells.

## Why

- The lookups added by decision 0130 ran one after another. When DWD answered slowly, the 18:00 CET reload runs waited about 10 min for 40 lakes: 25 Dec 2026 (DWD 170 requests in 688 s, run 21.1 min) and 26 Dec 2026 (141 requests in 601 s, run ended by a TLS error at 16.3 min). Before, these runs took 6-9 min. In parallel, the 05:00 CET run of 22 Dec 2026 sent 478 DWD requests within 174 s (run 4.2 min). Source: the Pi's journal and per-request traces, 20-26 Dec 2026.
- The lookups caught only httpx errors, so a raw TLS error from DWD's map server ended the whole run (26 Dec 2026, 10:00, 11:00 and 18:00 CET). The capture of 26 Dec showed these broken records arriving from DWD's side.

## Effect

- A reload run waits for the slowest of 8 lookups at a time instead of the sum of 40 (estimate: about an eighth of the wait).
- Up to 8 DWD map requests at once from this step, as in the clubs' lookups.
