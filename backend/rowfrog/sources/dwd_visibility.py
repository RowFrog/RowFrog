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

Both come on a regular latitude-longitude grid. The publish job loads the
newest complete run of each once per process, the first time weather is
loaded (`fill`), and reads each point's nearest grid value. No Open-Meteo
calls; about 50 + 20 DWD downloads (some 75 MB) per load.

Data: Deutscher Wetterdienst, CC BY 4.0 (credit "Deutscher Wetterdienst").
"""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone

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

    def at(self, lat: float, lon: float, when: datetime) -> float | None:
        field = self.steps.get(when)
        if field is None:
            return None
        row = round((lat - self.lat0) / self.dlat)
        col = round((lon - self.lon0) / self.dlon)
        if not (0 <= row < field.shape[0] and 0 <= col < field.shape[1]):
            return None
        value = int(field[row, col])
        return None if value == 0 else float(value)  # 0 is "no value" (outside the model)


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
    for step, data in files:
        grid = icon_d2_maps._decode(data)
        values = grid.values
        lat0, lon0 = grid.lat0, grid.lon0
        if crop:
            south, north, west, east = crop
            r0, r1 = max(0, int((south - lat0) / grid.dlat)), int((north - lat0) / grid.dlat) + 1
            c0, c1 = max(0, int((west - lon0) / grid.dlon)), int((east - lon0) / grid.dlon) + 1
            values = values[r0:r1, c0:c1]
            lat0, lon0 = lat0 + r0 * grid.dlat, lon0 + c0 * grid.dlon
        if out is None:
            out = Run(model, run, lat0, lon0, grid.dlat, grid.dlon, {})
        out.steps[run + timedelta(hours=step)] = _to_metres(values)
    return out


class Visibility:
    """ICON-D2 where it has the hour and the place, else ICON-EU, else nothing."""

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
    """The newest ICON-D2 and ICON-EU runs' visibility for the next `hours_ahead` hours."""
    own = client is None
    client = client or httpx.Client(follow_redirects=True)
    try:
        runs: list[Run] = []
        d2_run = _newest(client, now, 3, _d2_url, D2_HOURS)
        d2_end = None
        if d2_run:
            d2 = _load(client, "ICON-D2", d2_run, list(range(D2_HOURS + 1)), _d2_url)
            if d2:
                runs.append(d2)
                d2_end = d2_run + timedelta(hours=D2_HOURS)
        eu_run = _newest(client, now, 6, _eu_url, EU_HOURS)
        if eu_run:
            until = now + timedelta(hours=hours_ahead + 1)
            # Where ICON-D2 has the hour, ICON-EU is needed only outside its area; the
            # clubs lie inside it, so ICON-EU is loaded for the hours after it.
            first = d2_end if d2_end else now - timedelta(hours=1)
            steps = [s for s in range(EU_HOURS + 1) if first < eu_run + timedelta(hours=s) <= until]
            if steps:
                eu = _load(client, "ICON-EU", eu_run, steps, _eu_url, EU_CROP)
                if eu:
                    runs.append(eu)
        return Visibility(runs)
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
