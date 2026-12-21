"""Lake views from the DWD ladder, phase 1: a shadow next to Open-Meteo (decision 0127).

Lake views take wind, gusts, wind direction, rain, CAPE and the weather code at each lake's forecast
points from Open-Meteo (open_meteo.LAKE_HOURLY: 1,275 points on 378 lakes, about 2,750 calls a day,
and most of the 7-8 minutes a lake reload waits for Open-Meteo's rate limit). All of these are in the
DWD files the ladder already keeps (dwd_ladder, decision 0096), and so is the 2 m humidity the fog
blend (decision 0106) needs, which the Open-Meteo lake request leaves out.

In the shadow, after everything the app reads is written, the publish run builds the same 78 hours
from the ladder for every lake whose Open-Meteo weather is new in this run and compares the two:

- the weather at the points, per lead band (dwd_ladder.compare: wind, gusts, rain, fog);
- the lake view's cell lights (lake_view.lake_hours), for at most LIGHT_LAKES lakes a run (used
  lakes first, the others in turn), without warnings or water temperature, so only the weather differs;
  each changed cell-hour is put down to fog, thunderstorm and rain, or wind and waves (CAUSES), by
  building the lights again from the ladder's weather with Open-Meteo's values of that cause.

The ladder's fog uses the ECMWF IFS series the Open-Meteo lake load has just kept (fog_blend.CACHE),
so the shadow asks Open-Meteo for nothing. The app is not changed.

The lake points go to the run store's folder (points file); the download job and the publish run's
ladder step register them with the clubs' points (register), so every DWD file is cut to them too.
Decoding stays the same: each file is decoded once for all registered cells (dwd_store._cut).
Each time points are added (the first time, and when a lake is used for the first time: 15 points
instead of 12), the store fetches its newest runs once more for the larger set of cells.

RW_DWD_LAKES=off stops the shadow and the registration. RW_DWD_LAKES_LIGHTS sets LIGHT_LAKES.
"""

from __future__ import annotations

import os
import time
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Protocol

import numpy as np

from . import lake_view
from .score import Light
from .sources import dwd_ladder, dwd_store, fog_blend
from .sources.open_meteo import ForecastHour

# Lake views use the forecast hours from the current one (api.FETCH_HOURS: 48 + 12 + 18).
HOURS = 78
# Lead bands where the ladder's models take over (ICON-D2-RUC, ICON-D2, ICON-EU).
BANDS = ((0, 27), (27, 48), (48, 78))
# Lakes whose lights are compared per run: four lake views each (both sources and two mixes for the
# causes), about 0.3 s Pi CPU a view.
LIGHT_LAKES = int(os.environ.get("RW_DWD_LAKES_LIGHTS") or 40)
POINTS_FILE = "lake_points.npy"


def mode() -> str:
    """off or shadow (the default during the trial)."""
    return os.environ.get("RW_DWD_LAKES", "shadow")


class Store(dwd_ladder.Store, Protocol):
    """The run store as the shadow needs it: the ladder's part, plus the cells kept so far."""

    def wanted(self, model: str) -> np.ndarray: ...


@dataclass
class Lake:
    """A lake whose Open-Meteo weather is new in this run: its grid and one hourly list per point."""

    lake_id: str
    grid: lake_view.Grid
    om: list[list[ForecastHour]]


# ---- the points the run store keeps -----------------------------------------


def points_path() -> Path:
    return dwd_store.root() / POINTS_FILE


def save_points(points: Sequence[tuple[float, float]]) -> int:
    """Adds the lake points (lat, lon) not saved yet; the number added. Points are never taken out: the
    store keeps every cell ever registered, and a point that comes back (a lake used again, 15 points
    instead of 12) then costs no new download."""
    have = load_points()
    known = set(have)
    new = [p for p in dict.fromkeys((float(lat), float(lon)) for lat, lon in points) if p not in known]
    if not new:
        return 0
    path = points_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp.npy")
    np.save(tmp, np.asarray(have + new, dtype=np.float64).reshape(-1, 2))
    tmp.replace(path)
    return len(new)


def load_points() -> list[tuple[float, float]]:
    path = points_path()
    if not path.exists():
        return []
    return [(float(lat), float(lon)) for lat, lon in np.load(path)]


def register(store: dwd_ladder.Store) -> int:
    """Registers the saved lake points in the run store (as dwd_ladder.register); the number of points."""
    if mode() == "off":
        return 0
    points = load_points()
    if points:
        dwd_ladder.register(store, points)
    return len(points)


def kept(store: Store, points: Sequence[tuple[float, float]]) -> bool:
    """Whether the store keeps every model's cells of these points (else its files lack them)."""
    lats = np.array([p[0] for p in points])
    lons = np.array([p[1] for p in points])
    for model in dwd_ladder.MODELS:
        cells = store.cells(model.name, lats, lons)
        if not np.isin(cells[cells >= 0], store.wanted(model.name)).all():
            return False
    return True


# ---- the shadow --------------------------------------------------------------


def shadow(store: Store, lakes: list[Lake], light_ids: set[str], now: datetime) -> dict:
    """The comparison row for the JSONL file: the ladder's lake weather against Open-Meteo's."""
    t0, c0 = time.monotonic(), time.process_time()
    points = [(lat, lon) for lake in lakes for lon, lat in lake.grid.samples]
    ladder, sources = ladder_weather(store, points, now)
    mine = with_fog(points, ladder)
    om = [hours for lake in lakes for hours in lake.om]
    row = {
        "at": now.isoformat(),
        "lakes": len(lakes),
        "points": len(points),
        "coverage": dwd_ladder.coverage(sources),
        "vs open-meteo": dwd_ladder.compare(mine, om, now),
    }
    lights = LightCount()
    at = 0
    for lake in lakes:
        n = len(lake.grid.samples)
        if lake.lake_id in light_ids:
            lights.add(lake.grid, lake.om, mine[at : at + n], now)
        at += n
    row["lights"] = lights.bands()
    row["light lakes"] = lights.lakes
    row["seconds"] = round(time.monotonic() - t0, 1)
    row["cpu_s"] = round(time.process_time() - c0, 1)
    return row


def ladder_weather(store: Store, points: list[tuple[float, float]], now: datetime) -> tuple[list[list[ForecastHour]], list[list[str]]]:
    """Each point's HOURS hours from the ladder, and the model of each hour ("" where none)."""
    if not points:
        return [], []
    ladder, _ = dwd_ladder.build(store, points)
    start = now.replace(minute=0, second=0, microsecond=0)
    built = dwd_ladder.forecasts(ladder, len(points), start, HOURS)
    return [hours for hours, _ in built], [models for _, models in built]


def with_fog(points: list[tuple[float, float]], forecasts: list[list[ForecastHour]]) -> list[list[ForecastHour]]:
    """The fog blend with the IFS series already kept (fog_blend.CACHE); humidity alone where none is.
    Never asks Open-Meteo."""
    kept_ifs = [fog_blend.CACHE.get(fog_blend.key(p), (None, {}))[1] for p in points]
    return [hours or [] for hours in fog_blend.fill(list(forecasts), kept_ifs)]


def pick_light_lakes(lake_ids: list[str], used: set[str], now: datetime, count: int = LIGHT_LAKES) -> set[str]:
    """Up to `count` lakes for the light comparison: used lakes first, then the others in turn by half hour."""
    first = [i for i in lake_ids if i in used][:count]
    others = sorted(i for i in lake_ids if i not in used)
    left = count - len(first)
    if left <= 0 or not others:
        return set(first)
    turn = (now.hour * 2 + now.minute // 30) * left % len(others)
    return set(first) | set((others[turn:] + others[:turn])[:left])


# Why a cell-hour's light differs, tried in this order: the ladder's weather with Open-Meteo's
# visibility, then also with its thunderstorm, rain and hail values; what is still different is wind and waves.
CAUSES = ("fog", "storm_rain", "wind_waves")
FOG_FIELDS = ("visibility_m",)
STORM_RAIN_FIELDS = ("visibility_m", "cape_jkg", "precipitation_mm", "weather_code")


@dataclass
class LightCount:
    """Cell-hours per lead band: how many have the same light from both sources, the amber and red ones of each,
    and the changed ones by cause (CAUSES) and by which source is worse."""

    lakes: int = 0

    def __post_init__(self) -> None:
        names = ("cell_hours", "same", "om_amber", "om_red", "dwd_amber", "dwd_red", "om_worse", "dwd_worse") + CAUSES
        self.counts = {f"{a}-{b}": dict.fromkeys(names, 0) for a, b in BANDS}

    def add(self, grid: lake_view.Grid, om: list[list[ForecastHour]], dwd: list[list[ForecastHour]], now: datetime) -> None:
        self.lakes += 1
        if not all(dwd):
            return
        om, dwd = from_now(om, now), from_now(dwd, now)
        theirs = _lights_by_time(grid, om)
        fog = _lights_by_time(grid, with_fields(dwd, om, FOG_FIELDS))
        storm_rain = _lights_by_time(grid, with_fields(dwd, om, STORM_RAIN_FIELDS))
        for h in lake_view.lake_hours(grid, dwd):
            other, band = theirs.get(h.time), _band(h.time, now)
            if other is None or band is None:
                continue
            self._count(self.counts[band], h.lights, other, (fog.get(h.time), storm_rain.get(h.time)))

    @staticmethod
    def _count(c: dict[str, int], mine: list[Light], theirs: list[Light], steps: tuple) -> None:
        for i, (a, b) in enumerate(zip(mine, theirs, strict=True)):
            c["cell_hours"] += 1
            c["dwd_amber"] += a == Light.AMBER
            c["dwd_red"] += a == Light.RED
            c["om_amber"] += b == Light.AMBER
            c["om_red"] += b == Light.RED
            if a == b:
                c["same"] += 1
                continue
            c["om_worse" if b > a else "dwd_worse"] += 1
            c[next((cause for cause, step in zip(CAUSES, steps, strict=False) if step is not None and step[i] == b), "wind_waves")] += 1

    def bands(self) -> dict[str, dict[str, int]]:
        return {band: c for band, c in self.counts.items() if c["cell_hours"]}


def _lights_by_time(grid: lake_view.Grid, weather: list[list[ForecastHour]]) -> dict[datetime, list[Light]]:
    return {h.time: h.lights for h in lake_view.lake_hours(grid, weather)}


def with_fields(mine: list[list[ForecastHour]], theirs: list[list[ForecastHour]], fields: tuple[str, ...]) -> list[list[ForecastHour]]:
    """`mine` with `fields` taken from `theirs` at the same point and hour (left as they are where theirs has no such hour)."""
    out = []
    for hours, other in zip(mine, theirs, strict=True):
        at = {h.time: h for h in other}
        out.append([replace(h, **{f: getattr(at[h.time], f) for f in fields}) if h.time in at else h for h in hours])
    return out


def from_now(weather: list[list[ForecastHour]], now: datetime) -> list[list[ForecastHour]]:
    """Each point's hours from the current one, HOURS at most (as the lake view reads them)."""
    hour = now.replace(minute=0, second=0, microsecond=0)
    return [[h for h in hours if h.time >= hour][:HOURS] for hours in weather]


def _band(t: datetime, now: datetime) -> str | None:
    lead = (t - now) / timedelta(hours=1)
    return next((f"{a}-{b}" for a, b in BANDS if a <= lead < b), None)


def line(row: dict) -> str:
    """The run's log line: lakes, points, seconds, the share of cell-hours with the same light and the causes of the rest."""
    same = sum(c["same"] for c in row["lights"].values())
    total = sum(c["cell_hours"] for c in row["lights"].values())
    share = f"{100 * same / total:.1f} % of {total} cell-hours same light" if total else "no lights compared"
    if total > same:
        causes = ", ".join(f"{cause} {sum(c[cause] for c in row['lights'].values())}" for cause in CAUSES)
        share += f" (changed: {causes})"
    return (
        f"dwd lakes shadow: {row['lakes']} lakes, {row['points']} points, {row['seconds']:.0f} s"
        f" ({row['cpu_s']:.0f} s CPU); {share} in {row['light lakes']} lakes"
    )
