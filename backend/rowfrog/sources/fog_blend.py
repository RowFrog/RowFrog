"""Visibility (fog) since DWD stopped publishing it: a blend of two estimates (decision 0106).

DWD removed the visibility field (VIS) from all ICON open data after 30 Nov 2026
(Open Data notice of 2 Sep 2026, section 4; on the Pi the ICON-D2-RUC files stopped
on 8 Dec 2026). Open-Meteo's DWD models have had none since the same date. So each
hour's visibility is now worked out from two independent estimates at the point:

- From humidity: Gultepe & Milbrandt's formula turns the 2 m relative humidity of the
  forecast the club already has (ICON-D2, or the DWD ladder) into visibility. No extra
  data. Alone it misses most fog (it caught 33 % of fog hours in the station check).
- ECMWF IFS visibility via Open-Meteo (9 km, to 15 days): one more series of one
  variable per point. Alone it calls fog far too often (63 % of its fog hours wrong).

The blend is their geometric mean, so fog shows only when both lean towards it; with
one of them missing for an hour, the other is used alone. Station check, 7 DWD
stations, 30 Nov to 11 Dec 2026, 348 fog hours (< 1 km): blend caught 44 % with 148
false fog hours, the right class (< 1 km, 1-5 km, > 5 km) in 62 % of hours; IFS alone
68 % / 404 / 49 %; old ICON-D2 VIS 49 % / 94 of 448 h / 41 %.
(/mnt/project-files/dwd-ladder/visibility-sources-2026-12-12.md in the project.)

Each point's IFS series is kept for MAX_AGE (in the publish state, `CACHE`) and asked
again only after that: one Open-Meteo call (weight 1.0) per point and 12 hours, covering
the 24 hours before now and the 168 after (club weather and outlook both). Points are
snapped to a 0.1 degree grid first (IFS itself is about 9 km), so the many sample points
of one lake share a few series. On the Pi, 6 hours and exact points cost about 3,600
calls a day (call log 12-13 Dec 2026, of about 10,000 allowed); both together cut that
to roughly a quarter. Without the keeping, the ladder's clubs (every run) would cost one call
per point every 30 minutes.

RW_FOG_IFS=off leaves out the IFS call (the tests, offline): humidity alone then.
"""

from __future__ import annotations

import math
import os
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import httpx

from . import open_meteo

IFS_MODEL = "ecmwf_ifs"
# Stored in whole metres; more than this is clear anyway (the light's limits are 500 and 1000 m).
CAP_M = 60000.0
# Below this both estimates are taken as this (the formula reaches 0 at 100 %).
FLOOR_M = 50.0
# How long a point's IFS series is kept, and the hours it covers.
MAX_AGE = timedelta(hours=12)
HOURS_AHEAD = 168
HOURS_BEFORE = 24
# Points per request (the URL carries every coordinate).
BATCH = 100
# point key -> (loaded, hour -> metres); the publisher points this at its state so it lasts between runs.
CACHE: dict[str, tuple[datetime, dict[datetime, float]]] = {}
requests_made = 0


def from_humidity(humidity_pct: float | None) -> float | None:
    """Visibility in metres from 2 m relative humidity (Gultepe & Milbrandt 2006, fit for RH 30-100 %)."""
    if humidity_pct is None:
        return None
    rh = max(30.0, min(100.0, float(humidity_pct)))
    km = -0.0177 * rh * rh + 1.462 * rh + 30.8
    return min(CAP_M, max(0.0, km * 1000))


def blend(ifs_m: float | None, humidity_m: float | None) -> float | None:
    """Geometric mean of the two estimates; the one there when the other is missing; None when both are."""
    if ifs_m is None and humidity_m is None:
        return None
    if ifs_m is None:
        value = humidity_m
    elif humidity_m is None:
        value = ifs_m
    else:
        value = math.sqrt(max(FLOOR_M, ifs_m) * max(FLOOR_M, humidity_m))
    return float(round(min(CAP_M, value)))


def ifs_on() -> bool:
    return os.environ.get("RW_FOG_IFS") != "off"


async def fetch_ifs(
    client: httpx.AsyncClient, points: list[tuple[float, float]], hours: int, past_hours: int = 0
) -> list[dict[datetime, float]]:
    """ECMWF IFS visibility (metres) per point and hour, one Open-Meteo request for all points."""
    if not points:
        return []
    params = open_meteo.request_params(points[0][0], points[0][1], hours, past_hours, hourly=["visibility"], models=IFS_MODEL)
    params["latitude"] = ",".join(f"{lat:.4f}" for lat, _ in points)
    params["longitude"] = ",".join(f"{lon:.4f}" for _, lon in points)
    payload = await open_meteo._get(client, open_meteo.BASE_URL, params)
    out = []
    for p in payload if isinstance(payload, list) else [payload]:
        out.append({h.time: h.visibility_m for h in open_meteo.parse(p) if h.visibility_m is not None})
    return out


# Points are snapped to this grid (degrees) before IFS is asked.
GRID_DEG = 0.1


def snap(point: tuple[float, float]) -> tuple[float, float]:
    return (round(round(point[0] / GRID_DEG) * GRID_DEG, 4), round(round(point[1] / GRID_DEG) * GRID_DEG, 4))


def key(point: tuple[float, float]) -> str:
    lat, lon = snap(point)
    return f"{lat:.1f},{lon:.1f}"


async def ifs_for(points: list[tuple[float, float]], now: datetime | None = None) -> list[dict[datetime, float]] | None:
    """Each point's IFS series, from CACHE when younger than MAX_AGE, else asked (all missing points at once).
    Never fails the forecasts: None when switched off; a point Open-Meteo did not answer for has an empty series."""
    global requests_made
    if not ifs_on() or not points:
        return None
    now = now or datetime.now(UTC)
    missing = list(dict.fromkeys(key(p) for p in points if key(p) not in CACHE or now - CACHE[key(p)][0] >= MAX_AGE))
    if missing:
        at = {key(p): snap(p) for p in points}
        try:
            async with httpx.AsyncClient() as client:
                for start in range(0, len(missing), BATCH):
                    part = missing[start : start + BATCH]
                    series = await fetch_ifs(client, [at[k] for k in part], HOURS_AHEAD, HOURS_BEFORE)
                    requests_made += 1
                    for k, s in zip(part, series, strict=False):
                        CACHE[k] = (now, s)
            print(f"  visibility from ECMWF IFS: {len(missing)} points asked, the others kept")
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
            print(f"  visibility from ECMWF IFS failed: {e!r}; kept series or humidity alone")
    for k in [k for k, (loaded, _) in CACHE.items() if now - loaded > 4 * MAX_AGE]:
        del CACHE[k]
    return [CACHE.get(key(p), (None, {}))[1] for p in points]


def fill(forecasts: list[list | None], ifs: list[dict[datetime, float]] | None) -> list[list | None]:
    """Each point's hours with the blended visibility (None stays None)."""
    out: list[list | None] = []
    for i, hours in enumerate(forecasts):
        if hours is None:
            out.append(None)
            continue
        own = ifs[i] if ifs is not None and i < len(ifs) else {}
        out.append([replace(h, visibility_m=blend(own.get(h.time), from_humidity(h.humidity_pct))) for h in hours])
    return out
