# 0124. Weather map tile cells kept between runs

- Date: 2026-12-18
- Status: trial for two weeks, then review (owner, 19 Dec 2026 15:40 CET (14:40 UTC): "do a test run of a week or two and then review it ... if not wanted later on we would reverse only this"); built on the decision of the owner, Pi speed thread, 18 Dec 2026 18:07 CET (17:07 UTC): "implement the keeping of tile cells with safe-guards and checks that we notice and re-build it when needed or when anything changes")
- Where: `backend/rowfrog/sources/icon_d2_maps.py` (`CELLS_DIR`, `cells_of_tiles`, `cells_fingerprint`), `scripts/publish_static.py` (sets the folder with `--state`), `backend/tests/test_icon_d2_build.py`.

## Decision

The model cell under each pixel of each weather map tile ("tile cells") is kept between maps runs in `map_cells/<tile>.npz` next to the state file (Pi: `~/data/rowfrog/state/map_cells/`), one file per tile, and used again only when all of these hold:

1. **Same inputs:** the file's key matches. The key is a hash of the model's cell centres (the CLAT/CLON values of this run, every cell), the tile's place and size in pixels, and the source code that finds the cells (`_mercator`, `_pixels`, `tile_cells`, `icon_native.Grid`). Any change to one of them works the tile out again.
2. **Sound file:** it reads, has the tile's shape (130 x 150), the right type, and only cells that exist in the grid (or -1 outside the model).
3. **Check in every run:** about 1,000 of a tile's 19,500 pixels (the corners, the middle and a share that moves on with each run's hour) are looked up on this run's grid; one difference works the whole tile out again. Every pixel is checked once in 20 maps runs (about 2½ days). Owner asked (18 Dec 2026 18:43 CET) why not all pixels: checking all of them is the same work as working the cells out, so nothing would be saved; the key in 1. already covers every cell centre exactly.

Otherwise the tile is worked out as before and its file written over (atomically, through a `.tmp.npz` that replaces it). Files of tiles the run no longer uses (every maps run asks for the tiles around all clubs) and leftover `.tmp.npz` files are deleted, so the folder holds one file per tile in use. Each maps run logs `maps tile cells: N kept, M worked out (reasons: new, changed, unreadable, damaged, failed check), K old deleted`. To force a full rebuild, delete the folder.

## Why

The "maps parts" log line on the Pi (17-18 Dec 2026, 8 maps runs) showed tile cells at about 7 s each maps run, the same result every time, since DWD's grid and the tiles rarely change. Cloud measurement (not the Pi) on a full-size grid (542,040 cells, 30 tiles): 1.0-1.2 s CPU worked out, 0.11 s kept including the checks of 1,000 pixels per tile (0.04 s with 64). Expected on the Pi: about 7 s to well under 1 s per maps run (estimate; the maps parts line shows it). The CLAT/CLON download stays, because it is how a grid change is noticed. 45 tiles take about 3.5 MB on the card, written only when a tile is worked out.

## Backup

The folder is a cache: rebuilt by itself in the first maps run (about 7 s on the Pi) after it is lost, so it is left out of the Pi's nightly backup (owner, 18 Dec 2026), like `lake_grids/`, old and new files alike; any copies already in the backup can be deleted there.

## Trial and how to undo it

Two weeks on the Pi from the first maps run with this code, then a review (Pi speed thread). The review reads, from the Pi's journal and timing files: the `maps tile cells:` lines (how often tiles were kept, worked out and why; any `damaged`, `unreadable` or `failed check` is looked into), the `maps_tile_cells_s` time against the 8 runs of 17-18 Dec 2026 (about 7 s), and the size of `map_cells/`.

If it is not wanted, only this is undone: revert the commits of this change on `main` (one PR), then delete `~/data/rowfrog/state/map_cells/` on the Pi (the reverted code no longer reads or tidies it). The backup exclude for `state/map_cells` may stay; it matches nothing then. The side-by-side packing (decision 0123) is separate and stays.
