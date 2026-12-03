"""Visibility (fog) straight from DWD's open model data.

Open-Meteo moved DWD's ICON models to their native grids on 30 Nov 2026 and
has had no visibility for them since ("Visibility is no longer available
following DWD's feed migration", open-meteo.com/en/docs/dwd-api). Its
icon_seamless kept serving the ICON-EU run of 30 Nov 12 UTC, which ran out on
5 Dec 12 UTC. DWD itself still publishes the field (owner's pick A, decision
0087):

- ICON-D2, about 2 km, every 3 hours, 0 to 48 hours (`vis`);
- ICON-EU, about 7 km, every 6 hours, hourly to 78 hours (`VIS`), for the hours
  after ICON-D2's last one and places outside it.

Both come on a regular latitude-longitude grid. The publish job asks DWD for
the newest complete run of each once per process, the first time weather is
loaded (`fill`), and reads each point's nearest grid value. No Open-Meteo
calls; about 50 + 20 DWD downloads (some 75 MB) per load.

Kept between runs (3 Dec 2026): a new ICON-D2 run comes every 3 hours and a new
ICON-EU run every 6, but the publish job runs every 30 minutes. So the values of
the grid points the runs read are kept in KEPT_FILE (next to the state), with
the model run they come from. A run then only checks with a HEAD request whether
a newer model run is out, and loads (and decodes) the files again only then, or
when it needs a grid point that is not kept yet (a new club or lake). The values
are the same as a fresh load's: same model run, same nearest grid point. The
files are decoded on VIS_WORKERS processes (default: as many as MAP_WORKERS).

Data: Deutscher Wetterdienst, CC BY 4.0 (credit "Deutscher Wetterdienst").
"""

from __future__ import annotations

import gzip
import os
import pickle
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import numpy as np

from . import icon_d2_maps

D2_BASE = "https://opendata.dwd.de/weather/nwp/icon-d2/grib/"
EU_BASE = "https://opendata.dwd.de/weather/nwp/icon-eu/grib/"
D2_HOURS = 48
# ICON-EU's 00, 06, 12 and 18 UTC runs are hourly to here (then 3-hourly to 120 h).
EU_HOURS = 78
# Only the part of ICON-EU around the clubs is kept: Germany, Switzerland, Austria and neighbours.
EU_CROP = (43.0, 57.0, 2.0, 20.0)  # south, north, west, east
PARALLEL = 8
# Stored in whole metres; more than this is clear anyway (the light's limits are 500 and 1000 m).
CAP_M = 60000

requests_made = 0
# Where the values of the grid points used are kept between runs (set by the publish job); None: not kept.
KEPT_FILE: Path | None = None


@dataclass
class Run:
    """One model run's visibility: hour -> metres (uint16) on a regular grid, rows south to north."""

    model: str
    run: datetime
    lat0: float
    lon0: float
    dlat: float
    dlon: float
    steps: dict[datetime, np.ndarray]
    used: set[tuple[int, int]] = field(default_factory=set)  # grid points read (kept for the next runs)

    def cell(self, lat: float, lon: float) -> tuple[int, int]:
        return round((lat - self.lat0) / self.dlat), round((lon - self.lon0) / self.dlon)

    def at(self, lat: float, lon: float, when: datetime) -> float | None:
        grid = self.steps.get(when)
        if grid is None:
            return None
        row, col = self.cell(lat, lon)
        if not (0 <= row < grid.shape[0] and 0 <= col < grid.shape[1]):
            return None
        self.used.add((row, col))
        value = int(grid[row, col])
        return None if value == 0 else float(value)  # 0 is "no value" (outside the model)

    def same_grid(self, other: "Run | Kept") -> bool:
        return all(abs(a - b) < 1e-9 for a, b in zip((self.lat0, self.lon0, self.dlat, self.dlon),
                                                       (other.lat0, other.lon0, other.dlat, other.dlon)))


class NotKept(Exception):
    """A grid point whose values were not kept: the model run's files are loaded again."""


@dataclass
class Kept:
    """One model run's values at the grid points earlier runs read: (row, col) -> metres per hour in `times`."""

    model: str
    run: datetime
    lat0: float
    lon0: float
    dlat: float
    dlon: float
    times: tuple[datetime, ...]
    cells: dict[tuple[int, int], np.ndarray]
    shape: tuple[int, int]

    def __post_init__(self) -> None:
        self.index = {t: i for i, t in enumerate(self.times)}

    def at(self, lat: float, lon: float, when: datetime) -> float | None:
        i = self.index.get(when)
        if i is None:
            return None
        row = round((lat - self.lat0) / self.dlat)
        col = round((lon - self.lon0) / self.dlon)
        if not (0 <= row < self.shape[0] and 0 <= col < self.shape[1]):
            return None
        values = self.cells.get((row, col))
        if values is None:
            raise NotKept(self.model)
        value = int(values[i])
        return None if value == 0 else float(value)


def kept_from(run: Run, earlier: "Kept | None") -> Kept:
    """`run`'s values at the grid points it read, plus those an earlier kept run of the same grid had."""
    times = tuple(sorted(run.steps))
    cells = set(run.used)
    if earlier is not None and run.same_grid(earlier):
        cells |= set(earlier.cells)
    shape = next(iter(run.steps.values())).shape if run.steps else (0, 0)
    stack = np.stack([run.steps[t] for t in times]) if times else np.zeros((0, *shape), np.uint16)
    keep = {c: stack[:, c[0], c[1]].copy() for c in sorted(cells) if 0 <= c[0] < shape[0] and 0 <= c[1] < shape[1]}
    return Kept(run.model, run.run, run.lat0, run.lon0, run.dlat, run.dlon, times, keep, shape)


def read_kept(path: Path | None) -> dict[str, Kept]:
    """The kept model runs by model name; empty when there is no (readable) file."""
    if path is None:
        return {}
    try:
        with gzip.open(path, "rb") as f:
            data = pickle.load(f)
        if data.get("version") != 1:
            return {}
        return {k.model: k for k in data["runs"]}
    except Exception:  # missing, half written or from older code: load from DWD
        return {}


def write_kept(path: Path, kept: list[Kept]) -> None:
    tmp = path.with_name(path.name + ".tmp")
    with gzip.open(tmp, "wb", compresslevel=6) as f:
        pickle.dump({"version": 1, "runs": kept}, f, protocol=pickle.HIGHEST_PROTOCOL)
    os.replace(tmp, path)


def _d2_url(run: datetime, step: int) -> str:
    return (f"{D2_BASE}{run:%H}/vis/icon-d2_germany_regular-lat-lon_single-level_"
            f"{run:%Y%m%d%H}_{step:03d}_2d_vis.grib2.bz2")


def _eu_url(run: datetime, step: int) -> str:
    return (f"{EU_BASE}{run:%H}/vis/icon-eu_europe_regular-lat-lon_single-level_"
            f"{run:%Y%m%d%H}_{step:03d}_VIS.grib2.bz2")


def _head(client: httpx.Client, url: str) -> bool:
    global requests_made
    requests_made += 1
    try:
        return client.head(url, timeout=30).status_code == 200
    except httpx.HTTPError:
        return False


def _newest(client: httpx.Client, now: datetime, every: int, url, last_step: int) -> datetime | None:
    """The newest run (every `every` hours) whose `last_step` is published."""
    t = now.astimezone(timezone.utc)
    start = t.replace(hour=t.hour - t.hour % every, minute=0, second=0, microsecond=0)
    for back in range(5):
        run = start - timedelta(hours=every * back)
        if _head(client, url(run, last_step)):
            return run
    return None


def _to_metres(values: np.ndarray) -> np.ndarray:
    out = np.nan_to_num(np.clip(np.rint(values), 1, CAP_M), nan=0)
    return out.astype(np.uint16)


def _decoded(job: tuple[bytes, tuple[float, float, float, float] | None]) -> tuple[float, float, float, float, np.ndarray]:
    """One file decoded, cut to `crop` and in metres: (lat0, lon0, dlat, dlon, values). Runs in a helper."""
    data, crop = job
    grid = icon_d2_maps._decode(data)
    values = grid.values
    lat0, lon0 = grid.lat0, grid.lon0
    if crop:
        south, north, west, east = crop
        r0, r1 = max(0, int((south - lat0) / grid.dlat)), int((north - lat0) / grid.dlat) + 1
        c0, c1 = max(0, int((west - lon0) / grid.dlon)), int((east - lon0) / grid.dlon) + 1
        values = values[r0:r1, c0:c1]
        lat0, lon0 = lat0 + r0 * grid.dlat, lon0 + c0 * grid.dlon
    return lat0, lon0, grid.dlat, grid.dlon, _to_metres(values)


def _workers() -> int:
    try:
        return max(1, int(os.environ["VIS_WORKERS"]))
    except (KeyError, ValueError):
        return icon_d2_maps._workers()


def _decode_all(jobs: list) -> list:
    """`_decoded` of every job, in order; on `_workers()` processes, else (or if they fail) here."""
    workers = _workers()
    if workers > 1 and len(jobs) > 1:
        import multiprocessing
        from concurrent.futures import ProcessPoolExecutor

        try:
            with ProcessPoolExecutor(min(workers, len(jobs)), mp_context=multiprocessing.get_context("spawn")) as pool:
                return list(pool.map(_decoded, jobs))
        except Exception:  # a helper died or could not start: one after another, here
            pass
    return [_decoded(job) for job in jobs]


def _load(client: httpx.Client, model: str, run: datetime, steps: list[int], url,
          crop: tuple[float, float, float, float] | None = None) -> Run | None:
    global requests_made

    def get(step: int) -> tuple[int, bytes]:
        global requests_made
        requests_made += 1
        resp = client.get(url(run, step), timeout=120)
        resp.raise_for_status()
        return step, resp.content

    with ThreadPoolExecutor(PARALLEL) as pool:
        files = list(pool.map(get, steps))
    out: Run | None = None
    for (step, _), (lat0, lon0, dlat, dlon, values) in zip(files, _decode_all([(data, crop) for _, data in files])):
        if out is None:
            out = Run(model, run, lat0, lon0, dlat, dlon, {})
        out.steps[run + timedelta(hours=step)] = values
    return out


class Visibility:
    """ICON-D2 where it has the hour and the place, else ICON-EU, else nothing.
    A kept run (`Kept`) that lacks a grid point is loaded again with `reload(model)`."""

    def __init__(self, runs: list[Run | Kept], reload=None, kept: dict[str, Kept] | None = None):
        self.runs = runs
        self.reload = reload
        self.kept = kept or {}  # what the kept file had (its grid points are kept on)

    def at(self, lat: float, lon: float, when: datetime) -> float | None:
        for i, run in enumerate(self.runs):
            try:
                value = run.at(lat, lon, when)
            except NotKept:
                fresh = self.reload(run.model) if self.reload else None
                if fresh is None:
                    continue
                self.runs[i] = fresh
                value = fresh.at(lat, lon, when)
            if value is not None:
                return value
        return None

    def describe(self) -> str:
        if not self.runs:
            return "none"
        return ", ".join(f"{r.model} {r.run:%Y-%m-%d %H} UTC ({len(r.times) if isinstance(r, Kept) else len(r.steps)} hours"
                         f"{', kept' if isinstance(r, Kept) else ''})" for r in self.runs)

    def to_keep(self) -> list[Kept] | None:
        """The runs to keep for the next run; None when nothing changed (all were kept already)."""
        if all(isinstance(r, Kept) for r in self.runs) and {r.model for r in self.runs} == set(self.kept):
            return None
        return [r if isinstance(r, Kept) else kept_from(r, self.kept.get(r.model)) for r in self.runs]


def load(now: datetime, hours_ahead: int, client: httpx.Client | None = None,
         kept: dict[str, Kept] | None = None) -> Visibility:
    """The newest ICON-D2 and ICON-EU runs' visibility for the next `hours_ahead` hours.
    A run in `kept` is used as it is when it is the newest and has every hour needed."""
    kept = kept or {}
    own = client is None
    client = client or httpx.Client(follow_redirects=True)
    plans: dict[str, tuple] = {}

    def reload(model: str) -> Run | None:
        run, steps, url, crop = plans[model]
        with httpx.Client(follow_redirects=True) as again:
            return _load(again, model, run, steps, url, crop)

    try:
        runs: list[Run | Kept] = []
        d2_run = _newest(client, now, 3, _d2_url, D2_HOURS)
        d2_end = None
        if d2_run:
            plans["ICON-D2"] = (d2_run, list(range(D2_HOURS + 1)), _d2_url, None)
            k = kept.get("ICON-D2")
            d2 = k if k and k.run == d2_run and len(k.times) == D2_HOURS + 1 else _load(client, "ICON-D2", *plans["ICON-D2"])
            if d2:
                runs.append(d2)
                d2_end = d2_run + timedelta(hours=D2_HOURS)
        eu_run = _newest(client, now, 6, _eu_url, EU_HOURS)
        if eu_run:
            # Where ICON-D2 has the hour, ICON-EU is needed only outside its area; the
            # clubs lie inside it, so ICON-EU is loaded for the hours after it, to its
            # last hourly step: then the kept run still has every hour the later runs
            # ask for (their `now + hours_ahead` moves on, the run's last step does not).
            first = d2_end if d2_end else now - timedelta(hours=1)
            steps = [s for s in range(EU_HOURS + 1) if first < eu_run + timedelta(hours=s)]
            if steps:
                plans["ICON-EU"] = (eu_run, steps, _eu_url, EU_CROP)
                k = kept.get("ICON-EU")
                needed = {eu_run + timedelta(hours=s) for s in steps}
                eu = k if k and k.run == eu_run and needed <= set(k.times) else _load(client, "ICON-EU", *plans["ICON-EU"])
                if eu:
                    runs.append(eu)
        return Visibility(runs, reload, kept)
    finally:
        if own:
            client.close()


_loaded: Visibility | None = None
_failed = False


def get(now: datetime, hours_ahead: int) -> Visibility | None:
    """`load` once per process; None (and no second try) when DWD could not be reached.
    RW_DWD_VISIBILITY=off leaves visibility empty without asking DWD (the tests)."""
    global _loaded, _failed
    if os.environ.get("RW_DWD_VISIBILITY") == "off":
        return None
    if _loaded is None and not _failed:
        try:
            _loaded = load(now, hours_ahead, kept=read_kept(KEPT_FILE))
            print(f"  visibility from DWD: {_loaded.describe()}, {requests_made} DWD requests")
        except Exception as e:  # visibility must never stop the forecasts
            _failed = True
            print(f"  visibility from DWD failed: {type(e).__name__}: {e}")
    return _loaded


def save() -> None:
    """Keeps this run's values for the next runs (KEPT_FILE), when anything was loaded from DWD.
    Never stops the job."""
    if KEPT_FILE is None or _loaded is None:
        return
    try:
        runs = _loaded.to_keep()
        if runs is not None:
            write_kept(KEPT_FILE, runs)
    except Exception as e:
        print(f"  visibility from DWD: not kept ({type(e).__name__}: {e})")


def fill(points: list[tuple[float, float]], forecasts: list[list | None], vis: Visibility | None) -> list[list | None]:
    """Each point's hours with DWD's visibility; None where DWD has none for that hour."""
    out: list[list | None] = []
    for (lat, lon), hours in zip(points, forecasts):
        if hours is None:
            out.append(None)
            continue
        out.append([replace(h, visibility_m=vis.at(lat, lon, h.time) if vis else None) for h in hours])
    return out
