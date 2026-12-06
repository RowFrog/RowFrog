# 0099. Timing files start with `date, utc_offset` in lower case

- Date: 2026-12-06
- Status: accepted (owner, 6 Dec 2026, shared Pi and RowFrog plan, pick N2b: "lower case everywhere, RowFrog included (date, utc_offset)")
- Where: `backend/rowfrog/timing.py` (`_row`, `OLD_FIRST`, `_rename_first_columns`, `_matching`), `docs/handbook.md` (publisher timing logs).

## Decision

- Every timing file (`timing_YYYY-MM.csv`, `<job>_YYYY-MM.csv`) starts with `date, utc_offset`, not `Date, UTC_Offset`. Content, order and format of the two columns stay the same; all other column names were lower case already.
- A file of the current month whose header differs only in these two names gets its header line rewritten once, in place (write to a temporary file, then replace). No numbered `.2` file is started for it. Files of earlier months are left as they are.

## Why

The Pi monitors move all their columns to one lower-case style (pick N2 B), and RowFrog's timing files use the same two first columns by agreement, so the Pi's readers can take both projects' files the same way. Renaming in place keeps one file per month for the Pi tile and charts.

## Turned down

- Starting a new numbered file at the change, as for any other column change: one more file a month for a change that is spelling only.
- Rewriting older months: they are read by people and the Pi's readers, which accept both spellings during the change.
