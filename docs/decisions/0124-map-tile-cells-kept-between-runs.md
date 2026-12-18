# 0124. Weather map tile cells kept between runs

- Date: 2026-12-18
- Status: decided (owner, Pi speed thread, 18 Dec 2026 18:07 CET (17:07 UTC): "implement the keeping of tile cells with safe-guards and checks that we notice and re-build it when needed or when anything changes")
- Where: `backend/rowfrog/sources/icon_d2_maps.py` (`CELLS_DIR`, `cells_of_tiles`, `cells_fingerprint`), `scripts/publish_static.py` (sets the folder with `--state`), `backend/tests/test_icon_d2_build.py`.

## Decision

The model cell under each pixel of each weather map tile ("tile cells") is kept between maps runs in `map_cells/<tile>.npz` next to the state file (Pi: `~/data/rowfrog/state/map_cells/`), one file per tile, and used again only when all of these hold:

1. **Same inputs:** the file's key matches. The key is a hash of the model's cell centres (the CLAT/CLON values of this run, every cell), the tile's place and size in pixels, and the source code that finds the cells (`_mercator`, `_pixels`, `tile_cells`, `icon_native.Grid`). Any change to one of them works the tile out again.
2. **Sound file:** it reads, has the tile's shape (130 x 150), the right type, and only cells that exist in the grid (or -1 outside the model).
3. **Check in every run:** 64 pixels of every tile (the corners, the middle and a fixed spread) are looked up on this run's grid; one difference works the whole tile out again.

Otherwise the tile is worked out as before and the file written again (atomically). Each maps run logs `maps tile cells: N kept, M worked out (reasons: new, changed, unreadable, damaged, failed check)`. To force a full rebuild, delete the folder.

## Why

The "maps parts" log line on the Pi (17-18 Dec 2026, 8 maps runs) showed tile cells at about 7 s each maps run, the same result every time, since DWD's grid and the tiles rarely change. Cloud measurement (not the Pi) on a full-size grid (542,040 cells, 30 tiles): 1.18 s CPU worked out, 0.04 s kept including the checks. Expected on the Pi: about 7 s to well under 1 s per maps run (estimate; the maps parts line shows it). The CLAT/CLON download stays, because it is how a grid change is noticed. 45 tiles take about 3.5 MB on the card, written only when a tile is worked out.

## Backup

The folder is a cache: rebuilt by itself in the first maps run (about 7 s on the Pi) after it is lost, so it need not be in the Pi's nightly backup (owner, 18 Dec 2026), like `lake_grids/`.
