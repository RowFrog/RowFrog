"""A long-running log of lake water temperatures from satellite and stations.

The publishing run keeps satellite readings only for the last 32 days and
station readings only for the last day, which is enough for the app but not for
judging the satellite later (per-lake Landsat offsets, how small a lake can be,
winter). This module appends what the run already has to monthly CSV files, so
nothing is asked of GKD or the satellites for it:

- satellite_water_YYYY-MM.csv: every LSWT reading and every Landsat pass that
  saw a lake, with how much of the lake was clear; passes too cloudy for a
  reading are kept too (empty celsius, usable 0).
- station_water_YYYY-MM.csv: the hourly readings of the stations on lakes that
  clubs read (GKD, PEGELONLINE, BAFU), each hour once.

Six GKD lake stations that no club reads are logged as well (STATION_LAKES):
the publisher asks each once a night (publish_static.station_lake_water) and
looks at the lake by satellite as a circle in open water, as
scripts/water_temperature_backtest.py does.

What was written is remembered in `logged` (kept in the publish state), so a
reading seen again by a later run is not written twice. Keys older than
KEEP_DAYS are dropped from it; by then no run sees them again.
"""

from __future__ import annotations

import csv
import math
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import NamedTuple

from .sources import lake_temperature_satellite as sat

KEEP_DAYS = 60


@dataclass(frozen=True)
class StationLake:
    """A lake with a GKD water temperature station but no club: a point in open water and a radius (m)."""

    id: str
    station: str
    name: str
    lon: float
    lat: float
    radius_m: float

    @property
    def key(self) -> str:
        return f"gkd:{self.station}"


# Owner's pick 2026-11-17 (steps 1+2+3); points and radii as in scripts/water_temperature_backtest.py.
STATION_LAKES = [
    StationLake("chiemsee", "stock-18400503", "Stock (Chiemsee)", 12.47, 47.88, 3000),
    StationLake("tegernsee", "tegernsee-18201303", "Tegernsee", 11.755, 47.72, 700),
    StationLake("woerthsee", "woerthsee-16651003", "Wörthsee", 11.165, 48.063, 600),
    StationLake("pilsensee", "pilsensee-16628055", "Pilsensee", 11.19, 48.03, 350),
    StationLake("schliersee", "schliersee-18222008", "Schliersee", 11.86, 47.725, 400),
    StationLake("koenigssee", "koenigssee-18624806", "Königssee", 12.982, 47.565, 250),
]


def circle(lon: float, lat: float, radius_m: float, points: int = 48) -> list[tuple[float, float]]:
    kx = 111_320 * math.cos(math.radians(lat))
    return [
        (lon + radius_m * math.cos(2 * math.pi * i / points) / kx, lat + radius_m * math.sin(2 * math.pi * i / points) / 110_540)
        for i in range(points)
    ]

SATELLITE_FIELDS = ["logged", "lake", "source", "platform", "day", "time", "first", "last", "celsius", "pixels", "seen_share", "usable"]
STATION_FIELDS = ["logged", "station", "name", "lakes", "time", "celsius"]


def _append(path: Path, fields: list[str], rows: list[dict]) -> None:
    if not rows:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists()
    with path.open("a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        if new:
            w.writeheader()
        w.writerows(rows)


def _prune(logged: dict[str, str], now: datetime) -> None:
    cutoff = (now - timedelta(days=KEEP_DAYS)).date().isoformat()
    for key in [k for k, day in logged.items() if day < cutoff]:
        del logged[key]


def log_satellite(
    folder: Path,
    readings: dict[str, list[sat.Reading]],
    looks: Iterable[sat.LandsatLook],
    logged: dict[str, str],
    now: datetime,
) -> int:
    """Writes the readings and Landsat looks not written before; returns the number of rows."""
    rows = []
    stamp = now.isoformat(timespec="minutes")
    for lake_id, found in sorted(readings.items()):
        for r in found:
            if r.source != sat.LSWT:
                continue  # Landsat comes from the looks, which also hold the cloudy passes
            key = f"{lake_id}|{r.source}|{r.first}|{r.last}"
            if key in logged:
                continue
            logged[key] = r.day.isoformat()
            rows.append({
                "logged": stamp, "lake": lake_id, "source": r.source, "platform": r.platform or "", "day": r.day.isoformat(),
                "time": "", "first": r.first.isoformat() if r.first else "", "last": r.last.isoformat() if r.last else "",
                "celsius": r.celsius, "pixels": r.pixels, "seen_share": "", "usable": 1,
            })
    for look in sorted(looks, key=lambda x: (x.time, x.lake)):
        when = look.time.astimezone(UTC)
        key = f"{look.lake}|{sat.LANDSAT}|{when.isoformat()}"
        if key in logged:
            continue
        logged[key] = when.date().isoformat()
        r = look.reading
        rows.append({
            "logged": stamp, "lake": look.lake, "source": sat.LANDSAT, "platform": look.platform or "", "day": when.date().isoformat(),
            "time": when.isoformat(timespec="minutes"), "first": "", "last": "",
            "celsius": r.celsius if r else "", "pixels": look.clear_pixels, "seen_share": round(look.seen_share, 3), "usable": 1 if r else 0,
        })
    _prune(logged, now)
    _append(folder / f"satellite_water_{now:%Y-%m}.csv", SATELLITE_FIELDS, rows)
    return len(rows)


class Stations(NamedTuple):
    """The water stations read in a run: `history` maps a station key ("gkd:starnberg-16663002")
    to readings with `.time` and `.celsius`; `names` and `lakes` give each key's name and lake ids."""

    history: dict[str, list]
    names: dict[str, str]
    lakes: dict[str, list[str]]


def log_stations(folder: Path, stations: Stations, logged: dict[str, str], now: datetime) -> int:
    """Writes each station's hourly readings newer than the last one written; returns the number of rows.

    `logged` keeps, per station key, the time of the newest reading written.
    """
    history, names, lakes = stations
    rows = []
    stamp = now.isoformat(timespec="minutes")
    for key in sorted(history):
        last = logged.get(f"station|{key}", "")
        newest = last
        for h in sorted(history[key], key=lambda h: h.time):
            t = h.time.astimezone(UTC).isoformat(timespec="minutes")
            if t <= last:
                continue
            rows.append({"logged": stamp, "station": key, "name": names.get(key, ""), "lakes": " ".join(lakes.get(key, [])), "time": t, "celsius": h.celsius})
            newest = max(newest, t)
        if newest:
            logged[f"station|{key}"] = newest
    _append(folder / f"station_water_{now:%Y-%m}.csv", STATION_FIELDS, rows)
    return len(rows)
