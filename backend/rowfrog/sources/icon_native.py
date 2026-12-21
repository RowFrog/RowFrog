"""DWD's ICON model files in DWD's new folders, on the model's native grid.

Since 3 Dec 2026 DWD publishes new ICON runs only under

    https://opendata.dwd.de/weather/nwp/v1/m/<model>/p/<VAR>/r/<run>/s/PT<hhh>H<mm>M.grib2

(the old weather/nwp/icon-d2/grib/ folders stopped at the 3 Dec 03 UTC run).
The files are plain GRIB2 on the native triangular grid: one value per cell,
542,040 cells for ICON-D2 and ICON-D2-RUC, which share the grid. The cells'
centres are the run's CLAT and CLON files (degrees). This module reads values
and finds the cell nearest to any point, for the weather maps (icon_d2_maps)
and the DWD ladder (dwd_ladder, dwd_store).

Data: Deutscher Wetterdienst, CC BY 4.0 (credit "Deutscher Wetterdienst").
"""

from __future__ import annotations

from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

import httpx
import numpy as np

BASE = "https://opendata.dwd.de/weather/nwp/v1/m/"
# A point further than this from every cell centre (degrees, about 5 km) is outside the model,
# for ICON-D2 and ICON-D2-RUC (cells about 2 km across). Coarser grids get more (Grid.max_distance):
# measured 5 Dec 2026 over Upper Bavaria, the nearest centre is up to 0.052° away in ICON-EU
# (about 7 km cells) and 0.105° in ICON global (about 13 km).
MAX_DISTANCE = 0.05
# Room above the grid's typical cell spacing before a point counts as outside.
SPACING_FACTOR = 1.2


def url(model: str, var: str, run: datetime, step: int) -> str:
    """The file of one value at one whole hour after the run."""
    return f"{BASE}{model}/p/{var}/r/{run:%Y-%m-%dT%H}:00/s/PT{step:03d}H00M.grib2"


def values(data: bytes) -> np.ndarray:
    """A GRIB2 message's values as float32; missing ones as nan."""
    import eccodes  # only the publishing job needs it

    gid = eccodes.codes_new_from_message(data)
    try:
        out = np.asarray(eccodes.codes_get_values(gid), dtype=np.float32)
        if eccodes.codes_get(gid, "bitmapPresent"):
            out[out == eccodes.codes_get(gid, "missingValue")] = np.nan
        return out
    finally:
        eccodes.codes_release(gid)


def _key(row, col):
    return (row + 10000) * 100000 + (col + 10000)


class Grid:
    """The model's cell centres, and the cell nearest to points."""

    def __init__(self, lat: np.ndarray, lon: np.ndarray):
        self.lat = np.asarray(lat, dtype=np.float64)
        self.lon = np.asarray(lon, dtype=np.float64)
        self.max_distance = max(MAX_DISTANCE, SPACING_FACTOR * self._spacing())
        # Cells are found through buckets this size, so the 3 x 3 buckets around a point hold every cell in reach.
        self.bucket = self.max_distance
        keys = _key(np.floor(self.lat / self.bucket), np.floor(self.lon / self.bucket)).astype(np.int64)
        self._order = np.argsort(keys, kind="stable")
        self._keys = keys[self._order]
        _, counts = np.unique(self._keys, return_counts=True)
        self._most = int(counts.max()) if counts.size else 0
        self._found: dict[tuple[float, float], int | None] = {}

    def _spacing(self) -> float:
        """Typical distance between cell centres (degrees): the grid's area over its cells."""
        if self.lat.size < 2:
            return 0.0
        mid = np.radians((self.lat.max() + self.lat.min()) / 2)
        area = (self.lat.max() - self.lat.min()) * (self.lon.max() - self.lon.min()) * np.cos(mid)
        return float(np.sqrt(max(area, 0.0) / self.lat.size))

    @property
    def size(self) -> int:
        return self.lat.size

    def nearest_many(self, lats: np.ndarray, lons: np.ndarray) -> np.ndarray:
        """Each point's nearest cell, -1 where none is within max_distance. Any shape."""
        lats = np.asarray(lats, dtype=np.float64)
        lons = np.asarray(lons, dtype=np.float64)
        shape = np.broadcast(lats, lons).shape
        lats, lons = np.broadcast_to(lats, shape).ravel(), np.broadcast_to(lons, shape).ravel()
        best = np.full(lats.size, -1, dtype=np.int64)
        best_d = np.full(lats.size, self.max_distance**2)
        row, col = np.floor(lats / self.bucket), np.floor(lons / self.bucket)
        coslat = np.cos(np.radians(lats))
        for dr in (-1, 0, 1):
            for dc in (-1, 0, 1):
                key = _key(row + dr, col + dc).astype(np.int64)
                lo = np.searchsorted(self._keys, key)
                hi = np.searchsorted(self._keys, key + 1)
                for k in range(self._most):
                    has = lo + k < hi
                    if not has.any():
                        break
                    cell = self._order[np.minimum(lo + k, self._keys.size - 1)]
                    d = (self.lat[cell] - lats) ** 2 + ((self.lon[cell] - lons) * coslat) ** 2
                    better = has & (d <= best_d)
                    best[better] = cell[better]
                    best_d[better] = d[better]
        return best.reshape(shape)

    def nearest(self, lat: float, lon: float) -> int | None:
        found = self._found.get((lat, lon), -2)
        if found == -2:
            cell = int(self.nearest_many(np.array([lat]), np.array([lon]))[0])
            found = None if cell < 0 else cell
            self._found[(lat, lon)] = found
        return found


def fetch(client: httpx.Client, address: str, tries: int = 3) -> bytes:
    return fetch_dated(client, address, tries)[0]


def fetch_dated(client: httpx.Client, address: str, tries: int = 3) -> tuple[bytes, datetime | None]:
    """The file and when DWD published it (its Last-Modified header; None without one)."""
    for attempt in range(tries):
        try:
            resp = client.get(address, timeout=120)
            resp.raise_for_status()
            return resp.content, last_modified(resp.headers.get("last-modified"))
        except httpx.HTTPError:
            if attempt == tries - 1:
                raise
    raise RuntimeError("unreachable")


def last_modified(header: str | None) -> datetime | None:
    """A Last-Modified header ("Mon, 21 Dec 2026 12:32:35 GMT") as a UTC time; None when missing or unreadable."""
    if not header:
        return None
    try:
        return parsedate_to_datetime(header).astimezone(UTC)
    except (TypeError, ValueError):
        return None


def head_ok(client: httpx.Client, address: str) -> bool:
    try:
        return client.head(address, timeout=30).status_code == 200
    except httpx.HTTPError:
        return False
