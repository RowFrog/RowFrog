"""Wave height on a lake from wind and fetch.

There are no public wave measurements for the Bavarian lakes, so waves are
estimated with the JONSWAP fetch-limited relation:

    Hs = 0.0016 * U10 * sqrt(F / g)

capped at the fully developed (Pierson-Moskowitz) height 0.2433 * U10^2 / g.

Fetch is the open-water distance upwind of the launch point, measured on the
lake outline (outer ring plus island holes) for the wind's "from" direction.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

try:  # only the publishing job has numpy (satellite extra); without it the plain loop is used
    import numpy as np
except ImportError:  # pragma: no cover - the app's own server has no numpy
    np = None

G = 9.81
EARTH_RADIUS_M = 6_371_000.0
# A boathouse sits on the shore, so a launch point may geocode just onto land.
SHORE_TOLERANCE_M = 200.0

Ring = Sequence[tuple[float, float]]  # (lon, lat) pairs, GeoJSON order


def significant_wave_height(wind_speed_ms: float, fetch_m: float) -> float:
    """Significant wave height in metres for a 10 m wind speed and a fetch."""
    if wind_speed_ms <= 0 or fetch_m <= 0:
        return 0.0
    fetch_limited = 0.0016 * wind_speed_ms * math.sqrt(fetch_m / G)
    fully_developed = 0.2433 * wind_speed_ms**2 / G
    return min(fetch_limited, fully_developed)


def _to_local_m(lon: float, lat: float, origin_lon: float, origin_lat: float) -> tuple[float, float]:
    """Equirectangular projection around the origin; accurate to well under 1% on a lake."""
    x = math.radians(lon - origin_lon) * EARTH_RADIUS_M * math.cos(math.radians(origin_lat))
    y = math.radians(lat - origin_lat) * EARTH_RADIUS_M
    return x, y


def _ray_hits(dx: float, dy: float, rings_m: list[list[tuple[float, float]]]) -> list[float]:
    """Distances along the ray from (0, 0) in direction (dx, dy) where it crosses any ring edge."""
    hits = []
    for ring in rings_m:
        for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1], strict=True):
            ex, ey = x2 - x1, y2 - y1
            denom = dx * ey - dy * ex
            if abs(denom) < 1e-12:
                continue
            t = (x1 * ey - y1 * ex) / denom  # distance along the ray
            u = (x1 * dy - y1 * dx) / denom  # position along the edge
            if t > 1e-6 and 0.0 <= u < 1.0:
                hits.append(t)
    return sorted(hits)


def _fetch_from_hits(hits: Sequence[float]) -> float:
    """Fetch from the sorted ray hits: inside the lake the first hit, on land only water near the shore."""
    if not len(hits):
        return 0.0
    if len(hits) % 2 == 1:  # inside the lake
        return float(hits[0])
    # On land: only count water that starts within the shore tolerance.
    if hits[0] <= SHORE_TOLERANCE_M and len(hits) >= 2:
        return float(hits[1] - hits[0])
    return 0.0


def fetch_m(
    lon: float,
    lat: float,
    wind_from_deg: float,
    rings: Sequence[Ring],
) -> float:
    """Open-water distance upwind of (lon, lat) for wind blowing from `wind_from_deg`.

    `rings` is the lake outline: the shoreline first, then any islands.
    Returns 0 when the wind blows off the land at the launch point.
    For many wind directions at one point, Fetcher does the same much faster.
    """
    rings_m = [[_to_local_m(x, y, lon, lat) for x, y in ring] for ring in rings]
    # Upwind is the direction the wind comes from; 0 deg = north, clockwise.
    theta = math.radians(wind_from_deg)
    return _fetch_from_hits(_ray_hits(math.sin(theta), math.cos(theta), rings_m))


class Fetcher:
    """fetch_m for one point and outline, for many wind directions.

    The outline is turned into metres around the point once (fetch_m does it on every call), and
    each wind direction is worked out once. With numpy the ray is crossed with all edges at once.
    The results are the same floats as fetch_m: the same operations in the same order, and the
    sine and cosine still come from math (numpy's may round apart).
    """

    def __init__(self, lon: float, lat: float, rings: Sequence[Ring]):
        self._known: dict[float, float] = {}
        if np is None:
            self._rings_m = [[_to_local_m(x, y, lon, lat) for x, y in ring] for ring in rings]
            return
        x1s, y1s, x2s, y2s = [], [], [], []
        coslat = math.cos(math.radians(lat))
        for ring in rings:
            pts = np.asarray(ring, dtype=float).reshape(-1, 2)
            # As _to_local_m, operation by operation.
            x = np.radians(pts[:, 0] - lon) * EARTH_RADIUS_M * coslat
            y = np.radians(pts[:, 1] - lat) * EARTH_RADIUS_M
            x1s.append(x)
            y1s.append(y)
            x2s.append(np.roll(x, -1))
            y2s.append(np.roll(y, -1))
        self._x1 = np.concatenate(x1s) if x1s else np.zeros(0)
        self._y1 = np.concatenate(y1s) if y1s else np.zeros(0)
        self._ex = (np.concatenate(x2s) if x2s else np.zeros(0)) - self._x1
        self._ey = (np.concatenate(y2s) if y2s else np.zeros(0)) - self._y1

    def __call__(self, wind_from_deg: float) -> float:
        known = self._known.get(wind_from_deg)
        if known is None:
            known = self._known[wind_from_deg] = self._fetch(wind_from_deg)
        return known

    def _fetch(self, wind_from_deg: float) -> float:
        theta = math.radians(wind_from_deg)
        dx, dy = math.sin(theta), math.cos(theta)
        if np is None:
            return _fetch_from_hits(_ray_hits(dx, dy, self._rings_m))
        x1, y1, ex, ey = self._x1, self._y1, self._ex, self._ey
        denom = dx * ey - dy * ex
        with np.errstate(divide="ignore", invalid="ignore"):
            t = (x1 * ey - y1 * ex) / denom  # distance along the ray
            u = (x1 * dy - y1 * dx) / denom  # position along the edge
        hit = (np.abs(denom) >= 1e-12) & (t > 1e-6) & (u >= 0.0) & (u < 1.0)
        return _fetch_from_hits(np.sort(t[hit]))
