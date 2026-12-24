"""Hourly club forecasts straight from DWD's ICON models, one model after the other (the "ladder").

The owner's pick of 5 Dec 2026 (decision 0096, a trial): every hour from the finest model
that reaches it, all from DWD's open data (weather/nwp/v1/m/, see icon_native):

    0-27 h    ICON-D2-RUC  about 2 km, a new run every hour, the only one with visibility
    27-48 h   ICON-D2      about 2 km, every 3 hours
    48-120 h  ICON-EU      about 7 km, the 00/06/12/18 UTC runs (the others stop at 51 h);
                           hourly to 78 h, then every 3 hours
    120-168 h ICON global  about 13 km, the 00/12 UTC runs (the others stop at 120 h); every 3 hours

The hour limits are where each model ends: an hour takes the first model in this list whose
newest complete run has it. An hour no model has stays empty (Open-Meteo fills it, later phase).

The values are turned into rows the way Open-Meteo sends them (precipitation at a time stamp
is the hour before it, the weather code DWD's own WW), then parsed by open_meteo.parse, so
rain moves to the hour it fell, Schneeregen and the derived values work exactly as for the
Open-Meteo forecasts. After 78 hours ICON-EU and ICON global come every 3 hours; the hours in
between are filled in as Open-Meteo does: values in between linearly, the 3 hours' rain spread
evenly, gusts and weather code of the 3 hours for each of them.

Files are kept between publish runs by the run store (dwd_store, per model run and per point).
Phase 1 (RW_DWD_LADDER=shadow) only builds these forecasts next to today's Open-Meteo ones and
compares them (compare()); the app is not changed.

Data: Deutscher Wetterdienst, CC BY 4.0 (credit "Deutscher Wetterdienst").
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol

import numpy as np

from . import dwd_store, open_meteo

# Every model: DWD's value names. Rain and snow of the convection scheme are separate in
# ICON-D2, ICON-EU and ICON global; ICON-D2-RUC has none (it resolves convection).
COMMON = ["T_2M", "U_10M", "V_10M", "VMAX_10M", "CLCT", "CLCL", "CLCM", "CLCH", "TOT_PREC", "WW", "RELHUM_2M", "PMSL", "CAPE_ML",
          # The model's own dew point, and the sunshine (direct + diffuse) for feels-like (decision 0129).
          "TD_2M", "ASWDIR_S", "ASWDIFD_S"]
SLEET = ["RAIN_GSP", "SNOW_GSP"]
SLEET_CON = ["RAIN_CON", "SNOW_CON"]


@dataclass(frozen=True)
class Model:
    name: str  # DWD's folder
    label: str
    every_hours: int  # a new run this often
    run_hours: tuple[int, ...]  # the run hours (UTC) used: only these reach `last`
    first: int  # first step kept: one before the first hour used, for the rain difference
    last: int  # last step
    hourly_until: int  # steps after this come every 3 hours
    variables: tuple[str, ...]
    max_age: timedelta  # an older newest run is not used


MODELS = (
    Model("icon-d2-ruc", "ICON-D2-RUC", 1, tuple(range(24)), 0, 27, 27, tuple(COMMON + SLEET), timedelta(hours=6)),
    Model("icon-d2", "ICON-D2", 3, (0, 3, 6, 9, 12, 15, 18, 21), 26, 48, 48, tuple(COMMON + SLEET + SLEET_CON), timedelta(hours=9)),
    Model("icon-eu", "ICON-EU", 6, (0, 6, 12, 18), 47, 120, 78, tuple(COMMON + SLEET + SLEET_CON), timedelta(hours=15)),
    Model("icon", "ICON global", 12, (0, 12), 117, 180, 78, tuple(COMMON + SLEET + SLEET_CON), timedelta(hours=24)),
)
BY_NAME = {m.name: m for m in MODELS}
# Snowfall in cm from water in mm: Open-Meteo's own ratio (7 cm of snow per 10 mm of water).
SNOW_CM_PER_MM = 0.7


def steps(model: Model) -> list[int]:
    """The steps kept of a run: hourly to hourly_until, then every 3 hours."""
    return [s for s in range(model.first, model.last + 1) if s <= model.hourly_until or s % 3 == 0]


def mode() -> str:
    """on (the default since 7 Dec 2026: club weather from the ladder), shadow (build and compare only) or off."""
    return os.environ.get("RW_DWD_LADDER", "on")


class Store(Protocol):
    """What the ladder needs from the run store (dwd_store)."""

    def cells(self, model: str, lats: np.ndarray, lons: np.ndarray) -> np.ndarray: ...

    def want(self, model: str, cells: np.ndarray) -> None: ...

    def fill(self, files: dwd_store.Files, client, budget_s: float | None = None): ...

    def get(self, file: dwd_store.File, cells: np.ndarray) -> np.ndarray | None: ...

    def newest_complete(self, model: str, vars: list[str], steps: list[int]) -> datetime | None: ...

    def published(self, model: str, run: datetime) -> datetime | None: ...

    def runs(self, model: str) -> list[datetime]: ...


def runs_to_try(model: Model, now: datetime) -> list[datetime]:
    """The model's possible runs from the newest one back to max_age, newest first."""
    t = now.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    out = []
    for back in range(int(model.max_age / timedelta(hours=1)) + 1):
        run = t - timedelta(hours=back)
        if run.hour in model.run_hours:
            out.append(run)
    return out


# Seconds one publish run may spend downloading for the ladder; what is left comes in the next run.
# About 370 files per 30 minutes on average (RUC 448 an hour, ICON-D2 391 every 3 h, ICON-EU 782 every
# 6 h, ICON global 374 every 12 h; counted 5 Dec 2026); at the Pi's 5-7 s per request, 8 at once,
# that is about 280 s per publish run.
BUDGET_S = float(os.environ.get("RW_DWD_LADDER_BUDGET_S", "420"))


def refresh(store: Store, client, now: datetime, budget_s: float = BUDGET_S) -> list[str]:
    """Downloads what is missing of each model's newest published run (the store keeps it), finest
    model first, within budget_s seconds in all. A run counts as published when its last step of
    TOT_PREC is there. Returns a line per model."""
    import time

    from . import icon_native

    started = time.monotonic()
    lines = []
    for model in MODELS:
        left = budget_s - (time.monotonic() - started)
        if left <= 0:
            lines.append(f"{model.label}: not looked at (time budget used)")
            continue
        have = store.newest_complete(model.name, list(model.variables), steps(model))
        for run in runs_to_try(model, now):
            if have is not None and have >= run:
                lines.append(f"{model.label}: {have:%d %H} UTC kept")
                break
            if icon_native.head_ok(client, icon_native.url(model.name, "TOT_PREC", run, model.last)):
                stats = store.fill(dwd_store.Files(model.name, run, list(model.variables), steps(model)), client, budget_s=left)
                done = store.newest_complete(model.name, list(model.variables), steps(model))
                detail = stats.line() if hasattr(stats, "line") else ", ".join(f"{k} {v}" for k, v in (stats or {}).items())
                lines.append(f"{model.label}: {run:%d %H} UTC {'complete' if done == run else 'not complete yet'}; {detail}")
                break
        else:
            lines.append(f"{model.label}: no run within {model.max_age.total_seconds() / 3600:.0f} h")
    return lines


# Step 4 of decision 0126: the download job (scripts/dwd_download.py, :25 and :50 UTC) starts each new
# run; a publish run only tops up what the job's run still misses, within this many seconds (owner,
# 20 Dec 2026 17:34 CET: a short budget, never a newer run). RW_DWD_PUBLISH_DOWNLOADS=full makes the
# publish runs download in full again (refresh), as before step 4.
TOP_UP_BUDGET_S = float(os.environ.get("RW_DWD_TOP_UP_BUDGET_S", "60"))


def publish_downloads() -> str:
    """top-up (the default since step 4 of decision 0126) or full."""
    return os.environ.get("RW_DWD_PUBLISH_DOWNLOADS", "top-up")


def top_up(store: Store, client, budget_s: float = TOP_UP_BUDGET_S) -> list[str]:
    """Fetches the files still missing of each model's newest run that the download job has started
    (a folder in the store, newer than the newest complete run), finest model first, within budget_s
    seconds in all. Never asks DWD for a newer run. Returns a line per model."""
    import time

    started = time.monotonic()
    lines = []
    for model in MODELS:
        vars_, steps_ = list(model.variables), steps(model)
        have = store.newest_complete(model.name, vars_, steps_)
        begun = [r for r in store.runs(model.name) if have is None or r > have]
        if not begun:
            lines.append(f"{model.label}: {have:%d %H} UTC kept" if have else f"{model.label}: no run kept")
            continue
        left = budget_s - (time.monotonic() - started)
        if left <= 0:
            lines.append(f"{model.label}: {begun[0]:%d %H} UTC not topped up (time budget used)")
            continue
        stats = store.fill(dwd_store.Files(model.name, begun[0], vars_, steps_), client, budget_s=left)
        done = store.newest_complete(model.name, vars_, steps_) == begun[0]
        lines.append(f"{model.label}: {begun[0]:%d %H} UTC topped up, {'complete' if done else 'not complete yet'}; {stats.line()}")
    return lines


def build(store: Store, points: list[tuple[float, float]]) -> tuple[Ladder, dict[str, np.ndarray]]:
    """The ladder at `points` (lat, lon) from the store's newest complete runs, and each model's cells."""
    lats = np.array([p[0] for p in points])
    lons = np.array([p[1] for p in points])
    parts, cells = [], {}
    for model in MODELS:
        cells[model.name] = store.cells(model.name, lats, lons)
        part = load(store, model, cells[model.name])
        if part is not None:
            parts.append(part)
    return Ladder(parts), cells


def register(store: Store, points: list[tuple[float, float]]) -> None:
    """Tells the store which cells to keep, before anything is downloaded."""
    lats = np.array([p[0] for p in points])
    lons = np.array([p[1] for p in points])
    for model in MODELS:
        store.want(model.name, store.cells(model.name, lats, lons))


@dataclass
class ModelHours:
    """One model run's rows at the points: time -> Open-Meteo name -> value per point."""

    model: Model
    run: datetime
    rows: dict[datetime, dict[str, np.ndarray]]


def _wind(u: np.ndarray, v: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    speed = np.hypot(u, v)
    direction = (270.0 - np.degrees(np.arctan2(v, u))) % 360.0
    return speed, direction


def _acc(values: dict[str, dict[int, np.ndarray]], names: list[str], step: int) -> np.ndarray | None:
    parts = [values[n][step] for n in names if n in values and step in values[n]]
    if not parts or len(parts) != sum(1 for n in names if n in values):
        return None
    return np.sum(parts, axis=0)


# WMO codes from drizzle on name something falling (open_meteo.FALLING_FROM).
FALLING_FROM = 51
# Less than this (mm in the hour) counts as dry, as for the rain tile.
DRY_MM = 0.1


def _no_rain_without_rain(ww: np.ndarray, precip: np.ndarray, cloud: np.ndarray) -> np.ndarray:
    """DWD's WW is the weather at the moment; Open-Meteo replaces a falling code in an hour with no
    rain by the cloud code (its DWD page). Done the same here, so the symbols match the amounts:
    0 clear (< 20 %), 1 mainly clear (< 50 %), 2 partly cloudy (< 80 %), 3 overcast."""
    cloud_code = np.select([cloud < 20, cloud < 50, cloud < 80], [0, 1, 2], 3)
    return np.where((ww >= FALLING_FROM) & (precip < DRY_MM), cloud_code, ww)


SUN = ("ASWDIR_S", "ASWDIFD_S")


def _sunshine(values: dict[str, dict[int, np.ndarray]], prev: int, step: int) -> np.ndarray | None:
    """Mean sunshine (W/m²) between two steps. DWD's ASWDIR_S and ASWDIFD_S are averages since the run
    began (checked on the ICON-D2-RUC 06 UTC run of 20 Dec 2026: step k times its value, minus step k-1
    times its value, is about 0 after dark), so each hour of the gap gets that stretch's mean, as Open-Meteo's
    shortwave_radiation holds the hour before its time stamp. Small negatives from packing become 0."""
    if any(n not in values or prev not in values[n] or step not in values[n] for n in SUN):
        return None
    now = sum(values[n][step] for n in SUN)
    before = sum(values[n][prev] for n in SUN)
    return np.maximum(now * step - before * prev, 0) / (step - prev)


def _run_hour(values: dict[str, dict[int, np.ndarray]]) -> dict[str, np.ndarray]:
    """The row of the run's own hour (step 0)."""
    # The run's own hour: the newest RUC run is the current hour's from about :40 on. It has no
    # rain of the hour before (parse takes the hour's rain from the next row anyway) and, at step
    # 0, no WW file (DWD publishes none); everything else is the step-0 value.
    speed, direction = _wind(values["U_10M"][0], values["V_10M"][0])
    row = {
        "temperature_2m": values["T_2M"][0] - 273.15,
        "wind_speed_10m": speed,
        "wind_direction_10m": direction,
        # VMAX_10M is the maximum since the last step, 0 at step 0: the gust of the hour that starts here.
        "wind_gusts_10m": values["VMAX_10M"][1] if 1 in values["VMAX_10M"] else values["VMAX_10M"][0],
        "cloud_cover": values["CLCT"][0],
        "cloud_cover_low": values["CLCL"][0],
        "cloud_cover_mid": values["CLCM"][0],
        "cloud_cover_high": values["CLCH"][0],
        "relative_humidity_2m": values["RELHUM_2M"][0],
        "pressure_msl": values["PMSL"][0] / 100.0,
        "cape": values["CAPE_ML"][0],
    }
    if 0 in values.get("TD_2M", {}):
        row["dew_point_2m"] = values["TD_2M"][0] - 273.15
    if 0 in values.get("WW", {}):
        row["weather_code"] = values["WW"][0]
    if "VIS" in values:
        row["visibility"] = values["VIS"][0]
    return row


def model_hours(model: Model, run: datetime, values: dict[str, dict[int, np.ndarray]]) -> ModelHours:
    """Rows in Open-Meteo's meaning from one run's values (DWD name -> step -> value per point).

    Hours between 3-hourly steps are filled in; the first kept step only serves the rain difference."""
    kept = sorted(values["T_2M"])
    rows: dict[datetime, dict[str, np.ndarray]] = {}
    rain_names = [n for n in ("RAIN_GSP", "RAIN_CON") if n in values]
    snow_names = [n for n in ("SNOW_GSP", "SNOW_CON") if n in values]
    for prev, step in zip(kept, kept[1:], strict=False):
        gap = step - prev
        tot = values["TOT_PREC"]
        precip = np.maximum(tot[step] - tot[prev], 0) / gap
        rain_a, rain_b = _acc(values, rain_names, step), _acc(values, rain_names, prev)
        snow_a, snow_b = _acc(values, snow_names, step), _acc(values, snow_names, prev)
        rain = None if rain_a is None or rain_b is None else np.maximum(rain_a - rain_b, 0) / gap
        snow = None if snow_a is None or snow_b is None else np.maximum(snow_a - snow_b, 0) / gap * SNOW_CM_PER_MM
        sun = _sunshine(values, prev, step)
        for k in range(1, gap + 1):
            w = k / gap  # weight of `step`

            def lin(name: str) -> np.ndarray:
                return values[name][prev] * (1 - w) + values[name][step] * w  # noqa: B023

            speed, direction = _wind(lin("U_10M"), lin("V_10M"))
            row = {
                "temperature_2m": lin("T_2M") - 273.15,
                "wind_speed_10m": speed,
                "wind_direction_10m": direction,
                "wind_gusts_10m": values["VMAX_10M"][step],
                "cloud_cover": lin("CLCT"),
                "cloud_cover_low": lin("CLCL"),
                "cloud_cover_mid": lin("CLCM"),
                "cloud_cover_high": lin("CLCH"),
                "precipitation": precip,
                "weather_code": values["WW"][step],
                "relative_humidity_2m": lin("RELHUM_2M"),
                "pressure_msl": lin("PMSL") / 100.0,
                "cape": lin("CAPE_ML"),
            }
            if "TD_2M" in values:
                row["dew_point_2m"] = lin("TD_2M") - 273.15
            if sun is not None:
                row["shortwave_radiation"] = sun
            row["weather_code"] = _no_rain_without_rain(row["weather_code"], precip, row["cloud_cover"])
            if "VIS" in values and gap == 1:
                row["visibility"] = values["VIS"][step]
            if rain is not None and snow is not None:
                row["rain"], row["snowfall"] = rain, snow
            rows[run + timedelta(hours=prev + k)] = row
    if model.first == 0 and kept and kept[0] == 0:
        rows[run] = _run_hour(values)
    return ModelHours(model, run, rows)


def load(store: Store, model: Model, points_cells: np.ndarray) -> ModelHours | None:
    """The newest complete run of `model` at the points' cells, or None."""
    run = store.newest_complete(model.name, list(model.variables), steps(model))
    if run is None:
        return None
    values: dict[str, dict[int, np.ndarray]] = {}
    skip = getattr(store, "NOT_PUBLISHED", set())
    for var in model.variables:
        for step in steps(model):
            if (model.name, var, step) in skip:
                continue
            got = store.get(dwd_store.File(model.name, run, var, step), points_cells)
            if got is None:
                return None
            got = np.asarray(got, dtype=np.float64).copy()
            got[points_cells < 0] = np.nan  # a point outside the model's area
            values.setdefault(var, {})[step] = got
    return model_hours(model, run, values)


@dataclass
class Ladder:
    """The models' rows, finest model first; `source` tells which model gave each hour."""

    parts: list[ModelHours]

    def hours(self, start: datetime, count: int) -> list[tuple[datetime, ModelHours | None]]:
        out = []
        for i in range(count):
            t = start + timedelta(hours=i)
            out.append((t, next((p for p in self.parts if t in p.rows), None)))
        return out

    def describe(self, now: datetime) -> str:
        if not self.parts:
            return "no model run"
        return ", ".join(f"{p.model.label} {p.run:%d %H} UTC ({(now - p.run).total_seconds() / 3600:.1f} h old)" for p in self.parts)


NAMES = [
    "temperature_2m",
    "wind_speed_10m",
    "wind_gusts_10m",
    "wind_direction_10m",
    "cloud_cover",
    "cloud_cover_low",
    "cloud_cover_mid",
    "cloud_cover_high",
    "visibility",
    "precipitation",
    "weather_code",
    "relative_humidity_2m",
    "pressure_msl",
    "cape",
    "dew_point_2m",
    "shortwave_radiation",
    "rain",
    "snowfall",
]


def _plain(x) -> float | None:
    if x is None:
        return None
    x = float(x)
    return None if math.isnan(x) else round(x, 2)


def forecasts(ladder: Ladder, n_points: int, start: datetime, count: int) -> list[tuple[list[open_meteo.ForecastHour], list[str]]]:
    """Each point's hours as Open-Meteo forecasts, and the model of each hour ("" where none).

    `count` hours from `start` (whole hour, UTC); like Open-Meteo, the rain of each row is the hour
    before it until parse() moves it; one more hour is built so the last asked hour keeps its rain."""
    slots = ladder.hours(start, count + 1)
    out = []
    for i in range(n_points):
        hourly: dict[str, list] = {"time": [t.strftime("%Y-%m-%dT%H:%M") for t, _ in slots]}
        for name in NAMES:
            col = []
            for t, part in slots:
                v = part.rows[t].get(name) if part else None
                col.append(None if v is None else _plain(v[i]))
            if name in ("rain", "snowfall") and all(c is None for c in col):
                continue
            hourly[name] = col
        sources = [p.model.label if p else "" for _, p in slots][:count]
        out.append((open_meteo.parse({"hourly": hourly})[:count], sources))
    return out


# Lead time bands for the comparison (hours from now): where each model takes over.
BANDS = ((0, 27), (27, 48), (48, 78), (78, 120), (120, 168))


def compare(
    ladder_hours: list[list[open_meteo.ForecastHour]], other: list[list[open_meteo.ForecastHour] | None], now: datetime
) -> dict[str, dict[str, float | int]]:
    """Mean absolute differences per lead band between the ladder and Open-Meteo's forecasts of the
    same points: temperature (°C), wind and gusts (m/s), cloud cover (%), rain (mm/h), whether it
    rains (share of hours that agree), visibility (share agreeing on below 1000 m)."""
    acc: dict[str, dict[str, list[float]]] = {f"{a}-{b}": {} for a, b in BANDS}
    for mine, theirs in zip(ladder_hours, other, strict=True):
        if not theirs:
            continue
        by_time = {h.time: h for h in theirs}
        for h in mine:
            o = by_time.get(h.time)
            if o is None:
                continue
            lead = (h.time - now).total_seconds() / 3600
            band = next((f"{a}-{b}" for a, b in BANDS if a <= lead < b), None)
            if band is not None:
                _add_differences(acc[band], h, o)
    out: dict[str, dict[str, float | int]] = {}
    for band, values in acc.items():
        if values:
            out[band] = {k: round(sum(v) / len(v), 3) for k, v in values.items()}
            out[band]["hours"] = max(len(v) for v in values.values())
    return out


def _add_differences(into: dict[str, list[float]], h: open_meteo.ForecastHour, o: open_meteo.ForecastHour) -> None:
    """The differences of one hour between the ladder (h) and Open-Meteo (o), added to its lead band."""
    for key, x, y in (
        ("temperature", h.temperature_c, o.temperature_c),
        ("wind", h.wind_speed_ms, o.wind_speed_ms),
        ("gusts", h.wind_gust_ms, o.wind_gust_ms),
        ("cloud", h.cloud_cover_pct, o.cloud_cover_pct),
        ("rain", h.precipitation_mm, o.precipitation_mm),
    ):
        if x is not None and y is not None:
            into.setdefault(key, []).append(abs(x - y))
    if h.precipitation_mm is not None and o.precipitation_mm is not None:
        into.setdefault("rains_same", []).append(float((h.precipitation_mm >= 0.1) == (o.precipitation_mm >= 0.1)))
    if h.visibility_m is not None and o.visibility_m is not None:
        into.setdefault("fog_same", []).append(float((h.visibility_m < 1000) == (o.visibility_m < 1000)))


def coverage(sources: list[list[str]]) -> dict[str, int]:
    """Hours per model over all points; "none" for hours no model had."""
    out: dict[str, int] = {}
    for per_point in sources:
        for s in per_point:
            out[s or "none"] = out.get(s or "none", 0) + 1
    return out
