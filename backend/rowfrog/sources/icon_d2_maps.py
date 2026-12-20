"""Weather maps from DWD's ICON-D2 model: wind, gusts, temperature, feels
like, humidity, air pressure, visibility and rain, hour by hour for 48 hours.

DWD publishes every run of ICON-D2 (every 3 hours) as open data on its
native grid of about 2 km over Germany, Switzerland, Austria and their
neighbours (since 3 Dec 2026 only in DWD's new folders, see icon_native).
DWD removed visibility (VIS) from all ICON open data after 30 Nov 2026 (on the
Pi ICON-D2-RUC's stopped 8 Dec), so the visibility layer is estimated from the
run's 2 m humidity with the same formula as half of the club values' blend
(fog_blend.from_humidity, decision 0106), for all 48 hours. Each map
pixel takes the value of its nearest model cell. The publish job reads the
newest complete run once, cuts it into
map tiles around the clubs and writes each value as one small file the app
colours itself, so it can show any unit, read the value at the club and draw
the wind arrows:

    maps/index                    run, its folder, hours, tiles, and how to read the values
    maps/<run>/<tile>/<value>     raw deflate of uint8 [hour][row][column]

Each run's files have a folder of their own ("2026121209", the index's "folder"):
with one path for every run, a phone holding the last index read the next run's
files under the last run's hours (stale copies audit #6, 12 Dec 2026). The last
run's folder stays a run longer, for phones that read its index a moment ago.

Every hour for the first day, then every 3 hours to 48 hours, at about 4 km:
some 300 KB a value and tile. The wind's direction is kept only where the
app draws an arrow, every ARROW_STEP pixels.

Rows run north to south and are spaced evenly in web-mercator, so a tile
lies straight on Apple's map; columns are evenly spaced in longitude.
Value = offset + scale × byte; 255 means no value (outside the model).
No Open-Meteo calls are used.

Data: Deutscher Wetterdienst, CC BY 4.0 (credit "Deutscher Wetterdienst").
"""

from __future__ import annotations

import hashlib
import inspect
import json
import logging
import math
import os
import re
import shutil
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import numpy as np

from . import icon_native

MODEL = "icon-d2"
HOURS = 48
# The model's variables the maps need, and their names in DWD's folders.
SOURCES = {"u_10m": "U_10M", "v_10m": "V_10M", "vmax_10m": "VMAX_10M", "t_2m": "T_2M",
           "relhum_2m": "RELHUM_2M", "pmsl": "PMSL", "tot_prec": "TOT_PREC"}
# Map tiles: 6° × 4° (about 450 × 450 km), centred every 3° × 2°, so a club is
# always at least 1.5° and 1° from the edge of its tile.
TILE_LON, TILE_LAT = 6.0, 4.0
STEP_LON, STEP_LAT = 3.0, 2.0
ORIGIN_LON, ORIGIN_LAT = 0.0, 44.0
# Columns and rows per tile: about 4 km, twice the model's own spacing;
# the app draws them smoothed.
COLS, ROWS = 150, 130
# Hours from the run: each hour for a day, then every 3 hours.
STEPS = list(range(0, 25)) + list(range(27, HOURS + 1, 3))
# Wind arrows: one every ARROW_STEP pixels, the first at half a step.
ARROW_STEP = 5
PARALLEL = 8
MISSING = 255
# zlib level for the map files. 6 instead of 9 (owner, 29 Nov 2026): on a full run's
# 405 files 7.8 s instead of 24.5 s CPU, files 0.8 % bigger, unpacked bytes identical.
PACK_LEVEL = 6


def pack_threads() -> int:
    """How many threads pack the map files (decision 0123): one per usable core. zlib lets the
    other threads run while it packs, so this needs no helper processes; on the Pi the 405 files
    took about 30 s on one core (maps parts lines, 17-18 Dec 2026). The bytes are the same."""
    return os.process_cpu_count() or 1


@dataclass(frozen=True)
class Encoding:
    offset: float
    scale: float
    unit: str


# How each value is stored in a byte (0–254).
VALUES: dict[str, Encoding] = {
    "wind": Encoding(0, 0.2, "m/s"),  # 0–50.8 m/s
    "windDirection": Encoding(0, 1.5, "°"),  # where the wind comes from, 0–360
    "gust": Encoding(0, 0.2, "m/s"),
    "temperature": Encoding(-40, 0.4, "°C"),  # −40 to +61.6 °C
    "feelsLike": Encoding(-40, 0.4, "°C"),
    "humidity": Encoding(0, 0.5, "%"),
    "pressure": Encoding(940, 0.5, "hPa"),  # 940–1067 hPa
    "visibility": Encoding(0, 0.1, "km"),  # 0–25.4 km, more is shown as 25.4
    "rain": Encoding(0, 0.1, "mm/h"),  # 0–25.4 mm an hour, more is shown as 25.4
}

requests_made = 0


@dataclass(frozen=True)
class Tile:
    id: str
    west: float
    south: float

    @property
    def east(self) -> float:
        return self.west + TILE_LON

    @property
    def north(self) -> float:
        return self.south + TILE_LAT

    def as_json(self) -> dict:
        return {"id": self.id, "west": self.west, "east": self.east, "south": self.south, "north": self.north}


def tile_for(lat: float, lon: float) -> Tile:
    """The tile whose centre is nearest to a point."""
    i = round((lon - ORIGIN_LON - TILE_LON / 2) / STEP_LON)
    j = round((lat - ORIGIN_LAT - TILE_LAT / 2) / STEP_LAT)
    west = ORIGIN_LON + i * STEP_LON
    south = ORIGIN_LAT + j * STEP_LAT
    return Tile(f"{'e' if west >= 0 else 'w'}{abs(west):g}n{south:g}", west, south)


# The model's area (ICON-D2), roughly: tiles wholly outside it are not written.
DOMAIN_WEST, DOMAIN_EAST, DOMAIN_SOUTH, DOMAIN_NORTH = -3.9, 20.3, 43.2, 58.1


def tiles_around(points: list[tuple[float, float]]) -> list[Tile]:
    """Each point's tile and the eight around it, so a map as wide as an iPad's,
    or zoomed out, is filled to its edges (about 4.5° east and west of a club and
    3° north and south) instead of only the club's own tile."""
    tiles = set()
    for lat, lon in points:
        for dlat in (-STEP_LAT, 0, STEP_LAT):
            for dlon in (-STEP_LON, 0, STEP_LON):
                t = tile_for(lat + dlat, lon + dlon)
                if t.east > DOMAIN_WEST and t.west < DOMAIN_EAST and t.north > DOMAIN_SOUTH and t.south < DOMAIN_NORTH:
                    tiles.add(t)
    return sorted(tiles, key=lambda t: t.id)


# Run folders kept: this run's and the one before (an index is kept 30 minutes; runs come every 3 hours).
KEEP_RUNS = 2
_RUN_FOLDER = re.compile(r"\d{10}")


def run_folder(run: datetime) -> str:
    """The folder of a run's files under maps/: "2026121209"."""
    return run.astimezone(UTC).strftime("%Y%m%d%H")


def drop_old_runs(maps: Path, keep: int = KEEP_RUNS) -> list[str]:
    """Removes all but the newest `keep` run folders, and the tile folders of the layout before
    run folders. Returns the names removed (the publisher's deleted_files.txt then names their files)."""
    if not maps.is_dir():
        return []
    folders = sorted(f for f in maps.iterdir() if f.is_dir())
    runs = [f for f in folders if _RUN_FOLDER.fullmatch(f.name)]
    gone = [f for f in folders if f not in runs[-keep:]]
    for folder in gone:
        shutil.rmtree(folder, ignore_errors=True)
    return [f.name for f in gone]


def latest_run(client: httpx.Client, now: datetime) -> datetime | None:
    """The newest run whose last hour is there for every value."""
    for back in range(0, 13, 3):
        t = now - timedelta(hours=back)
        run = t.replace(hour=t.hour - t.hour % 3, minute=0, second=0, microsecond=0)
        if all(_head_ok(client, _url(run, var, HOURS)) for var in ("t_2m", "pmsl")):
            return run
    return None


def _url(run: datetime, var: str, step: int) -> str:
    return icon_native.url(MODEL, SOURCES.get(var, var.upper()), run, step)


def _head_ok(client: httpx.Client, url: str) -> bool:
    global requests_made
    requests_made += 1
    return icon_native.head_ok(client, url)


def _fetch(client: httpx.Client, url: str) -> bytes:
    global requests_made
    for attempt in range(3):
        requests_made += 1
        try:
            resp = client.get(url, timeout=120)
            resp.raise_for_status()
            return resp.content
        except httpx.HTTPError:
            if attempt == 2:
                raise
    raise RuntimeError("unreachable")


def _mercator(lat: float) -> float:
    return math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))


def _pixels(tile: Tile) -> tuple[np.ndarray, np.ndarray]:
    """Latitudes (rows, north to south, even in web-mercator) and longitudes (columns) of a tile's pixel centres."""
    top, bottom = _mercator(tile.north), _mercator(tile.south)
    ys = top + (np.arange(ROWS) + 0.5) / ROWS * (bottom - top)
    lats = np.degrees(2 * np.arctan(np.exp(ys)) - np.pi / 2)
    lons = tile.west + (np.arange(COLS) + 0.5) / COLS * TILE_LON
    return lats, lons


def tile_cells(grid: icon_native.Grid, tile: Tile) -> np.ndarray:
    """The model cell nearest to each of the tile's pixels [row, column]; -1 outside the model."""
    lats, lons = _pixels(tile)
    return grid.nearest_many(lats[:, None], lons[None, :]).astype(np.int32)


# Tile cells kept between runs (decision 0124): with --state the publisher sets this to
# `map_cells/` next to the state file. None (tests, one-off runs): worked out every run.
CELLS_DIR: Path | None = None
# Pixels per tile whose kept cell is looked up again on the run's grid in every run: the four
# corners and the middle, plus a share of the rest that moves on each run (by the run's hour), so
# every pixel of a tile is checked once in PIXELS / CHECK_PIXELS runs (20 maps runs, about 2½ days).
# Checking all pixels every run would cost as much as working the cells out. One wrong pixel
# works the whole tile out again.
CHECK_PIXELS = 1000


def cells_fingerprint(grid: icon_native.Grid) -> str:
    """Changes when the model's cell centres, the tiles' size in pixels or the code that finds the
    cells change; one tile's key adds the tile itself (tile_key)."""
    h = hashlib.sha256()
    for code in (_mercator, _pixels, tile_cells, icon_native.Grid, icon_native._key):
        h.update(inspect.getsource(code).encode())
    h.update(json.dumps([COLS, ROWS, TILE_LON, TILE_LAT, str(grid.lat.dtype), grid.lat.shape]).encode())
    h.update(np.ascontiguousarray(grid.lat).tobytes())
    h.update(np.ascontiguousarray(grid.lon).tobytes())
    return h.hexdigest()


def tile_key(fingerprint: str, tile: Tile) -> str:
    return hashlib.sha256(json.dumps([fingerprint, tile.as_json()]).encode()).hexdigest()


def check_pixels(turn: int) -> np.ndarray:
    """Flat indexes (row * COLS + column) of the pixels checked in run number `turn`: the corners,
    the middle and the turn's share of all pixels in a fixed shuffled order."""
    pixels = ROWS * COLS
    order = np.random.default_rng(0).permutation(pixels)
    shares = -(-pixels // CHECK_PIXELS)
    share = order[(turn % shares) * CHECK_PIXELS:(turn % shares + 1) * CHECK_PIXELS]
    fixed = [0, COLS - 1, (ROWS - 1) * COLS, pixels - 1, (ROWS // 2) * COLS + COLS // 2]
    return np.unique(np.concatenate([fixed, share]))


def _kept_cells(tile: Tile, key: str, grid: icon_native.Grid, turn: int) -> tuple[np.ndarray | None, str]:
    """The tile's kept cells and "", or None and why they can't be used."""
    path = CELLS_DIR / f"{tile.id}.npz"
    try:
        with np.load(path, allow_pickle=False) as f:
            kept_key, cells = str(f["key"]), f["cells"]
    except FileNotFoundError:
        return None, "new"
    except Exception as e:  # a broken or old file: work the tile out again
        logging.getLogger(__name__).warning("kept map cells %s unreadable: %r", tile.id, e)
        return None, "unreadable"
    if kept_key != key:
        return None, "changed"
    if cells.shape != (ROWS, COLS) or cells.dtype != np.int32 or cells.min() < -1 or cells.max() >= grid.size:
        return None, "damaged"
    rows, cols = np.divmod(check_pixels(turn), COLS)
    lats, lons = _pixels(tile)
    if not np.array_equal(cells[rows, cols], grid.nearest_many(lats[rows], lons[cols])):
        return None, "failed check"
    return cells, ""


def _keep_cells(tile: Tile, key: str, cells: np.ndarray) -> None:
    try:
        CELLS_DIR.mkdir(parents=True, exist_ok=True)
        path = CELLS_DIR / f"{tile.id}.npz"
        tmp = CELLS_DIR / f"{tile.id}.tmp.npz"
        np.savez(tmp, key=np.array(key), cells=cells)
        tmp.replace(path)
    except OSError as e:  # a full disk must not stop the maps
        logging.getLogger(__name__).warning("could not keep map cells %s: %r", tile.id, e)


def cells_of_tiles(grid: icon_native.Grid, tiles: list[Tile], turn: int = 0) -> tuple[dict[str, np.ndarray], str]:
    """Each tile's cells, kept from an earlier run when the grid, the tile and the code are the
    same and the check of this turn's pixels agrees, else worked out and written over the old
    file. Files of tiles this run does not use any more are deleted. With the line for the log:
    how many were kept, why the others were worked out, and how many old files were deleted."""
    if CELLS_DIR is None:
        return {tile.id: tile_cells(grid, tile) for tile in tiles}, ""
    fingerprint = cells_fingerprint(grid)
    cells: dict[str, np.ndarray] = {}
    why: dict[str, int] = {}
    for tile in tiles:
        key = tile_key(fingerprint, tile)
        kept, reason = _kept_cells(tile, key, grid, turn)
        if kept is None:
            kept = tile_cells(grid, tile)
            _keep_cells(tile, key, kept)
            why[reason] = why.get(reason, 0) + 1
        cells[tile.id] = kept
    dropped = _drop_other_cells({tile.id for tile in tiles})
    built = sum(why.values())
    reasons = f" ({', '.join(f'{n} {r}' for r, n in why.items())})" if why else ""
    gone = f", {dropped} old deleted" if dropped else ""
    return cells, f"  maps tile cells: {len(tiles) - built} kept, {built} worked out{reasons}{gone}"


def _drop_other_cells(used: set[str]) -> int:
    """Deletes the kept cells of tiles not in this run (no club near them any more) and leftover
    half-written files; every maps run asks for the tiles around all clubs."""
    dropped = 0
    for path in CELLS_DIR.glob("*.npz") if CELLS_DIR.is_dir() else []:
        name = path.name.removesuffix(".npz")
        if name.endswith(".tmp") or name not in used:
            try:
                path.unlink()
                dropped += 1
            except OSError as e:
                logging.getLogger(__name__).warning("could not delete old map cells %s: %r", path.name, e)
    return dropped


def _cut(values: np.ndarray, cells: np.ndarray) -> np.ndarray:
    out = values[np.maximum(cells, 0)].astype(np.float32)
    out[cells < 0] = np.nan
    return out


def _encode(values: np.ndarray, enc: Encoding) -> np.ndarray:
    scaled = np.rint((values - enc.offset) / enc.scale)
    out = np.clip(scaled, 0, 254)
    out[np.isnan(values)] = MISSING
    return out.astype(np.uint8)


def feels_like(t_c: np.ndarray, rh: np.ndarray, wind: np.ndarray) -> np.ndarray:
    """Open-Meteo's feels-like formula as the forecasts use it (open_meteo.apparent_temperature),
    without the sunshine term: the maps download no sunshine fields (decision 0129)."""
    wind_2m = wind * 0.75
    vapour = rh / 100 * 6.105 * np.exp(17.27 * t_c / (237.7 + t_c))
    return t_c + 0.348 * vapour - 0.70 * wind_2m - 4.25


def visibility_from_humidity(rh: np.ndarray) -> np.ndarray:
    """Metres from 2 m relative humidity (%), fog_blend.from_humidity for whole fields; nan stays nan."""
    r = np.clip(rh, 30.0, 100.0)
    return np.clip((-0.0177 * r * r + 1.462 * r + 30.8) * 1000, 0.0, 60000.0)


def rain_rate(total: np.ndarray, before: np.ndarray | None, hours: int) -> np.ndarray:
    """Rain an hour since the step before, from the model's total since the run
    began (mm). Every 3 hours later on, so an average of those hours."""
    if before is None or hours <= 0:
        return np.zeros_like(total)
    return np.maximum(total - before, 0) / hours


# The fewest steps for which the steps are decoded in helper processes. Below it one process is
# faster (Pi run study 5, 6 Dec 2026, 8 cores: 5 steps 5.8 s alone vs 7.6 s with 4 helpers;
# 10 steps 11.4 s alone vs 7.9 s with 7; decision 0099).
MAP_POOL_FROM = 10


def _step_cuts(job: tuple[dict[str, bytes], dict[str, np.ndarray]]) -> dict[str, dict[str, np.ndarray]]:
    """One step's values decoded and cut out for every tile: tile id -> value name -> array.
    A value without a file is all nan."""
    data, cells = job
    fields = {var: icon_native.values(blob) for var, blob in data.items()}
    out = {}
    for tile_id, tile_cells_ in cells.items():
        out[tile_id] = {var: _cut(field, tile_cells_) for var, field in fields.items()}
        for var in SOURCES:
            if var not in out[tile_id]:
                out[tile_id][var] = np.full(tile_cells_.shape, np.nan, dtype=np.float32)
    return out


def _cuts_of_steps(jobs: list, steps: list[int] | None = None) -> list:
    """_step_cuts of every step, in order; in helper processes (helper_plan: one per core, none on
    2 cores or fewer, or by the work expected; MAP_WORKERS=1 decodes them here), else (or if they
    fail) here. Each step's decode time goes to the timing logs ("map steps")."""
    import functools

    from .. import helper_plan, timing

    workers = helper_plan.count("map steps", len(jobs), MAP_POOL_FROM, "MAP_WORKERS")
    timed = functools.partial(timing.timed, _step_cuts)
    results = None
    if workers > 1 and len(jobs) >= MAP_POOL_FROM:
        import multiprocessing
        from concurrent.futures import ProcessPoolExecutor

        try:
            with ProcessPoolExecutor(workers, mp_context=multiprocessing.get_context("spawn")) as pool:
                pairs = list(pool.map(functools.partial(helper_plan.in_helper, timed), jobs))
            results = [r for r, _ in pairs]
            helper_plan.measured("map steps", [cpu for _, _, cpu in results], [s for _, s in pairs if s is not None])
        except Exception:  # a worker died or could not start: one after another, as before
            results = None
    if results is None:
        results = [timed(job) for job in jobs]
    for n, (_, seconds, cpu) in enumerate(results):
        timing.item("map steps", str(steps[n] if steps else n), seconds, cpu)
    return [cuts for cuts, _, _ in results]


# The map step's parts, measured in each maps run (owner, 9 Dec 2026: before any of the work moves
# off the publishing process's main thread, see which part costs what). Wall seconds; "cpu" is
# this thread's own CPU, so the helpers' decoding is not in it.
PARTS = ("download", "grid", "tile cells", "decode", "combine", "pack")


class _Parts:
    def __init__(self) -> None:
        self.seconds: dict[str, tuple[float, float]] = {}
        self._at = (time.monotonic(), time.thread_time())

    def done(self, name: str) -> None:
        now = (time.monotonic(), time.thread_time())
        wall, cpu = self.seconds.get(name, (0.0, 0.0))
        self.seconds[name] = (wall + now[0] - self._at[0], cpu + now[1] - self._at[1])
        self._at = now

    def report(self) -> str:
        from .. import timing

        for name, (wall, cpu) in self.seconds.items():
            col = name.replace(" ", "_")
            timing.value(f"maps_{col}_s", wall)
            timing.value(f"maps_{col}_cpu_s", cpu)
        parts = ", ".join(f"{n} {w:.1f} s (cpu {c:.1f})" for n, (w, c) in self.seconds.items())
        return f"  maps parts: {parts}"


def _pack(file: tuple[Path, list[np.ndarray]]) -> None:
    """One map file: its layers packed as raw deflate (as Apple's .zlib reads it) and written."""
    path, layers = file
    packer = zlib.compressobj(PACK_LEVEL, zlib.DEFLATED, -15)
    path.write_bytes(packer.compress(np.stack(layers).tobytes()) + packer.flush())


def to_timing() -> None:
    """0 for the parts of a run without maps, so every run's CSV row has the same columns."""
    from .. import timing

    if timing.TIMING is not None:
        for name in PARTS:
            col = name.replace(" ", "_")
            timing.TIMING.values.setdefault(f"maps_{col}_s", 0.0)
            timing.TIMING.values.setdefault(f"maps_{col}_cpu_s", 0.0)


def build(out: Path, points: list[tuple[float, float]], now: datetime | None = None,
          last_run: datetime | None = None) -> datetime | None:
    """Writes the maps of the newest run for the tiles around `points`.
    Returns the run written, or None when there is nothing newer than `last_run`."""
    now = now or datetime.now(UTC)
    parts = _Parts()
    tiles = tiles_around(points)
    with httpx.Client(headers={"User-Agent": "RowFrog/0.1 (+https://github.com/RowFrog/RowFrog)"},
                      follow_redirects=True) as client:
        run = latest_run(client, now)
        if run is None or (last_run is not None and run <= last_run):
            return None
        steps = STEPS
        urls = [(var, step, _url(run, var, step)) for var in SOURCES for step in steps]
        urls += [(name, -1, icon_native.url(MODEL, name, run, 0)) for name in ("CLAT", "CLON")]
        with ThreadPoolExecutor(PARALLEL) as pool:
            raw = list(pool.map(lambda u: (u[0], u[1], _fetch(client, u[2])), urls))
    parts.done("download")
    centres = {var: data for var, step, data in raw if step == -1}
    raw = [r for r in raw if r[1] != -1]
    grid = icon_native.Grid(icon_native.values(centres["CLAT"]), icon_native.values(centres["CLON"]))
    parts.done("grid")
    cells, cells_line = cells_of_tiles(grid, tiles, int(run.timestamp()) // 3600)
    parts.done("tile cells")
    if cells_line:
        print(cells_line)
    del grid, centres

    # Each step is decoded and cut into tiles in one of MAP_WORKERS processes (the decoding is
    # most of the work, about 3.5 minutes on one Raspberry Pi core); only the tiles come back.
    by_step: dict[int, dict[str, bytes]] = {}
    for var, step, data in raw:
        by_step.setdefault(step, {})[var] = data
    del raw
    jobs = [(by_step.pop(step), cells) for step in steps]
    cut: dict[str, dict[str, list[np.ndarray]]] = {t.id: {v: [] for v in VALUES} for t in tiles}
    totals: dict[str, np.ndarray] = {}  # tile -> rain since the run began, at the step before
    last_step = 0
    step_cuts = _cuts_of_steps(jobs, list(steps))
    parts.done("decode")
    for step, tile_cuts in zip(steps, step_cuts, strict=True):
        for tile in tiles:
            c = tile_cuts[tile.id]
            u, v = c["u_10m"], c["v_10m"]
            speed = np.hypot(u, v)
            t_c = c["t_2m"] - 273.15
            rh = np.clip(c["relhum_2m"], 0, 100)
            # The first hour has no gusts yet (they are the strongest of the past hour).
            gust = c["vmax_10m"] if step > 0 else speed
            values = {
                "wind": speed,
                # Where the wind comes from, clockwise from north.
                "windDirection": np.degrees(np.arctan2(-u, -v)) % 360,
                "gust": np.maximum(gust, speed),
                "temperature": t_c,
                "feelsLike": feels_like(t_c, rh, speed),
                "humidity": rh,
                "pressure": c["pmsl"] / 100,
                "visibility": np.minimum(visibility_from_humidity(rh) / 1000, 25.4),
                "rain": np.minimum(rain_rate(total := c["tot_prec"], totals.get(tile.id), step - last_step), 25.4),
            }
            totals[tile.id] = total
            for name, data in values.items():
                if name == "windDirection":
                    half = ARROW_STEP // 2
                    data = data[half::ARROW_STEP, half::ARROW_STEP]
                cut[tile.id][name].append(_encode(data, VALUES[name]))
        last_step = step
    del step_cuts
    parts.done("combine")

    files = []
    for tile in tiles:
        folder = out / "maps" / run_folder(run) / tile.id
        folder.mkdir(parents=True, exist_ok=True)
        files += [(folder / name, layers) for name, layers in cut[tile.id].items()]
    with ThreadPoolExecutor(pack_threads()) as pool:
        list(pool.map(_pack, files))
    meta = {
        "run": run.isoformat().replace("+00:00", "Z"),
        "folder": run_folder(run),
        "hours": [(run + timedelta(hours=s)).isoformat().replace("+00:00", "Z") for s in steps],
        "columns": COLS,
        "rows": ROWS,
        "arrowStep": ARROW_STEP,
        "tiles": [t.as_json() for t in tiles],
        "values": {name: {"offset": e.offset, "scale": e.scale, "unit": e.unit} for name, e in VALUES.items()},
        "credit": "Deutscher Wetterdienst (DWD), ICON-D2 and ICON-D2-RUC, CC BY 4.0",
    }
    (out / "maps").mkdir(parents=True, exist_ok=True)
    (out / "maps" / "index").write_text(json.dumps(meta, separators=(",", ":")))
    drop_old_runs(out / "maps")
    parts.done("pack")
    print(parts.report())
    return run


