"""Hourly forecast from Open-Meteo, using DWD's ICON models.

`icon_seamless` uses ICON-D2 (2 km) for the first two days, then ICON-EU and
ICON global. Open-Meteo's free tier is for non-commercial use only and allows
fewer than 10,000 calls a day; the backend calls it once per launch point and
caches the result, so app users never call it directly. A request for one
point counts as one call per 10 variables (see call_weight), so the backend
asks for few variables and works out the rest itself.

Data: Deutscher Wetterdienst via Open-Meteo, CC BY 4.0.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import time
from collections import deque
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import httpx

from .. import call_log, outage, sleet, timing

BASE_URL = "https://api.open-meteo.com/v1/forecast"
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
# When Open-Meteo last took in a run of a model; free, and not counted as a call.
META_URL = "https://api.open-meteo.com/data/{model}/static/meta.json"
# How long one ask of meta.json waits for an answer.
META_TIMEOUT_S = 20
# Dew point and feels-like temperature are worked out from these (derive()),
# and daylight comes from the sun times. Sunshine (shortwave_radiation) is only
# for feels-like (decision 0129).
HOURLY = [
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
    "shortwave_radiation",
]
# What the lake view needs at its forecast points: wind for the waves, fog and thunderstorms.
LAKE_HOURLY = [
    "wind_speed_10m",
    "wind_gusts_10m",
    "wind_direction_10m",
    "visibility",
    "precipitation",
    "cape",
    # Hail (codes 96 and 99) colours the lake squares red, as on the club page.
    "weather_code",
]


# Open-Meteo allows 600 calls a minute and 5,000 an hour (decision 0128, 20 Dec 2026: 450 = 75 %).
# Until then 300, half of 600, to leave room for other users of GitHub's runners; the GitHub backup
# workflow now uses 450 too. If it ever runs into 429 answers there, 300 is the value to go back to.
MAX_CALLS_PER_MINUTE = 450
# Any 60 minutes (decision 0128): above HOUR_SOFT only requests for places in use still go out
# (call_log part "used", or "all" where the run does not tell them apart); above HOUR_HARD none.
HOUR_SOFT = 4_000
HOUR_HARD = 4_500


class HourLimit(httpx.HTTPError):
    """A request not sent because the last 60 minutes are at the hourly limit (decision 0128)."""


# Calls of other runs in the 60 minutes before this process started (the publish run reads them
# from the Pi's call log), and the requests held back by the hourly limit: {"soft": n, "hard": n}.
hour_before = 0.0
held_back = {"soft": 0, "hard": 0}


def _check_hour(weight: float) -> None:
    """Raises HourLimit when the request would take the last 60 minutes past the hourly limit."""
    total = hour_before + calls_counted + weight
    if total > HOUR_HARD:
        held_back["hard"] += 1
        raise HourLimit(f"Open-Meteo: {total:,.0f} calls in 60 minutes would pass the hard limit {HOUR_HARD:,}")
    if total > HOUR_SOFT and call_log.current_part() == "other":
        held_back["soft"] += 1
        raise HourLimit(f"Open-Meteo: {total:,.0f} calls in 60 minutes; above {HOUR_SOFT:,} only places in use load")


def hour_line() -> str | None:
    """The run log line when the hourly limit held requests back, else None."""
    if not any(held_back.values()):
        return None
    return (f"Open-Meteo hour limit: {held_back['soft']} requests for places not in use held back above {HOUR_SOFT:,}, "
            f"{held_back['hard']} held back above {HOUR_HARD:,}; {hour_before:,.0f} calls in the 60 minutes before this run")


def call_weight(variables: int, points: int = 1, days: float = 2) -> float:
    """How many calls Open-Meteo counts for a request: one per point and 10 variables,
    more for over two weeks of data, at least one per point."""
    weight = variables / 10
    return points * max(1.0, weight, weight * days / 14)


def params_weight(params: dict[str, str]) -> float:
    variables = len((params.get("hourly") or params.get("daily") or "").split(","))
    points = params.get("latitude", "").count(",") + 1
    if "forecast_hours" in params:
        days = int(params["forecast_hours"]) / 24
    elif "start_date" in params:
        days = (date.fromisoformat(params["end_date"]) - date.fromisoformat(params["start_date"])).days + 1
    else:
        days = int(params.get("past_days", 0)) + int(params.get("forecast_days", 7))
    return call_weight(variables, points, days)


# Calls counted since the process started, and the recent ones for pacing: (monotonic time, weight).
calls_counted = 0.0
_recent: deque[tuple[float, float]] = deque()


async def _pace(weight: float) -> None:
    """Waits until the request fits into the last minute's allowance; raises HourLimit when the hour
    is used up (checked right before the request counts, so requests waiting together never pass it)."""
    while True:
        now = time.monotonic()
        while _recent and now - _recent[0][0] > 60:
            _recent.popleft()
        used = sum(w for _, w in _recent)
        if not _recent or used + weight <= MAX_CALLS_PER_MINUTE:
            _check_hour(weight)
            _recent.append((now, weight))
            return
        await timing.asleep("open-meteo pacing", 60 - (now - _recent[0][0]) + 0.5)


@dataclass(frozen=True)
class ForecastHour:
    time: datetime
    temperature_c: float | None
    wind_speed_ms: float | None
    wind_gust_ms: float | None
    wind_from_deg: float | None
    cloud_cover_pct: float | None
    cloud_cover_low_pct: float | None
    visibility_m: float | None
    precipitation_mm: float | None
    cape_jkg: float | None
    is_day: bool | None
    # WMO weather code (0 clear ... 61 rain ... 96/99 thunderstorm with hail).
    weather_code: int | None = None
    # How warm it feels, from temperature, wind, humidity and sun.
    apparent_temperature_c: float | None = None
    humidity_pct: float | None = None
    dew_point_c: float | None = None
    # Air pressure reduced to sea level, in hPa.
    pressure_hpa: float | None = None
    cloud_cover_mid_pct: float | None = None
    cloud_cover_high_pct: float | None = None
    # WHO UV index; only filled in the outlook (see fetch_outlook).
    uv_index: float | None = None
    # Sunshine reaching the ground (direct and diffuse), W/m², the mean of the hour before the time
    # stamp as Open-Meteo sends it; only used for feels-like (apparent_temperature).
    shortwave_wm2: float | None = None


def request_params(
    point: tuple[float, float],
    hours: int = 48,
    past_hours: int = 0,
    hourly: list[str] = HOURLY,
    models: str = "icon_seamless",
) -> dict[str, str]:
    lat, lon = point
    params = {
        "latitude": f"{lat:.4f}",
        "longitude": f"{lon:.4f}",
        "hourly": ",".join(hourly),
        "models": models,
        "wind_speed_unit": "ms",
        "timezone": "GMT",
        "forecast_hours": str(hours),
    }
    if past_hours:
        params["past_hours"] = str(past_hours)
    return params


def dew_point(temperature_c: float, humidity_pct: float) -> float:
    """Magnus formula, good to about 0.1 °C in the range that matters here."""
    gamma = math.log(max(humidity_pct, 1.0) / 100) + 17.62 * temperature_c / (243.12 + temperature_c)
    return round(243.12 * gamma / (17.62 - gamma), 1)


def apparent_temperature(temperature_c: float, humidity_pct: float, wind_ms: float, shortwave_wm2: float | None = None) -> float:
    """Feels-like temperature exactly as Open-Meteo works it out (Meteorology.apparentTemperature in
    its source, read 20 Dec 2026): Steadman's formula with the wind brought down to 2 m (x 0.75) and
    the sunshine above 550 W/m² warming the body; without sunshine that term is 0. Until 20 Dec 2026
    this app used the Australian Bureau of Meteorology's shaded form (10 m wind, no sun), up to
    about 1.6 °C colder in wind than Open-Meteo (decision 0129)."""
    wind_2m = wind_ms * 0.75
    vapour_hpa = humidity_pct / 100 * 6.105 * math.exp(17.27 * temperature_c / (237.7 + temperature_c))
    absorbed = max(0.0, 0.1 * ((550.0 if shortwave_wm2 is None else shortwave_wm2) - 550.0))
    return round(temperature_c + 0.348 * vapour_hpa - 0.70 * wind_2m + 0.70 * absorbed / (wind_2m + 10) - 4.25, 1)


def derive(h: ForecastHour) -> ForecastHour:
    """Fills in dew point and feels-like temperature when the request did not ask for them."""
    t, rh = h.temperature_c, h.humidity_pct
    if t is None or rh is None:
        return h
    return replace(
        h,
        dew_point_c=h.dew_point_c if h.dew_point_c is not None else dew_point(t, rh),
        apparent_temperature_c=h.apparent_temperature_c
        if h.apparent_temperature_c is not None
        else apparent_temperature(t, rh, h.wind_speed_ms or 0.0, h.shortwave_wm2),
    )


def parse(payload: dict) -> list[ForecastHour]:
    h = payload["hourly"]

    def col(name: str) -> list:
        return h.get(name) or [None] * len(h["time"])

    # Rain and snowfall come only for clubs in the cold band (sleet.py); both in one hour is Schneeregen.
    codes = col("weather_code")
    if "rain" in h and "snowfall" in h:
        codes = [
            sleet.mixed_code(None if c is None else int(c), p, r, s)
            for c, p, r, s in zip(codes, col("precipitation"), col("rain"), col("snowfall"), strict=False)
        ]

    rows = zip(
        h["time"],
        col("temperature_2m"),
        col("wind_speed_10m"),
        col("wind_gusts_10m"),
        col("wind_direction_10m"),
        col("cloud_cover"),
        col("cloud_cover_low"),
        col("visibility"),
        col("precipitation"),
        col("cape"),
        col("is_day"),
        codes,
        col("apparent_temperature"),
        col("relative_humidity_2m"),
        col("dew_point_2m"),
        col("pressure_msl"),
        col("cloud_cover_mid"),
        col("cloud_cover_high"),
        col("uv_index"),
        col("shortwave_radiation"), strict=False,
    )
    hours = [
        ForecastHour(
            time=datetime.fromisoformat(t).replace(tzinfo=UTC),
            temperature_c=temp,
            wind_speed_ms=ws,
            wind_gust_ms=wg,
            wind_from_deg=wd,
            cloud_cover_pct=cc,
            cloud_cover_low_pct=ccl,
            visibility_m=vis,
            precipitation_mm=pr,
            cape_jkg=cape,
            is_day=None if day is None else bool(day),
            weather_code=None if code is None else int(code),
            apparent_temperature_c=feels,
            humidity_pct=rh,
            dew_point_c=dew,
            pressure_hpa=hpa,
            cloud_cover_mid_pct=ccm,
            cloud_cover_high_pct=cch,
            uv_index=uv,
            shortwave_wm2=sw,
        )
        for t, temp, ws, wg, wd, cc, ccl, vis, pr, cape, day, code, feels, rh, dew, hpa, ccm, cch, uv, sw in rows
    ]
    return [derive(h) for h in rain_to_hour_start(hours)]


# WMO codes from drizzle on: something falls (51-99).
FALLING_FROM = 51


def rain_to_hour_start(hours: list[ForecastHour]) -> list[ForecastHour]:
    """Puts each hour's rain under the hour it fell (decision 0043).

    Open-Meteo's precipitation at a time stamp is the sum of the hour before
    it: the 13:00 row holds the rain from 12:00 to 13:00. Everything downstream
    (rowing light, the 48 hours, charts, widget, rain tile) reads a row as the
    hour from its time stamp on, so the rain moves one row earlier: the 12:00
    row then holds 12:00 to 13:00. A falling weather code (drizzle to hail) moves
    with it, so the symbol and the amount stay together; whether Open-Meteo's
    code describes the hour before or the moment is not documented clearly
    (unclear, 15 Nov 2026), and following the amount keeps the tile, the
    headline and the list in step. The last row, with no next hour, has no
    amount and keeps only a code that names nothing falling.
    """
    out = []
    for i, h in enumerate(hours):
        nxt = hours[i + 1] if i + 1 < len(hours) and hours[i + 1].time - h.time == timedelta(hours=1) else None
        nxt_code = nxt.weather_code if nxt else None
        if nxt_code is not None and nxt_code >= FALLING_FROM:
            code = nxt_code
        elif h.weather_code is not None and h.weather_code >= FALLING_FROM:
            code = nxt_code  # its own code named the hour before; the next row's names this one
        else:
            code = h.weather_code
        out.append(replace(h, precipitation_mm=nxt.precipitation_mm if nxt else None, weather_code=code))
    return out


# When this many calls in a row cannot reach Open-Meteo, it counts as down and
# calls fail at once for DOWN_SECONDS, then one is tried again. On 1 Nov 2026
# every call timed out and the publish run spent 45 minutes waiting 40 s for each.
DOWN_AFTER = 4
DOWN_SECONDS = 300
_failed_in_row = 0
_down_until = 0.0


def resting() -> bool:
    """True while Open-Meteo counts as down here (DOWN_AFTER failures in a row): calls fail at once."""
    return time.monotonic() < _down_until


def _tape_file(url: str, params: dict[str, str]) -> Path | None:
    """Where an answer is kept on the tape, or None without one.

    GitHub's Mac runners could not connect to Open-Meteo from 16 Nov 2026, so the
    App screenshots run records the answers on a Linux runner
    (RW_OPEN_METEO_TAPE=<folder>, RW_OPEN_METEO_TAPE_MODE=record) and its Mac job
    plays them back (mode replay, the default). A call not on the tape goes out live."""
    folder = os.environ.get("RW_OPEN_METEO_TAPE")
    if not folder:
        return None
    key = json.dumps([url, sorted(params.items())])
    return Path(folder) / (hashlib.sha256(key.encode()).hexdigest()[:32] + ".json")


async def _get(client: httpx.AsyncClient, url: str, params: dict[str, str]) -> dict:
    tape = _tape_file(url, params)
    recording = os.environ.get("RW_OPEN_METEO_TAPE_MODE") == "record"
    if tape and not recording and tape.exists():
        return json.loads(tape.read_text())
    answer = await _get_live(client, url, params)
    if tape and recording:
        tape.parent.mkdir(parents=True, exist_ok=True)
        tape.write_text(json.dumps(answer))
    return answer


async def _get_live(client: httpx.AsyncClient, url: str, params: dict[str, str]) -> dict:
    global calls_counted, _failed_in_row, _down_until
    if resting():
        raise httpx.ConnectError("Open-Meteo did not answer the last calls; not asked again yet")
    weight = params_weight(params)
    # Live checks on GitHub saw about one connect timeout in six calls, so
    # connection failures are retried once before giving up.
    for attempt in range(2):
        await _pace(weight)
        calls_counted += weight
        try:
            resp = await client.get(url, params=params, timeout=20)
            break
        except httpx.TransportError as e:
            if attempt == 1 or not outage.own_retry(e):
                _failed_in_row += 1
                if _failed_in_row >= DOWN_AFTER:
                    _down_until = time.monotonic() + DOWN_SECONDS
                raise
    _failed_in_row = 0
    if resp.status_code in (400, 429) and call_log.LIMIT_TEXT in resp.text.lower():
        call_log.limit_hit()  # "Daily API request limit exceeded": logged on its own line
    resp.raise_for_status()
    return resp.json()


async def fetch(client: httpx.AsyncClient, lat: float, lon: float, hours: int = 48, models: str = "icon_seamless") -> list[ForecastHour]:
    return parse(await _get(client, BASE_URL, request_params((lat, lon), hours, models=models)))


OUTLOOK_PAST_HOURS = 24
OUTLOOK_HOURS = 168


async def fetch_outlook(client: httpx.AsyncClient, lat: float, lon: float, hourly: list[str] = HOURLY) -> list[ForecastHour]:
    """Yesterday plus the next 7 days, for the charts behind the conditions tiles.

    ICON has no UV index, so it comes from Open-Meteo's default model mix in a
    second, small call; without it the outlook simply has no UV values.
    """
    params = request_params((lat, lon), OUTLOOK_HOURS, OUTLOOK_PAST_HOURS, hourly=hourly)
    hours = without_empty_end(parse(await _get(client, BASE_URL, params)))
    if all(h.uv_index is None for h in hours):
        uv_params = {k: v for k, v in params.items() if k != "models"}
        uv_params["hourly"] = "uv_index"
        try:
            payload = (await _get(client, BASE_URL, uv_params))["hourly"]
            uv = {datetime.fromisoformat(t).replace(tzinfo=UTC): v for t, v in zip(payload["time"], payload.get("uv_index") or [], strict=False)}
            hours = [replace(h, uv_index=uv.get(h.time)) for h in hours]
        except (httpx.HTTPError, KeyError, ValueError):
            pass
    return hours


def without_empty_end(hours: list[ForecastHour]) -> list[ForecastHour]:
    """The outlook without its trailing hours that have no temperature or no rain.

    The last hour never has rain (rain_to_hour_start takes it from the next hour), and a rain
    symbol there turns to null with it. And while Open-Meteo is still loading DWD's newest global
    run (outlooks loaded at 04 and 16 UTC), the run before ends a few hours short of the 168:
    those hours came back empty. Both made the schema check say DIFF (plan row 12, week 2,
    19 Dec 2026); the charts now end where the data ends.
    """
    end = len(hours)
    while end and (hours[end - 1].temperature_c is None or hours[end - 1].precipitation_mm is None):
        end -= 1
    return hours[:end]


async def fetch_uv(client: httpx.AsyncClient, lat: float, lon: float) -> dict[datetime, float | None]:
    """The UV index for the outlook's hours from Open-Meteo's default model mix (DWD has none)."""
    params = request_params((lat, lon), OUTLOOK_HOURS, OUTLOOK_PAST_HOURS, hourly=["uv_index"])
    del params["models"]
    payload = (await _get(client, BASE_URL, params))["hourly"]
    return {datetime.fromisoformat(t).replace(tzinfo=UTC): v for t, v in zip(payload["time"], payload.get("uv_index") or [], strict=False)}


async def fetch_many(
    client: httpx.AsyncClient,
    points: list[tuple[float, float]],
    hours: int = 48,
    hourly: list[str] = HOURLY,
    models: str = "icon_seamless",
) -> list[list[ForecastHour]]:
    """Forecasts for several points in one request (Open-Meteo takes comma-separated
    coordinates and answers with a list). Open-Meteo still counts calls per point."""
    params = request_params(points[0], hours, hourly=hourly, models=models)
    params["latitude"] = ",".join(f"{lat:.4f}" for lat, _ in points)
    params["longitude"] = ",".join(f"{lon:.4f}" for _, lon in points)
    payload = await _get(client, BASE_URL, params)
    return [parse(p) for p in (payload if isinstance(payload, list) else [payload])]


def daily_params(lat: float, lon: float, past_days: int = 92, forecast_days: int = 7) -> dict[str, str]:
    """Daily mean air temperature for the ice estimate, by local (German) day."""
    return {
        "latitude": f"{lat:.4f}",
        "longitude": f"{lon:.4f}",
        "daily": "temperature_2m_mean",
        "timezone": "Europe/Berlin",
        "past_days": str(past_days),
        "forecast_days": str(forecast_days),
    }


def parse_daily(payload: dict) -> list[tuple[date, float]]:
    """(day, mean °C) oldest first; days without a value are left out."""
    d = payload["daily"]
    return [(date.fromisoformat(t), v) for t, v in zip(d["time"], d["temperature_2m_mean"], strict=False) if v is not None]


async def fetch_daily_mean(client: httpx.AsyncClient, lat: float, lon: float) -> list[tuple[date, float]]:
    return parse_daily(await _get(client, BASE_URL, daily_params(lat, lon)))


async def fetch_archive_daily_mean(client: httpx.AsyncClient, lat: float, lon: float, start: date, end: date) -> list[tuple[date, float]]:
    """Past daily means from Open-Meteo's archive (ERA5), for testing the ice model on past winters."""
    params = {
        "latitude": f"{lat:.4f}",
        "longitude": f"{lon:.4f}",
        "daily": "temperature_2m_mean",
        "timezone": "Europe/Berlin",
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
    }
    return parse_daily(await _get(client, ARCHIVE_URL, params))


@dataclass(frozen=True)
class ModelRun:
    """The newest run of a model on Open-Meteo: when it started (its
    initialisation time) and when Open-Meteo had it ready to answer with."""

    started: datetime
    available: datetime


async def newest_run(client: httpx.AsyncClient, model: str = "dwd_icon_d2", timeout: float = META_TIMEOUT_S,
                     busy_is_not_down: bool = False) -> ModelRun:
    """Open-Meteo's own record of its newest run of `model` (meta.json). Redirects are followed:
    since 2 Dec 2026 dwd_icon_d2 forwards to dwd_icon_d2_native, and the old file stayed at the
    30 Nov 15 UTC run before that (publish_static.check_model_run also ignores a run that old)."""
    extensions = {outage.BUSY_IS_NOT_DOWN: True} if busy_is_not_down else None
    resp = await client.get(META_URL.format(model=model), timeout=timeout, follow_redirects=True, extensions=extensions)
    resp.raise_for_status()
    meta = resp.json()
    return ModelRun(
        started=datetime.fromtimestamp(int(meta["last_run_initialisation_time"]), UTC),
        available=datetime.fromtimestamp(int(meta["last_run_availability_time"]), UTC),
    )
