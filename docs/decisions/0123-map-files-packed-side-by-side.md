# 0123. Weather map files packed side by side

- Date: 2026-12-18
- Status: decided (owner, Pi speed thread, 18 Dec 2026 16:27 CET (15:27 UTC), card "Build the 4-thread map packing PR?": "Build it")
- Where: `backend/rowfrog/sources/icon_d2_maps.py` (`pack_threads`, `_pack`), `backend/tests/test_icon_d2_build.py`.

## Decision

The ICON-D2 map files (405 in a full run: 45 tiles x 9 values) are packed and written on one thread per usable core (`os.process_cpu_count()`), instead of one after another.

## Why

The "maps parts" log line (#920) showed on the Pi, in 8 maps runs on 17-18 Dec 2026: download 12-15 s, grid 0.6 s, tile cells about 7 s, decode about 14 s (already in helper processes), combine about 7 s, pack 30-32 s, all of pack on the publishing process's main thread. zlib lets other threads run while it packs, so threads need no helper processes and no copies of the data. A test on 80 map-like files in the cloud (4 cores, not the Pi): 3.95 s one after another, 1.91 s on 2 threads, 1.02 s on 4, the bytes identical each time. Expected on the Pi: pack about 30 s down to about 8-10 s (an estimate; the "maps parts" line shows the real value).

## Turned down (for now)

- Keeping the tile cells between runs (about 7 s a maps run): offered to the owner as a separate step.
- Moving combine into the helpers (about 7 s): rain needs the step before, so it is more code for little gain.
