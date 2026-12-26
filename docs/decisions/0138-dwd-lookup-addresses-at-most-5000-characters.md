# 0138. DWD warn cell lookups use addresses of at most 5,000 characters

- Date: 2026-12-26
- Status: accepted (owner, 26 Dec 2026, thread "Find the cause of DWD connection errors": a round number with a buffer, 5,000 "Agreed"; a failed lake is asked again in the next run, half-hourly, for now, with a review later)
- Where: `backend/rowfrog/sources/dwd_warnings.py` (`MAX_ADDRESS_CHARS`, `water_queries`, `shore_queries`, `fetch_lake_cells`).
- Extends: decision 0130 (lake warnings per part of the lake).

## Decision

- Every warn cell query of a lake (the water points, and each part's shore lines) is sent in addresses of at most 5,000 characters. A longer shore is split into consecutive pieces that share their end points, and the pieces go into as few queries as fit. The cells found are joined.
- A lake whose lookup failed stays due and is asked again in the next run, as before (no longer pause). To be reviewed after the passive capture of DWD's TLS errors has ended.

## Why

- DWD's map server answered 400 Bad Request ("Your browser sent an invalid request.", the front end's own page, in 0.6 s) to every lake whose longest address had 7,129 characters or more: Aussenalster and river-alster-hamburg (7,129), river-elstermuehlgraben-leipzig (7,343), river-grosse-isar-landshut (8,001), bodensee (8,338). The longest one that worked had 6,497 (river-main-wurzburg). Source: the Pi's journal 25-26 Dec, the kept lake cells, and one replay of the Aussenalster address on 26 Dec 2026.
- 5,000 is a round number with about a quarter of room below the longest address known to work.

## Effect

- 34 of the 309 German lakes have a query over 5,000 characters; they take 1-3 more queries when looked up (once per 90 days). Five lakes over 7,129 characters that had not been asked yet (river-rhein-ingelheim, the longest at 12,936, among them) now fit too.
- The Aussenalster is no longer asked again (and failing) in every half-hourly run.
