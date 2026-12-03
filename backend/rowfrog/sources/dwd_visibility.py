"""Visibility (fog) straight from DWD's open model data: ICON-D2-RUC.

Open-Meteo moved DWD's ICON models to their native grids on 30 Nov 2026 and
has had no visibility for them since ("Visibility is no longer available
following DWD's feed migration", open-meteo.com/en/docs/dwd-api). Decision
0087 (owner's pick A) read it from DWD's own ICON-D2 and ICON-EU files instead.

On 3 Dec 2026 DWD stopped filling its old folders (weather/nwp/icon-d2/grib/,
icon-eu/grib/): the last runs there are ICON-D2 03 UTC and ICON-EU 00 UTC.
New runs come only under weather/nwp/v1/m/<model>/p/<VAR>/r/<run>/s/, on the
native (triangular) grid, and there only ICON-D2-RUC has visibility (VIS);
ICON-D2 and ICON-EU have none (directory listings, 3 Dec 17:13 UTC). So:

- ICON-D2-RUC, about 2 km, a new run every hour, 0 to 27 hours (`VIS`, metres),
  one file per 15 minutes; the whole hours are read.
- Its native grid's cell centres come from the same run's CLAT and CLON
  files; each point takes its nearest cell.
- A run older than MAX_AGE is not used: visibility is then empty, never an old
  forecast passed off as new.

The publish job loads the newest complete run once per process, the first time
weather is loaded (`fill`). No Open-Meteo calls; about 30 DWD downloads (some
25 MB) per load.

Data: Deutscher Wetterdienst, CC BY 4.0 (credit "Deutscher Wetterdienst").
"""

from __future__ import annotations

import math
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone

import httpx
import numpy as np

BASE = "https://opendata.dwd.de/weather/nwp/v1/m/icon-d2-ruc/p/"
MODEL = "ICON-D2-RUC"
HOURS = 27
# A run is complete about 40 minutes after its start (16 UTC run: last file 16:39 UTC, 3 Dec 2026).
# Older than this, the newest run is not used at all.
MAX_AGE = timedelta(hours=6)
PARALLEL = 8
# Stored in whole metres; more than this is clear anyway (the light's limits are 500 and 1000 m).
CAP_M = 60000
# Cells are found through buckets of this size (degrees); a cell is about 2 km across.
BUCKET = 0.05
# A point further than this from every cell centre (degrees, about 5 km) is outside the model.
MAX_DISTANCE = 0.05

requests_made = 0


def url(var: str, run: datetime, step: int) -> str:
    return f"{BASE}{var}/r/{run:%Y-%m-%dT%H}:00/s/PT{step:03d}H00M.grib2"


class Grid:
    """The model's native cell centres, and the nearest cell to a point."""

    def __init__(self, lat: np.ndarray, lon: np.ndarray):
        self.lat = lat.astype(np.float64)
        self.lon = lon.astype(np.float64)
        keys = self._key(np.floor(self.lat / BUCKET), np.floor(self.lon / BUCKET))
        self._order = np.argsort(keys, kind="stable")
        self._keys = keys[self._order]
        self._found: dict[tuple[float, float], int | None] = {}

    @staticmethod
    def _key(row, col):
        return (row + 10000) * 100000 + (col + 10000)

    def nearest(self, lat: float, lon: float) -> int | None:
        cached = self._found.get((lat, lon), -1)
        if cached != -1:
            return cached
        row, col = math.floor(lat / BUCKET), math.floor(lon / BUCKET)
        candidates = []
        for dr in (-1, 0, 1):
            for dc in (-1, 0, 1):
                key = self._key(row + dr, col + dc)
                lo, hi = np.searchsorted(self._keys, [key, key + 1])
                candidates.append(self._order[lo:hi])
        cells = np.concatenate(candidates)
        found = None
        if cells.size:
            dlat = self.lat[cells] - lat
            dlon = (self.lon[cells] - lon) * math.cos(math.radians(lat))
            dist = dlat * dlat + dlon * dlon
            best = int(np.argmin(dist))
            if dist[best] <= MAX_DISTANCE**2:
                found = int(cells[best])
        self._found[(lat, lon)] = found
        return found


@dataclass
class Run:
    """One model run's visibility: hour -> metres (uint16) per native cell."""

    model: str
    run: datetime
    grid: Grid
    steps: dict[datetime, np.ndarray] = field(default_factory=dict)

    def at(self, lat: float, lon: float, when: datetime) -> float | None:
        values = self.steps.get(when)
        if values is None:
            return None
        cell = self.grid.nearest(lat, lon)
        if cell is None:
            return None
        value = int(values[cell])
        return None if value == 0 else float(value)  # 0 is "no value"


def _head(client: httpx.Client, address: str) -> bool:
    global requests_made
    requests_made += 1
    try:
        return client.head(address, timeout=30).status_code == 200
    except httpx.HTTPError:
        return False


def newest_run(client: httpx.Client, now: datetime) -> datetime | None:
    """The newest complete run (its last hour published) no older than MAX_AGE; one HEAD request
    per hour looked back. Cheap enough to ask on every publish run."""
    t = now.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)
    for back in range(int(MAX_AGE / timedelta(hours=1)) + 1):
        run = t - timedelta(hours=back)
        if _head(client, url("VIS", run, HOURS)):
            return run
    return None


def _values(data: bytes) -> np.ndarray:
    """A GRIB2 message's values; missing ones as nan."""
    import eccodes

    gid = eccodes.codes_new_from_message(data)
    try:
        values = np.asarray(eccodes.codes_get_values(gid), dtype=np.float64)
        if eccodes.codes_get(gid, "bitmapPresent"):
            values[values == eccodes.codes_get(gid, "missingValue")] = np.nan
        return values
    finally:
        eccodes.codes_release(gid)


def _to_metres(values: np.ndarray) -> np.ndarray:
    out = np.nan_to_num(np.clip(np.rint(values), 1, CAP_M), nan=0)
    return out.astype(np.uint16)


def _get(client: httpx.Client, address: str) -> bytes:
    global requests_made
    requests_made += 1
    resp = client.get(address, timeout=120)
    resp.raise_for_status()
    return resp.content


class Visibility:
    """The runs' values, first run first; None where none has the hour and the place."""

    def __init__(self, runs: list[Run]):
        self.runs = runs

    def at(self, lat: float, lon: float, when: datetime) -> float | None:
        for run in self.runs:
            value = run.at(lat, lon, when)
            if value is not None:
                return value
        return None

    def describe(self) -> str:
        if not self.runs:
            return "none"
        return ", ".join(f"{r.model} {r.run:%Y-%m-%d %H} UTC ({len(r.steps)} hours)" for r in self.runs)


def load(now: datetime, hours_ahead: int, client: httpx.Client | None = None) -> Visibility:
    """The newest ICON-D2-RUC run's visibility for the hours from now (at most 27 after the run)."""
    own = client is None
    client = client or httpx.Client(follow_redirects=True)
    try:
        run = newest_run(client, now)
        if run is None:
            return Visibility([])
        start = now.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)
        until = now + timedelta(hours=hours_ahead + 1)
        steps = [s for s in range(HOURS + 1) if start <= run + timedelta(hours=s) <= until]
        with ThreadPoolExecutor(PARALLEL) as pool:
            lat = pool.submit(_get, client, url("CLAT", run, 0))
            lon = pool.submit(_get, client, url("CLON", run, 0))
            files = list(pool.map(lambda s: (s, _get(client, url("VIS", run, s))), steps))
            grid = Grid(_values(lat.result()), _values(lon.result()))
        out = Run(MODEL, run, grid)
        for step, data in files:
            values = _values(data)
            if values.shape != grid.lat.shape:
                raise ValueError(f"step {step}: {values.size} values for {grid.lat.size} cells")
            out.steps[run + timedelta(hours=step)] = _to_metres(values)
        return Visibility([out])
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
            _loaded = load(now, hours_ahead)
            print(f"  visibility from DWD: {_loaded.describe()}, {requests_made} DWD requests")
        except Exception as e:  # visibility must never stop the forecasts
            _failed = True
            print(f"  visibility from DWD failed: {type(e).__name__}: {e}")
    return _loaded


def fill(points: list[tuple[float, float]], forecasts: list[list | None], vis: Visibility | None) -> list[list | None]:
    """Each point's hours with DWD's visibility; None where DWD has none for that hour."""
    out: list[list | None] = []
    for (lat, lon), hours in zip(points, forecasts):
        if hours is None:
            out.append(None)
            continue
        out.append([replace(h, visibility_m=vis.at(lat, lon, h.time) if vis else None) for h in hours])
    return out
