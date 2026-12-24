"""HTTP API for the iPhone app.

Run locally:  uvicorn rowfrog.api:app --reload   (from the backend folder)
"""

from __future__ import annotations

import asyncio
import functools
import logging
import math
import os
import time
import weakref
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import fields, replace
from datetime import UTC, date, datetime, timedelta
from typing import NamedTuple

import httpx

# Starlette's exception, not FastAPI's: FastAPI answers both the same way, and the
# publish script's helper processes then never import FastAPI (see `app` below).
from . import (
    ice,
    lake_level,
    lake_view,
    locations,
    outage,
    outlines,
    plain_json,
    river,
    timing,
    tls,
    warning_links,
    water_estimate,
    water_stations,
    weather_models,
)
from .club_forecast import (
    FORECAST_HOURS,
    NIGHT_TAIL_HOURS,
    ClubForecasts,
    ClubInputs,
    PlaceSources,
    _from_now,
    _reasons_json,
    _utc,
    offers_choices,
    place_credits,
)
from .errors import Unavailable
from .forecast import LOCAL, _thunderstorm
from .prepared import Prepared
from .run_state import RunState, WaterCounts
from .score import HAIL_CODES, Light
from .sources import bafu, dwd_warnings, geosphere_warnings, gkd, lake_temperature_satellite, meteoalarm, open_meteo, pegelonline

# Clubs whose inputs load side by side (CLUB_INPUTS_AT_ONCE in the publisher) can need the same
# station, gauge or lake. The loaders below then run one call at a time per key and event loop,
# so the second club waits for the first and finds its answer cached: still one request each.
_KEY_LOCKS: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, dict[tuple, asyncio.Lock]] = weakref.WeakKeyDictionary()


def _one_at_a_time(key_of):
    def wrap(fn):
        @functools.wraps(fn)
        async def inner(*args, **kwargs):
            key = key_of(*args, **kwargs)
            if key is None:
                return await fn(*args, **kwargs)
            locks = _KEY_LOCKS.setdefault(asyncio.get_running_loop(), {})
            lock = locks.setdefault((fn.__name__, key), asyncio.Lock())
            async with lock:
                return await fn(*args, **kwargs)

        return inner

    return wrap


CACHE_SECONDS = 30 * 60
# Warnings can be issued at short notice, so they are fetched more often than the forecast.
WARNINGS_CACHE_SECONDS = 5 * 60
LAKE_AREAS_CACHE_SECONDS = 24 * 3600
# Hours loaded per forecast: the 48 hours, the longest wait for the next load (12 hours for
# clubs nobody uses) and the night after them. Open-Meteo counts a call by its values and
# places, not its length (under two weeks), so the night costs no extra calls.
FETCH_HOURS = FORECAST_HOURS + 12 + NIGHT_TAIL_HOURS
# Club ids that get a made-up warning, marked as a sample, for screenshots: a lake storm warning
# where DWD has a lake area, else a thunderstorm warning from the place's own service.
SAMPLE_WARNING_CLUBS = {c for c in os.environ.get("RW_SAMPLE_WARNING_CLUBS", "").split(",") if c}
# Clubs that get a made-up frost warning from six hours on, marked as a sample, to show that frost
# leaves the light alone and how a warning for later shows.
SAMPLE_FROST_CLUBS = {c for c in os.environ.get("RW_SAMPLE_FROST_CLUBS", "").split(",") if c}
# "from,speed,gusts" (degrees, m/s) replaces the wind in the lake view, marked as a
# sample, so screenshots show waves building across the lake on a calm day.
SAMPLE_LAKE_WIND = os.environ.get("RW_SAMPLE_LAKE_WIND", "")
# Lake ids that get a made-up Landsat reading from five days ago, for screenshots
# of the satellite water estimate (the publishing job loads the real ones).
SAMPLE_SATELLITE_WATER = {l for l in os.environ.get("RW_SAMPLE_SATELLITE_WATER", "").split(",") if l}
# Who issues the weather warnings for a place, by country: (source, name, page).
# DWD's cover Germany only, GeoSphere's Austria and MeteoSwiss's (via MeteoAlarm)
# Switzerland; where the app reads no service it says so instead of "no warning".
LOCAL_WARNING_SERVICES = {
    "de": ("dwd", "Deutscher Wetterdienst (DWD)", "https://www.wettergefahren.de/"),
    "at": ("geosphere", "GeoSphere Austria", "https://warnungen.zamg.at/"),
    "ch": ("meteoswiss", "MeteoSwiss", "https://www.meteoswiss.admin.ch/weather/hazards/hazard-map.html"),
}
CHECKED_COUNTRIES = {"de", "at", "ch"}

# The routes, kept here and handed to FastAPI only when `app` is first asked for
# (uvicorn, the tests). The publish script's helper processes call the functions
# directly and never ask for it: importing FastAPI and pydantic took about 0.25 s
# of CPU per helper in the cloud, roughly 2 s on the Pi (29 Nov 2026).
_ROUTES: list[tuple[str, object]] = []


def _get(path: str):
    def keep(endpoint):
        _ROUTES.append((path, endpoint))
        return endpoint
    return keep


def _unavailable_answer(request, error: Unavailable):
    """The same answer the framework gave for its own HTTPException: the status and {"detail": why}."""
    from fastapi.responses import JSONResponse

    return JSONResponse({"detail": error.detail}, status_code=error.status_code)


def __getattr__(name: str):
    if name != "app":
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    from fastapi import FastAPI

    app = FastAPI(title="RowFrog")
    app.add_exception_handler(Unavailable, _unavailable_answer)
    for path, endpoint in _ROUTES:
        app.get(path)(endpoint)
    globals()["app"] = app
    return app


_locations = locations.load()
# Everything kept between calls in this process (one publish run, or the server's life).
run = RunState()


# Long enough to cover one publish run, so each station is asked once per run,
# not once per club. An all-clubs run took 15 to 22 min on GitHub but about
# 60 min on the Raspberry Pi (Nov 2026), so this is the Pi's 90 min run limit;
# each run is a new process, so nothing carries over to the next run.
WATER_CACHE_SECONDS = 90 * 60
# A rejected GKD page is left alone for the rest of the run, like a failed station.
GKD_REJECTED_PAUSE = WATER_CACHE_SECONDS
# A lake's level moves slowly; the last good levels stand in this long.
LEVEL_MAX_AGE = timedelta(hours=24)
# What the publishing job loaded ahead in bulk (rowfrog.prepared); empty when the API runs on its own.
prepared = Prepared()
for _lake_id in SAMPLE_SATELLITE_WATER:
    _day = datetime.now(LOCAL).date() - timedelta(days=5)
    prepared.satellite_water[_lake_id] = [
        lake_temperature_satellite.Reading(lake_temperature_satellite.LANDSAT, _day, 15.2, 800, platform="landsat-9")
    ]
# After two lakes in a row get no daily temperatures, the others skip them for
# AIR_DAYS_PAUSE seconds. On 1 Nov 2026 these calls alone timed out lake after
# lake (about a minute each) while forecasts still loaded, so the publish run
# overran; the ice estimate simply waits for a later run.
AIR_DAYS_PAUSE = 600


def _point(p: locations.Point) -> dict:
    return {"lat": p.lat, "lon": p.lon}


def _lake_json(lake: locations.Lake, country: str | None = None) -> dict:
    """A water with its clubs; with `country`, only the clubs in that country."""
    return {
        "id": lake.id,
        "name": lake.name,
        "country": lake.country,
        "center": _point(lake.center),
        # "lake" or "river" (with "section": a stretch of a river or canal, see locations.py).
        "kind": lake.kind,
        "section": _section_json(lake),
        # The lake view needs an outline (data/outlines).
        "hasOutline": (outlines.DEFAULT_DIR / f"{lake.id}.geojson").exists(),
        "clubs": [
            {
                "id": c.id,
                "name": c.name,
                "shortName": c.short_name,
                "address": c.address,
                "website": c.website,
                "launchPoint": _point(c.launch_point),
                "launchPointVerified": c.launch_point_verified,
                # Set by the club or checked by hand; then the maps split off the clubhouse.
                "launchPointSet": c.launch_point_set,
                "clubhouse": _point(c.clubhouse) if c.clubhouse else None,
                # The club's own place in OpenStreetMap, where the map draws its name.
                # "osm" (e.g. "way/286330713") links the website's place card to the place on OpenStreetMap.
                "mapPlace": {**_point(c.map_place), "name": c.map_place_name, "osm": c.map_place_osm} if c.map_place else None,
                "source": c.source,
                "abbreviation": c.abbreviation,
                "country": c.country,
                "region": c.region,
            }
            for c in _locations.clubs_on(lake.id, country)
        ],
    }


@_get("/lakes")
# The same list under a path that also works as a static file next to lakes/<id>/view.
@_get("/lakes/index")
def list_lakes() -> list[dict]:
    """Every water with clubs, in all countries; for app versions before the country files."""
    return [_lake_json(lake) for lake in _locations.lakes.values() if _locations.clubs_on(lake.id)]


@_get("/countries")
@_get("/countries/index")
def list_countries() -> list[dict]:
    """The countries the search covers, with how many clubs and where they lie.

    The app loads its own country's file first and others when needed; the
    box around a country's clubs tells it which countries are near the user.
    """
    out = []
    for code in _locations.countries():
        clubs = [c for c in _locations.clubs.values() if c.country == code]
        lats = [c.launch_point.lat for c in clubs]
        lons = [c.launch_point.lon for c in clubs]
        name, name_de = locations.COUNTRIES.get(code, (code.upper(), code.upper()))
        out.append({
            "code": code,
            "name": name,
            "nameDe": name_de,
            "clubs": len(clubs),
            "bounds": {"south": min(lats), "west": min(lons), "north": max(lats), "east": max(lons)},
        })
    return out


@_get("/countries/{code}/lakes")
def country_lakes(code: str) -> list[dict]:
    """The waters with clubs in one country, with only that country's clubs.

    A lake on a border (Lake Constance) is listed in each country with its own clubs.
    """
    if code not in _locations.countries():
        raise Unavailable(status_code=404, detail="unknown country")
    return [_lake_json(lake, code) for lake in _locations.lakes.values() if _locations.clubs_on(lake.id, code)]


def _now() -> datetime:
    return datetime.now(UTC)


def lake_grid(lake_id: str, rings) -> lake_view.Grid:
    lake = _locations.lakes.get(lake_id)
    if lake is not None and lake.section is not None:
        return lake_view.grid_for(lake_id, rings, lake_view.river_samples(lake.section.length_km), narrow=True)
    return lake_view.grid_for(lake_id, rings, prepared.lake_samples.get(lake_id, lake_view.MAX_SAMPLES))


def _failed_recently(key: str) -> bool:
    """Whether the station's last ask failed within WATER_CACHE_SECONDS, so it
    is not asked again in this run."""
    return time.monotonic() - run.failed_at.get(key, float("-inf")) < WATER_CACHE_SECONDS


def _missing_discharge(gauge: river.Gauge, levels: list[river.Reading], why: str) -> None:
    """A warning, unless the level is below the gauge's qMinCm, where PEGELONLINE gives no discharge (then info)."""
    level = levels[-1].value if levels else None
    if river.discharge_expected(gauge, level):
        logging.getLogger(__name__).warning("PEGELONLINE %s Q %s", gauge.name, why)
    else:
        logging.getLogger(__name__).info("PEGELONLINE %s Q %s: level %g cm is below %g cm, as expected", gauge.name, why,
                                         level, gauge.q_min_cm)


@_one_at_a_time(lambda client, gauge: gauge.id)
async def _gauge_readings(client: httpx.AsyncClient, gauge: river.Gauge):
    """The gauge's level, discharge and speed of the last two days, cached for clubs sharing it."""
    cached = run.gauges.get(gauge.id)
    if cached and time.monotonic() - cached[0] < CACHE_SECONDS:
        return cached[1]
    if _failed_recently(gauge.id):
        return None
    found = []
    for series in ("W", "Q", "VA"):
        if series not in gauge.series:
            found.append([])
            continue
        try:
            found.append([river.Reading(t, v) for t, v in await pegelonline.fetch_series(client, gauge.id, series)])
        except (httpx.HTTPError, ValueError, KeyError) as e:
            if series == "Q":
                _missing_discharge(gauge, found[0], f"failed: {e!r}")
            else:
                logging.getLogger(__name__).warning("PEGELONLINE %s %s failed: %r", gauge.name, series, e)
            if series == "W":
                run.failed_at[gauge.id] = time.monotonic()
                return None
            found.append([])
            continue
        if series == "Q" and (not found[-1] or datetime.now(UTC) - found[-1][-1].time > river.MAX_AGE):
            _missing_discharge(gauge, found[0], "no value in the last 6 h" if found[-1] else "no values")
    run.gauges[gauge.id] = (time.monotonic(), tuple(found))
    return tuple(found)


@_one_at_a_time(lambda client, lake: lake.station)
async def _lake_levels(client: httpx.AsyncClient, lake: lake_level.LevelLake):
    """The lake gauge's levels of the last week, cached for clubs on the same lake.
    When GKD fails, the last good levels (kept between runs) stand in while
    their newest is younger than LEVEL_MAX_AGE."""
    key = "gkd:" + lake.station
    cached = run.gauges.get(key)
    if cached and time.monotonic() - cached[0] < WATER_CACHE_SECONDS:
        return cached[1]
    if run.gkd_rejected_until.get(key, 0.0) <= time.monotonic() and not _failed_recently(key):
        try:
            found = await gkd.fetch_levels(client, lake.station)
        except httpx.HTTPError as e:
            logging.getLogger(__name__).warning("GKD level %s failed: %r", lake.name, e)
            run.failed_at[key] = time.monotonic()
            if isinstance(e, gkd.Rejected):
                run.gkd_rejected_until[key] = time.monotonic() + GKD_REJECTED_PAUSE
        else:
            run.gauges[key] = (time.monotonic(), found)
            if found:
                prepared.last_levels[lake.station] = found
            return found
    saved = prepared.last_levels.get(lake.station)
    if saved and _now() - saved[-1][0] <= LEVEL_MAX_AGE:
        return saved
    return None


def _end_json(end: locations.SectionEnd | None) -> dict | None:
    if end is None:
        return None
    return {"km": end.km, "end": end.end, "what": end.what, "at": _point(end.at)}


def _section_json(lake: locations.Lake, full: bool = False) -> dict | None:
    """A river section's facts for the app: the place it is named after and,
    for the River view (`full`), where it ends each way and the river line."""
    s = lake.section
    if s is None:
        return None
    out = {"place": s.place, "waterway": s.waterway, "lengthKm": s.length_km}
    if full:
        out.update(
            up=_end_json(s.up),
            down=_end_json(s.down),
            flow=[[[x, y] for x, y in line] for line in outlines.flow(lake.id)],
        )
    return out


def _english_json(e: dwd_warnings.EnglishText | None) -> dict | None:
    if e is None:
        return None
    return {
        "event": e.event,
        "headline": e.headline,
        "description": e.description,
        "instruction": e.instruction,
        "official": e.official,
    }


def _warning_json(
    w: dwd_warnings.Warning, english: dwd_warnings.EnglishText | None = None, sample: bool = False, club: locations.Club | None = None
) -> dict:
    return {
        "kind": w.kind,
        "source": w.source,
        "area": w.area,
        "event": w.event,
        "severity": w.severity.lower(),
        "headline": w.headline,
        "description": w.description,
        "instruction": w.instruction,
        "onset": None if w.onset is None else _utc(w.onset),
        "expires": None if w.expires is None else _utc(w.expires),
        "sample": sample,
        # DWD's English text where it publishes one, else the event and headline translated.
        "english": _english_json(english),
        # The issuing service's page for this warning's place, {"de": url, "en": url} (warning_links.py).
        "links": None if club is None else warning_links.links(w.source, w.kind, club.address, club.launch_point.lon, club.launch_point.lat),
    }


def _sample_warning(area: str, now: datetime) -> dwd_warnings.Warning:
    start = now.replace(minute=0, second=0, microsecond=0)
    return dwd_warnings.Warning(
        kind="lake",
        area=area,
        event="STURM",
        severity="Severe",
        headline=f"Sturmwarnung für {area}",
        description="Es treten Sturmböen mit Geschwindigkeiten um 65 km/h (18 m/s, Bft 8) aus West auf.",
        instruction="Boote an Land holen oder sofort das nächste Ufer anfahren.",
        onset=start,
        expires=start + timedelta(hours=3),
    )


_SAMPLE_ENGLISH = dwd_warnings.EnglishText(
    event="gale",
    headline="Gale warning for the lake",
    description="Gale-force gusts around 65 km/h (18 m/s, Bft 8) from the west.",
    instruction="Bring boats ashore or head for the nearest shore at once.",
    official=True,
)


def _sample_local_warning(club: locations.Club, now: datetime) -> dwd_warnings.Warning:
    start = now.replace(minute=0, second=0, microsecond=0)
    return dwd_warnings.Warning(
        kind="local",
        area=club.name,
        event="GEWITTER",
        severity="Moderate",
        headline="Gewitterwarnung",
        description="Es treten Gewitter mit Starkregen und Sturmböen um 70 km/h auf.",
        instruction="Gewässer meiden und Schutz in Gebäuden suchen.",
        onset=start,
        expires=start + timedelta(hours=3),
        identifier=f"sample-{club.id}",
        source=LOCAL_WARNING_SERVICES[club.country][0],
    )


def _sample_frost_warning(club: locations.Club, now: datetime) -> dwd_warnings.Warning:
    start = now.replace(minute=0, second=0, microsecond=0)
    return dwd_warnings.Warning(
        kind="local",
        area=club.name,
        event="FROST",
        severity="Minor",
        headline="Amtliche WARNUNG vor FROST",
        description="Es tritt leichter Frost um -1 °C auf.",
        instruction="Hinweis auf: mögliche Frostschäden.",
        onset=start + timedelta(hours=6),
        expires=start + timedelta(hours=15),
        identifier=f"sample-frost-{club.id}",
        source=LOCAL_WARNING_SERVICES[club.country][0],
    )


_SAMPLE_FROST_ENGLISH = dwd_warnings.EnglishText(
    event="frost",
    headline="Official WARNING of FROST",
    description="Light frost around -1 °C.",
    instruction="Possible frost damage.",
    official=True,
)


_SAMPLE_LOCAL_ENGLISH = dwd_warnings.EnglishText(
    event="thunderstorms",
    headline="Thunderstorm warning",
    description="Thunderstorms with heavy rain and gusts around 70 km/h.",
    instruction="Stay off the water and seek shelter in a building.",
    official=True,
)


@_one_at_a_time(lambda client: "all")
async def _english_texts(client: httpx.AsyncClient) -> dict[str, dwd_warnings.EnglishText]:
    """DWD's English warnings, cached like the warnings; empty when they cannot be loaded."""
    if run.english is not None and time.monotonic() - run.english[0] < WARNINGS_CACHE_SECONDS:
        return run.english[1]
    try:
        texts = await dwd_warnings.fetch_english_texts(client)
    except (httpx.HTTPError, ValueError, KeyError, zipfile.BadZipFile, ET.ParseError) as e:
        logging.getLogger(__name__).warning("DWD English warnings unavailable: %r", e)
        texts = {}
    run.english = (time.monotonic(), texts)
    return texts


def _english_for(w: dwd_warnings.Warning, texts: dict[str, dwd_warnings.EnglishText]) -> dwd_warnings.EnglishText:
    return texts.get(w.identifier) or dwd_warnings.english_fallback(w)


@_one_at_a_time(lambda client, club: "all")
async def _lake_area(client: httpx.AsyncClient, club: locations.Club) -> dwd_warnings.LakeArea | None:
    if run.lake_areas is None or time.monotonic() - run.lake_areas[0] > LAKE_AREAS_CACHE_SECONDS:
        try:
            areas = await dwd_warnings.fetch_lake_areas(client)
            if run.lake_areas is not None:
                same = _areas_print(areas) == _areas_print(run.lake_areas[1])
                run.lake_areas_note = (f"re-fetched, {len(areas)} unchanged" if same
                                       else f"re-fetched, changed ({len(areas)} areas, were {len(run.lake_areas[1])})")
            else:
                run.lake_areas_note = f"fetched, {len(areas)} areas"
            run.lake_areas = (time.monotonic(), areas)
        except (httpx.HTTPError, ValueError, KeyError) as e:
            # The areas hardly ever change: an older copy (kept_lake_areas) serves until DWD answers again.
            if run.lake_areas is None:
                run.lake_areas_note = f"DWD failed, none kept ({e!r})"
                raise
            age = (time.monotonic() - run.lake_areas[0]) / 3600
            run.lake_areas_note = f"DWD failed, kept copy {age:.0f} h old used ({e!r})"
    p = club.launch_point
    return dwd_warnings.lake_area_for(p.lon, p.lat, run.lake_areas[1])



def _areas_print(areas: list[dwd_warnings.LakeArea]) -> str:
    """A fingerprint of the areas: ids, names and shapes, in a fixed order."""
    import hashlib

    return hashlib.blake2b(repr(sorted((a.warncell_id, a.name, a.rings) for a in areas)).encode(), digest_size=16).hexdigest()


def kept_lake_areas(areas: list[dwd_warnings.LakeArea], age_seconds: float) -> None:
    """Hands over DWD's lake warning areas from an earlier run, loaded `age_seconds` ago: they are
    asked again only once LAKE_AREAS_CACHE_SECONDS have passed, and serve longer if DWD fails."""
    run.lake_areas = (time.monotonic() - age_seconds, areas)


def lake_areas_now() -> tuple[float, list[dwd_warnings.LakeArea]] | None:
    """The lake warning areas this process has, with their age in seconds, to keep for the next run."""
    return None if run.lake_areas is None else (time.monotonic() - run.lake_areas[0], run.lake_areas[1])


@_one_at_a_time(lambda client: "all")
async def _all_lake_warnings(client: httpx.AsyncClient) -> list[tuple[int, dwd_warnings.Warning]]:
    if run.lake_warnings is None or time.monotonic() - run.lake_warnings[0] > WARNINGS_CACHE_SECONDS:
        run.lake_warnings = (time.monotonic(), await dwd_warnings.fetch_lake_warnings(client))
    return run.lake_warnings[1]


def _local_service(club: locations.Club) -> dict:
    """Whose weather warnings count for the club's place, and whether the app checked them."""
    source, name, url = LOCAL_WARNING_SERVICES.get(club.country, (None, None, None))
    return {"source": source, "service": name, "url": url, "checked": club.country in CHECKED_COUNTRIES}


@_one_at_a_time(lambda client, club: "ch" if club.country == "ch" else None)
async def _local_warnings(
    client: httpx.AsyncClient, club: locations.Club
) -> tuple[list[dwd_warnings.Warning], dict[str, dwd_warnings.EnglishText]]:
    """The weather warnings for the club's place from its country's service, with
    English texts where that service sends them (DWD's are looked up later)."""
    p = club.launch_point
    if club.country not in CHECKED_COUNTRIES:
        return [], {}
    if club.country == "at":
        return await geosphere_warnings.fetch(client, p.lon, p.lat)
    if club.country == "ch":
        if run.swiss_alerts is None or time.monotonic() - run.swiss_alerts[0] > WARNINGS_CACHE_SECONDS:
            run.swiss_alerts = (time.monotonic(), await meteoalarm.fetch(client, _now()))
        found = meteoalarm.for_point(run.swiss_alerts[1], p.lon, p.lat)
        return [a.warning for a in found], {a.warning.identifier: a.english for a in found if a.english}
    local = prepared.local_warnings.get(club.id)
    if local is None:
        local = await dwd_warnings.fetch_local_warnings(client, p.lon, p.lat)
    return local, {}


def _lake_cell_warnings(club: locations.Club) -> list[dwd_warnings.Warning]:
    """The warnings of the lake's own warn area ("gemeindefreies Gebiet Starnberger See") for a club
    on its shore, when the run read them (decision 0130, owner 20 Dec 2026): the water it rows on.
    The card names the area, as for the town's own warnings."""
    if club.country != "de" or (cells := prepared.lake_cell_warnings.get(club.lake_id)) is None:
        return []
    return list(cells[0])


async def _warnings(client: httpx.AsyncClient, club: locations.Club, now: datetime) -> tuple[dict, list]:
    """The warnings block for the app and the warnings that count for the hourly light.

    If DWD (or GeoSphere) cannot be reached the block says so ("unavailable"), so
    the app never shows "no warning" without having checked. Outside Germany DWD
    has no local warnings: Austrian places get GeoSphere's, elsewhere only the
    lake warning (Lake Constance) is read and `local` says the place's own
    service was not checked.
    """
    cached = run.warnings.get(club.id)
    if cached and time.monotonic() - cached[0] < WARNINGS_CACHE_SECONDS:
        return cached[1]
    try:
        area = await _lake_area(client, club)
        lake = []
        if area is not None:
            lake = [w for cell, w in await _all_lake_warnings(client) if cell == area.warncell_id]
        local, own_english = await _local_warnings(client, club)
        local = local + _lake_cell_warnings(club)
    except (httpx.HTTPError, ValueError, KeyError) as e:
        kept = _kept_warnings(club.id, now)
        logging.getLogger(__name__).warning(
            "Warnings unavailable for %s: %r%s", club.id, e,
            f" (showing the check from {kept[0]['checkedAt']})" if kept else "",
        )
        result = kept or ({"status": "unavailable", "lakeArea": None, "items": [], "local": _local_service(club)}, [])
        # Retried in a minute; when the outage rule did not send it (DWD or the network is
        # down), not again in this run: the other-model forecasts reuse this answer.
        again = WARNINGS_CACHE_SECONDS if outage.is_down(e) else 60
        run.warnings[club.id] = (time.monotonic() - WARNINGS_CACHE_SECONDS + again, result)
        return result
    english = await _english_texts(client) if lake or any(w.source == "dwd" for w in local) else {}
    english = {**english, **own_english}
    items = [_warning_json(w, _english_for(w, english), club=club) for w in lake + local]
    if club.id in SAMPLE_WARNING_CLUBS and area is not None:
        sample = _sample_warning(area.name, now)
        lake.append(sample)
        items.insert(0, _warning_json(sample, _SAMPLE_ENGLISH, sample=True, club=club))
    elif club.id in SAMPLE_WARNING_CLUBS and club.country in CHECKED_COUNTRIES:
        # Without a DWD lake area (Austria, Switzerland): a made-up thunderstorm warning from the place's own service.
        sample = _sample_local_warning(club, now)
        local.append(sample)
        items.insert(0, _warning_json(sample, _SAMPLE_LOCAL_ENGLISH, sample=True, club=club))
    if club.id in SAMPLE_FROST_CLUBS and club.country in CHECKED_COUNTRIES:
        sample = _sample_frost_warning(club, now)
        local.append(sample)
        items.append(_warning_json(sample, _SAMPLE_FROST_ENGLISH, sample=True, club=club))
    current = [w for w in lake + local if w.expires is None or w.expires > now]
    block = {"status": "ok", "lakeArea": None if area is None else area.name, "items": items, "local": _local_service(club)}
    if area is not None:
        # Only some of DWD's lake areas have storm lights on the shore; the app explains them only there.
        block["shoreLights"] = dwd_warnings.has_shore_lights(area.warncell_id)
        # When they run, so the card can say they are off in winter; left out where unknown.
        if season := dwd_warnings.shore_lights_season(area.warncell_id):
            block["shoreLightsSeason"] = season
    block["checkedAt"] = now.replace(microsecond=0).isoformat()
    result = (block, current)
    run.warnings[club.id] = (time.monotonic(), result)
    before = prepared.last_warnings.get(club.id)
    prepared.last_warnings[club.id] = (now, block, current, None if before is None else now - before[0])
    return result


# How long a club's last good warnings check stands in when DWD (or GeoSphere,
# MeteoAlarm) fails. Before, one failed answer turned the card into "Warnings
# could not be loaded" while a storm gust warning was out for the same town
# (owner's screenshot, MRC 1880, 17 Nov 2026 14:38 CET); the card now shows the
# warnings from that check, with its time, and drops those that have ended.
KEPT_WARNINGS_MAX_AGE = timedelta(hours=3)
# A club checked only in the all-clubs runs (every 6 h) keeps its last check until one
# hour past its next one, at most KEPT_WARNINGS_LONGEST: on 29 Nov 2026 (10:00 UTC) a
# failed DWD check left 606 clubs without warnings, their last check being 6 h old.
KEPT_WARNINGS_LONGEST = timedelta(hours=7)


def _kept_warnings(club_id: str, now: datetime) -> tuple[dict, list] | None:
    """The club's last good warnings block, with the warnings ended since left out; None when there is
    none or it is older than KEPT_WARNINGS_MAX_AGE."""
    kept = prepared.last_warnings.get(club_id)
    if kept is None:
        return None
    checked, block, current = kept[:3]
    every = kept[3] if len(kept) > 3 else None  # time between the club's last two checks
    longest = KEPT_WARNINGS_MAX_AGE if every is None else min(KEPT_WARNINGS_LONGEST, max(KEPT_WARNINGS_MAX_AGE, every + timedelta(hours=1)))
    if now - checked > longest:
        return None

    def ended(expires: str | None) -> bool:
        return expires is not None and datetime.fromisoformat(expires) <= now

    items = [i for i in block["items"] if not ended(i.get("expires"))]
    still = [w for w in current if w.expires is None or w.expires > now]
    return {**block, "items": items, "checkedAt": checked.replace(microsecond=0).isoformat()}, still


@_one_at_a_time(lambda client, lake, today: lake.id)
async def _air_days(client: httpx.AsyncClient, lake: locations.Lake, today: date) -> list[ice.DayTemperature] | None:
    """The lake's daily mean air temperatures (92 days back, 7 ahead), loaded once a day; None when unavailable."""
    cached = prepared.ice_temps.get(lake.id)
    if cached and cached[0] == today:
        return cached[1]
    if time.monotonic() < run.air_days_paused_until:
        return None
    try:
        daily = await open_meteo.fetch_daily_mean(client, lake.center.lat, lake.center.lon)
    except (httpx.HTTPError, ValueError, KeyError) as e:
        logging.getLogger(__name__).warning("Daily air temperatures unavailable for %s: %r", lake.id, e)
        run.air_days_failed += 1
        if run.air_days_failed >= 2:
            run.air_days_paused_until = time.monotonic() + AIR_DAYS_PAUSE
            logging.getLogger(__name__).warning("Daily air temperatures paused for %d s", AIR_DAYS_PAUSE)
        return None
    run.air_days_failed = 0
    temps = [ice.DayTemperature(d, t) for d, t in daily]
    prepared.ice_temps[lake.id] = (today, temps)
    return temps


async def _ice(
    client: httpx.AsyncClient, lake: locations.Lake, water_c: float | None, now: datetime, estimated_water_c: float | None = None
) -> ice.IceEstimate | None:
    """The ice estimate for the lake; None when the air temperatures cannot be loaded.

    Without a station, `estimated_water_c` (the satellite reading carried
    forward) restarts the model today, like a measurement, but the estimate
    stays marked "model".
    """
    today = now.astimezone(LOCAL).date()
    if ice.out_of_season(today):
        return ice.IceEstimate(ice.OPEN, None, water_c, "season", None, [])
    if lake.kind != "river" and water_c is not None and water_c > ice.WARM_WATER_C:
        return ice.IceEstimate(ice.OPEN, None, water_c, "measured", None, [])
    temps = await _air_days(client, lake, today)
    if temps is None:
        return None
    if lake.kind == "river":
        return ice.river(temps, today)
    if water_c is None and estimated_water_c is not None:
        estimate = ice.simulate(temps, today, lake.mean_depth_m, estimated_water_c)
        estimate = replace(estimate, basis="model")
    else:
        estimate = ice.simulate(temps, today, lake.mean_depth_m, water_c)
    return ice.with_satellite(estimate, prepared.satellite_ice.get(lake.id, []), today)


def _filled(picked: list[open_meteo.ForecastHour], auto: list[open_meteo.ForecastHour]) -> list[open_meteo.ForecastHour]:
    """The picked model's hours, with every value it does not give (past its reach,
    or a variable it lacks) taken from the automatic chain."""
    by_time = {h.time: h for h in picked}
    out = []
    for a in auto:
        p = by_time.get(a.time)
        if p is None:
            out.append(a)
            continue
        out.append(replace(a, **{f.name: getattr(p, f.name) for f in fields(a) if getattr(p, f.name) is not None}))
    return out


@_one_at_a_time(lambda client, station, now: station.key)
async def _water(
    client: httpx.AsyncClient, station: water_stations.Station, now: datetime
) -> tuple[gkd.WaterTemperature | None, list[gkd.WaterTemperature]]:
    """The station's newest reading and hourly history. GKD sometimes fails a
    request, so it is tried twice, then the last good reading stands in while
    it is younger than gkd.MAX_AGE. Clubs and lake views that read the same
    station share one answer, and a page GKD's firewall rejected is not asked
    again for GKD_REJECTED_PAUSE: from the same runner it only wastes time
    (the 5 Nov 2026 run timed out on such retries)."""
    counts = run.water_counts.setdefault(station.network, WaterCounts())
    counts.asked.add(station.key)
    cached = run.water.get(station.key)
    if cached and time.monotonic() - cached[0] < WATER_CACHE_SECONDS:
        water, history = cached[1]
        if water is not None and now - water.time <= gkd.MAX_AGE:
            return water, history
    got = await _ask_station(client, station, now, counts)
    if got is not None:
        return got
    saved = prepared.last_water.get(station.key)
    if saved and now - saved[0].time <= gkd.MAX_AGE:
        counts.readings[station.key] = saved[0].time
        counts.kept.add(station.key)
        return saved
    return None, []


async def _ask_station(
    client: httpx.AsyncClient, station: water_stations.Station, now: datetime, counts: WaterCounts
) -> tuple[gkd.WaterTemperature, list[gkd.WaterTemperature]] | None:
    """Asks the station, twice when the first try fails and the outage rule allows it; None without a reading."""
    for attempt in (1, 2):
        if _held_back(station, counts, attempt):
            return None
        counts.requests[station.key] = counts.requests.get(station.key, 0) + 1
        try:
            water, history = await _fetch_station(client, station, now)
        except (httpx.HTTPError, ValueError) as e:
            if _give_up(station, counts, attempt, e):
                return None
            if attempt == 1:
                await timing.asleep("gkd retry", 2)
            continue
        if water is not None:
            prepared.last_water[station.key] = (water, history)
            run.water[station.key] = (time.monotonic(), (water, history))
            counts.readings[station.key] = water.time
            counts.failed.discard(station.key)
            return water, history
        run.failed_at[station.key] = time.monotonic()
        counts.failed.add(station.key)
        return None  # the station has gone quiet; an older reading would be older still
    run.failed_at[station.key] = time.monotonic()  # both tries failed
    counts.failed.add(station.key)
    return None


def _held_back(station: water_stations.Station, counts: WaterCounts, attempt: int) -> bool:
    """Whether the station is not asked now: its page was rejected by GKD's firewall lately, or it failed lately."""
    if run.gkd_rejected_until.get(station.key, 0.0) > time.monotonic():
        if attempt == 1:
            counts.paused.add(station.key)
        return True
    if _failed_recently(station.key):
        if attempt == 1:
            counts.after_failure.add(station.key)
        return True
    return False


async def _fetch_station(client: httpx.AsyncClient, station: water_stations.Station, now: datetime):
    if station.network == "pegelonline":
        return await pegelonline.fetch_recent(client, station.id, now)
    if station.network == "bafu":
        return await bafu.fetch_recent(client, station.id, now)
    return await gkd.fetch_recent(client, station.id, now, station.kind)


def _give_up(station: water_stations.Station, counts: WaterCounts, attempt: int, e: Exception) -> bool:
    """After a failed try: whether to stop asking (a firewall rejection, or the outage rule takes over)."""
    logging.getLogger(__name__).warning("%s failed for %s (try %d): %r", station.network, station.id, attempt, e)
    if isinstance(e, gkd.Rejected):
        run.gkd_rejected_until[station.key] = time.monotonic() + GKD_REJECTED_PAUSE
        counts.failed.add(station.key)
        return True
    status = e.response.status_code if isinstance(e, httpx.HTTPStatusError) else None
    if not outage.own_retry(e, status):  # the outage rule takes over: no second try
        run.failed_at[station.key] = time.monotonic()
        counts.failed.add(station.key)
        return True
    return False


@_get("/clubs/{club_id}/forecast")
async def club_forecast(club_id: str) -> dict:
    return await _club_forecast(club_id, None)


@_get("/clubs/{club_id}/models/{model_id}/forecast")
async def club_forecast_with_model(club_id: str, model_id: str) -> dict:
    """The forecast with a model the user picked (a hidden test in the app)."""
    club = _locations.clubs.get(club_id)
    picked = None if club is None else weather_models.choice(club.launch_point.lat, club.launch_point.lon, model_id)
    if club is None or picked is None or not offers_choices(club):
        raise Unavailable(status_code=404, detail="no such model for this club")
    return await _club_forecast(club_id, picked)


async def _club_forecast(club_id: str, picked: weather_models.Choice | None) -> dict:
    club = _locations.clubs.get(club_id)
    if club is None:
        raise Unavailable(status_code=404, detail="unknown club")
    now = _now()
    inputs = await _club_inputs(club, picked, now)
    return build_club_forecast(club, _locations.lakes[club.lake_id], inputs, picked, now)


async def _club_inputs(club: locations.Club, picked: weather_models.Choice | None, now: datetime) -> ClubInputs:
    """Loads a club's inputs: from api.prepared or the short cache where there, else from the sources."""
    lake = _locations.lakes[club.lake_id]
    station = water_stations.for_club(club, lake)
    async with httpx.AsyncClient(verify=tls.context()) as client:
        weather, water, water_history, outlook = await _club_weather_and_water(client, club, station, now)
        if picked is not None:
            weather = await _picked_weather(client, club, picked, weather)
        warnings_block, warnings = await _warnings(client, club, now)
        estimate, water_model_c, ice_estimate, air_days = await _water_estimates(client, lake, water, now)
        gauge = river.gauge_for(club.id) if lake.kind == "river" else None
        readings = await _gauge_readings(client, gauge) if gauge else None
        # Lakes lowered on purpose (Forggensee in winter): the level from the lake's gauge.
        level_lake = lake_level.for_lake(lake.id) if lake.kind == "lake" else None
        levels = await _lake_levels(client, level_lake) if level_lake else None
    return ClubInputs(weather, outlook, station, water, water_history, warnings_block, warnings, estimate, water_model_c,
                      ice_estimate, air_days, gauge, readings, level_lake, levels, _loaded_lake_weather(lake.id),
                      weather_from_dwd=club.id in prepared.weather_from_dwd)


async def _club_weather_and_water(client: httpx.AsyncClient, club: locations.Club, station, now: datetime) -> tuple:
    """The club's weather, water reading and history, and outlook: from the short cache, api.prepared or the sources."""
    club_id = club.id
    cached = run.forecasts.get(club_id)
    if cached and time.monotonic() - cached[0] < CACHE_SECONDS:
        return cached[1]
    weather = prepared.weather.pop(club_id, None)
    if weather is None:
        try:
            weather = await open_meteo.fetch(client, club.launch_point.lat, club.launch_point.lon, hours=FETCH_HOURS)
        except httpx.HTTPError as e:
            logging.getLogger(__name__).warning("Open-Meteo unavailable for %s: %r", club_id, e)
            raise Unavailable(status_code=503, detail="weather service unavailable, try again shortly") from e
    water, water_history = None, []
    if station:
        water, water_history = await _water(client, station, now)
    # Yesterday and the next 7 days for the charts; the forecast works without it.
    if club_id in prepared.outlook:
        outlook = prepared.outlook.pop(club_id)
    else:
        try:
            outlook = await open_meteo.fetch_outlook(client, club.launch_point.lat, club.launch_point.lon)
        except httpx.HTTPError:
            outlook = None
    run.forecasts[club_id] = (time.monotonic(), (weather, water, water_history, outlook))
    return weather, water, water_history, outlook


async def _picked_weather(client: httpx.AsyncClient, club: locations.Club, picked: weather_models.Choice, weather: list) -> list:
    """The weather from the model the user picked, its gaps filled from the usual `weather`."""
    key = f"{club.id}@{picked.id}"
    cached = run.forecasts.get(key)
    if cached and time.monotonic() - cached[0] < CACHE_SECONDS:
        return cached[1]
    other = prepared.weather.pop(key, None)
    if other is None:
        try:
            other = await open_meteo.fetch(client, club.launch_point.lat, club.launch_point.lon, hours=FETCH_HOURS, models=picked.id)
        except httpx.HTTPError as e:
            raise Unavailable(status_code=503, detail="weather service unavailable, try again shortly") from e
    weather = _filled(other, weather)
    run.forecasts[key] = (time.monotonic(), weather)
    return weather


async def _water_estimates(client: httpx.AsyncClient, lake: locations.Lake, water, now: datetime) -> tuple:
    """Without a station reading: the satellite estimate, else (lakes) the estimate from the air alone, all year;
    then the ice estimate, and the air days for the water forecast (lakes only, a river's water comes from upstream)."""
    estimate = None
    if water is None and prepared.satellite_water.get(lake.id):
        today = now.astimezone(LOCAL).date()
        temps = await _air_days(client, lake, today)
        estimate = water_estimate.estimate(prepared.satellite_water[lake.id], temps or [], today)
    water_model_c = None
    if water is None and estimate is None and lake.kind == "lake":
        today = now.astimezone(LOCAL).date()
        water_model_c = water_estimate.from_air(await _air_days(client, lake, today) or [], today)
    ice_estimate = await _ice(client, lake, water.celsius if water else None, now, estimate.celsius if estimate else None)
    air_days = await _air_days(client, lake, now.astimezone(LOCAL).date()) if lake.kind == "lake" else None
    return estimate, water_model_c, ice_estimate, air_days


def _loaded_lake_weather(lake_id: str) -> list | None:
    """The lake view's point forecasts where the publish job or the short cache has them."""
    if (primed := prepared.lake_weather.get(lake_id)) is not None:
        return primed
    cached = run.lake_views.get(lake_id)
    if cached and time.monotonic() - cached[0] < CACHE_SECONDS:
        return cached[1][0]
    return None


def _nearby(club: locations.Club, lake_weather: list | None, water_c: float | None, now: datetime) -> dict:
    """The water within 1 km of the launch point, per hour (lake_view.nearby_water); {} without a lake view."""
    rings = outlines.load(club.lake_id)
    if not lake_weather or not rings:
        return {}
    try:
        grid = lake_grid(club.lake_id, rings)
    except Exception:  # a broken outline must not stop the club's forecast
        return {}
    key = (club.lake_id, id(lake_weather), len(lake_weather), club.launch_point.lat, club.launch_point.lon, water_c,
           now.replace(minute=0, second=0, microsecond=0), SAMPLE_LAKE_WIND)
    if (entry := run.nearby.get(key)) is not None and entry[0] is lake_weather:
        return entry[1]
    weather = [_from_now(w, now) for w in lake_weather]
    if SAMPLE_LAKE_WIND:
        weather = _sample_wind(weather)
    if len(weather) != len(grid.samples):
        return {}
    found = lake_view.nearby_water(grid, weather, (club.launch_point.lat, club.launch_point.lon), lake_view.Water(water_c))
    if len(run.nearby) > 64:
        run.nearby.clear()
    run.nearby[key] = (lake_weather, found)  # holding the list keeps its id from being reused
    return found


# Clubs sharing a launch point, and each club's forecasts with other weather models, reuse it.


def build_club_forecast(
    club: locations.Club, lake: locations.Lake, inputs: ClubInputs, picked: weather_models.Choice | None, now: datetime
) -> dict:
    """A club's forecast JSON from its inputs; no network (club_forecast.ClubForecasts, with the nearby water).
    _nearby is looked up at each call, so a test can still replace it."""
    return ClubForecasts(lambda *where: _nearby(*where)).build(club, lake, inputs, picked, now)


async def club_inputs(club: locations.Club) -> tuple[ClubInputs, datetime]:
    """A club's inputs and the time they are for, as club_forecast loads them (the publish job)."""
    now = _now()
    return await _club_inputs(club, None, now), now


def _plain_json(x):
    """The forecast as plain JSON types (plain_json.plain). FastAPI's jsonable_encoder gave the
    same and was about 10 % of an all-clubs run (profile, 29 Nov 2026)."""
    return plain_json.plain(x)


def club_forecasts_json(task: list[tuple]) -> list[tuple[str, dict | None, str | None, float, float]]:
    """build_club_forecast's JSON for (club id, inputs, now) entries, or what went wrong, with the
    seconds and CPU seconds each took; for a
    worker process (the publish job). Clubs of one lake go together, so their lake weather
    travels once and the nearby-water cache works as in one process."""
    out = []
    for club_id, inputs, now in task:
        club = _locations.clubs[club_id]
        t0, c0 = time.monotonic(), time.process_time()  # each club's own time, for the timing logs
        try:
            body = build_club_forecast(club, _locations.lakes[club.lake_id], inputs, None, now)
            row = (club_id, _plain_json(body), None)
        except Unavailable as e:
            row = (club_id, None, f"HTTP {e.status_code} {str(e.detail)[:120]}")
        except Exception as e:  # one broken club must not stop the others
            row = (club_id, None, f"{type(e).__name__}: {e}")
        out.append((*row, time.monotonic() - t0, time.process_time() - c0))
    return out


def _sample_wind(weather: list[list]) -> list[list]:
    wind_from, speed, gusts = (float(v) for v in SAMPLE_LAKE_WIND.split(","))
    return [[replace(h, wind_from_deg=wind_from, wind_speed_ms=speed, wind_gust_ms=gusts) for h in w] for w in weather]


@_get("/lakes/{lake_id}/view")
async def lake_view_forecast(lake_id: str) -> dict:
    """Conditions across the whole lake, hour by hour, for the app's lake view (see lake_view.py)."""
    return build_lake_view(await lake_view_inputs(lake_id))


class LakeViewInputs(NamedTuple):
    """What a lake view is built from (lake_view_inputs loads it; build_lake_view needs no network).
    A plain tuple in this order works too (the publishing job hands them to helper processes)."""

    lake_id: str
    grid: lake_view.Grid
    weather: list
    warnings: list
    water_c: float | None
    now: datetime
    # The network of the station that measured water_c, for the credits.
    water_network: str | None = None
    # Per part of the lake, the shore towns' warnings (decision 0130); `warnings` then hold for the whole lake.
    zone_warnings: list | None = None


def _nearest_zone(grid: lake_view.Grid, point: locations.Point) -> int:
    """The part of the lake whose water cell lies nearest to `point`."""
    if not grid.points:
        return 0
    k = math.cos(math.radians(point.lat))
    i = min(range(len(grid.points)),
            key=lambda j: ((grid.points[j][0] - point.lon) * k) ** 2 + (grid.points[j][1] - point.lat) ** 2)
    return grid.zone_of[i]


def lake_warnings(lake_id: str, grid: lake_view.Grid, clubs: list, first: list) -> tuple[list, list | None]:
    """The lake view's warnings for the whole lake and per part (decision 0130, owner 20 Dec 2026).

    `first`: the warnings of the lake's first club (DWD's lake warnings are per lake area, so they
    hold for the whole lake). Local warnings come from the lake's own warn cells when the run found
    them (prepared.lake_cell_warnings: the water's own cell for the whole lake, the shore towns per
    part). Without those, each club's own local warnings count for its part of the lake, for the
    clubs whose warnings the run has; before, the first club's held for the whole lake."""
    whole = [w for w in first if w.kind == "lake"]
    if (cells := prepared.lake_cell_warnings.get(lake_id)) and len(cells[1]) == len(grid.zones):
        return whole + list(cells[0]), [list(part) for part in cells[1]]
    parts: list[list] = [[] for _ in grid.zones]
    for i, club in enumerate(clubs):
        local = [w for w in first if w.kind != "lake"] if i == 0 else prepared.local_warnings.get(club.id)
        if local:
            parts[_nearest_zone(grid, club.launch_point)].extend(local)
    return whole, parts


async def lake_view_inputs(lake_id: str) -> LakeViewInputs:
    """What a lake view is built from (build_lake_view's arguments): its grid, weather, warnings and water."""
    lake = _locations.lakes.get(lake_id)
    rings = outlines.load(lake_id) if lake else None
    if lake is None or rings is None:
        raise Unavailable(status_code=404, detail="no outline for this lake")
    grid = lake_grid(lake_id, rings)
    clubs = _locations.clubs_on(lake_id)
    station = water_stations.for_lake(lake, clubs)
    now = _now()
    async with httpx.AsyncClient(verify=tls.context()) as client:
        cached = run.lake_views.get(lake_id)
        if cached and time.monotonic() - cached[0] < CACHE_SECONDS:
            weather, water = cached[1]
        elif (primed := prepared.lake_weather.pop(lake_id, None)) is not None:
            weather = primed
            water = (await _water(client, station, now))[0] if station else None
            run.lake_views[lake_id] = (time.monotonic(), (weather, water))
        else:
            try:
                weather = await open_meteo.fetch_many(
                    client, [(lat, lon) for lon, lat in grid.samples], hourly=open_meteo.LAKE_HOURLY
                )
            except httpx.HTTPError as e:
                body = e.response.text[:300] if isinstance(e, httpx.HTTPStatusError) else ""
                logging.getLogger(__name__).warning("Open-Meteo failed for lake view %s: %r %s", lake_id, e, body)
                raise Unavailable(status_code=503, detail="weather service unavailable, try again shortly") from e
            water = (await _water(client, station, now))[0] if station else None
            run.lake_views[lake_id] = (time.monotonic(), (weather, water))
        first = (await _warnings(client, clubs[0], now))[1] if clubs else []
    network = station.network if water is not None and station is not None else None
    warnings, zone_warnings = lake_warnings(lake_id, grid, clubs, first)
    return LakeViewInputs(lake_id, grid, weather, warnings, water.celsius if water else None, now, network, zone_warnings)


def lake_view_json(inputs: LakeViewInputs) -> tuple[dict | None, str | None]:
    """build_lake_view's JSON as the API would send it, or what went wrong; for a worker process."""
    try:
        # build_lake_view gives plain JSON types already (tests/test_lake_view.py checks it), so
        # jsonable_encoder, a third of a view's time, is left out.
        return build_lake_view(inputs), None
    except Exception as e:  # one broken lake must not stop the others
        return None, f"{type(e).__name__}: {e}"


_LIGHT_DIGIT = {light: str(int(light)) for light in Light}


def build_lake_view(inputs: LakeViewInputs) -> dict:
    """The lake view's JSON from what lake_view_forecast loaded, without any network,
    so the publishing job can build several lake views at once on separate cores."""
    lake_id, grid, weather, warnings, water_c, now, water_network, zone_warnings = LakeViewInputs(*inputs)
    lake = _locations.lakes[lake_id]
    clubs = _locations.clubs_on(lake_id)
    weather = [_from_now(w, now) for w in weather]
    sample = bool(SAMPLE_LAKE_WIND)
    if sample:
        weather = _sample_wind(weather)
    hours = lake_view.lake_hours(grid, weather, lake_view.LakeWarnings(warnings, zone_warnings), water_c)
    return {
        "lakeId": lake.id,
        "name": lake.name,
        "kind": lake.kind,
        "section": _section_json(lake, full=True),
        "generatedAt": now.replace(microsecond=0).isoformat(),
        "sample": sample,
        # The lake view's weather is Open-Meteo's; its warnings are those of the lake's first club (lake_view_inputs).
        "attribution": place_credits(PlaceSources(
            country=clubs[0].country if clubs else lake.country,
            water_kind=lake.kind,
            has_outline=True,
            water_network=water_network,
        )),
        # The measured water the lights used; the app lowers its own wind limits
        # with it and draws the shore blue in cold water.
        "waterC": round(water_c, 1) if water_c is not None else None,
        "grid": {
            "south": round(grid.south, 6),
            "west": round(grid.west, 6),
            "dLat": grid.d_lat,
            "dLon": grid.d_lon,
            "cols": grid.cols,
            "rows": grid.rows,
            "cellM": round(grid.cell_m),
            "cells": grid.cells,
            "cellPoint": grid.nearest,
            "cellZone": grid.zone_of,
        },
        "zones": grid.zones,
        "outline": [[[x, y] for x, y in ring] for ring in grid.outline],
        "points": [{"lat": round(lat, 5), "lon": round(lon, 5)} for lon, lat in grid.samples],
        "clubs": [{"id": c.id, "shortName": c.short_name, "launchPoint": _point(c.launch_point)} for c in clubs],
        "hours": [
            {
                "time": h.time.isoformat(),
                "lakeWide": {
                    "light": h.lake_wide_light.name.lower(),
                    "reasons": _reasons_json(h.lake_wide, h.warning_topic),
                },
                # Per part of the lake, its shore towns' warnings, only in hours that have one (decision 0130).
                **({"zoneWide": [
                    {"light": max((light for _, light in z), default=Light.GREEN).name.lower(), "reasons": _reasons_json(z, t)}
                    for z, t in zip(h.zone_wide, h.zone_warning_topic, strict=True)
                ]} if h.zone_wide else {}),
                # One digit per water cell: 0 green, 1 amber, 2 red.
                "lights": "".join(map(_LIGHT_DIGIT.__getitem__, h.lights)),
                # Waves in whole millimetres, so the maps can blend them finely: in whole centimetres a
                # lake of cells at "15 cm" against a 0.15 m limit drew boxy amber (owner, 26 Nov 2026).
                "wavesMm": [round(w * 1000) for w in h.waves_m],
                # "other": the light from fog, thunderstorms, heavy rain and hail at the point,
                # 0 green to 2 red; "visM", "storm" (thunderstorm light), "rainMm" and "hail"
                # say which of them sets it, for the tapped spot's values.
                "wind": [
                    {
                        "speedMs": w.wind_speed_ms,
                        "gustMs": w.wind_gust_ms,
                        "fromDeg": w.wind_from_deg,
                        "other": int(other),
                        "visM": None if w.visibility_m is None else round(w.visibility_m),
                        "storm": int(_thunderstorm(w)),
                        "rainMm": None if w.precipitation_mm is None else round(w.precipitation_mm, 1),
                        "hail": w.weather_code in HAIL_CODES,
                    }
                    for w, other in zip(h.wind, h.point_other or [Light.GREEN] * len(h.wind), strict=True)
                ],
                "zones": [
                    {"light": light.name.lower(), "maxWaveM": round(wave, 2)}
                    for light, wave in zip(h.zone_lights, h.zone_max_wave_m, strict=True)
                ],
            }
            for h in hours
        ],
    }

