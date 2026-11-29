# 0079. Weather map files packed at zlib level 6

- Date: 2026-11-29
- Status: decided (owner, language and speed research thread, 29 Nov 2026 14:46 CET (13:46 UTC), card "Which zlib level for the weather map files?": "Level 6")
- Where: `backend/rowfrog/sources/icon_d2_maps.py` (`PACK_LEVEL`), `backend/tests/test_icon_d2_build.py`.

## Decision

The ICON-D2 map files (raw deflate, read by the app with Apple's zlib) are packed at level 6 instead of 9.

## Why

Measured on the 405 published files of the 09 UTC run on 29 Nov 2026 (45 tiles x 9 values, 75.4 MB): level 9 took 24.5 s CPU, level 6 7.8 s (-68 %), and the files grew to 76.0 MB (+0.8 %). Unpacked, every file is byte-identical at every level, so the app shows exactly the same maps.

## Turned down

- Level 4: 3.1 s, but +3.7 % size.
- Keeping level 9.
