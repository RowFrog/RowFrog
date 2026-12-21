"""A club's forecast from its inputs: the use case, without the web framework or the network.

Moved out of api.py (review finding A1, coding guideline Architecture): build_club_forecast
turns a club's loaded inputs (weather, water, warnings, ice, river or lake level) into the
forecast JSON the app and the website read. api.py loads the inputs, serves the result and
re-exports these names, so callers and tests that use api.<name> keep working.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from . import ice, lake_level, lake_view, locations, outlines, river, water_estimate, water_stations, weather_models
from .errors import Unavailable
from .forecast import LOCAL, Around, RowingHour, rowing_forecast
from .score import Light
from .sources import fog_blend, gkd
from .sun import sun_days

# Hours of forecast the app gets, from the current hour.
FORECAST_HOURS = 48


# When the 48 hours end in the night, the table finishes that night (owner's option B,
# 12 Nov 2026): up to this many more hours, from the chain's next, coarser model (ICON-EU).
NIGHT_TAIL_HOURS = 18


# The Commission's legal notice for changed Copernicus Service information (Copernicus Land
# Monitoring Service products): 'Contains modified Copernicus Service information [Year]'
# (https://ewds.climate.copernicus.eu/licences/ec-sentinel; decision 0109). The apps show
# a credit's " · " parts one by one, the notice in German as BKG's translation words it.
SERVICE_NOTICE = "Contains modified Copernicus Service information {year}"


# Added to the credits when the ice tile used the Copernicus Lake Ice Extent map, and on the
# satellite card's ice map.
ICE_CREDIT = "Ice: Copernicus Land Monitoring Service (Lake Ice Extent)"


# Added to the credits when the forecast carries a satellite water estimate.
SATELLITE_WATER_CREDIT = {
    "copernicus-lswt": "Water temperature estimate: Copernicus Land Monitoring Service (Lake Surface Water Temperature)",
    "landsat": "Water temperature estimate: Landsat courtesy of the U.S. Geological Survey",
}


# The credit lines (owner, 21 Dec 2026: each place names only the sources its own data comes from).
# Every text in a *_CREDIT constant gets German in the app's table; scripts/check_translations.py and
# scripts/build_web.py read them from here.
WEATHER_CREDIT = {
    "open-meteo": "Weather: Deutscher Wetterdienst (DWD) via Open-Meteo, CC BY 4.0",
    # The DWD ladder (decision 0096): DWD's own files, read on the Pi.
    "dwd": "Weather: Deutscher Wetterdienst (DWD), CC BY 4.0",
}


# Visibility is a blend with ECMWF IFS visibility from Open-Meteo (fog_blend, decision 0106).
VISIBILITY_CREDIT = "Visibility: with ECMWF IFS via Open-Meteo, CC BY 4.0"


# With the DWD ladder the outlook's UV index still comes from Open-Meteo (DWD has none).
UV_CREDIT = "UV index: via Open-Meteo, CC BY 4.0"


# Who issues the warnings, by the club's country (api.LOCAL_WARNING_SERVICES).
WARNING_CREDIT = {
    "de": "Warnings: Deutscher Wetterdienst (DWD), CC BY 4.0",
    "at": "Warnings: GeoSphere Austria, CC BY 4.0",
    "ch": "Warnings: MeteoSwiss, via MeteoAlarm (EUMETNET)",
}


OUTLINE_CREDIT = {
    "lake": "Lake outlines: © OpenStreetMap contributors, ODbL",
    "river": "River outlines: © OpenStreetMap contributors, ODbL",
}


# By the network of the station that measured the water temperature.
WATER_STATION_CREDIT = {
    "gkd": "Water temperature: Gewässerkundlicher Dienst Bayern (LfU), CC BY 4.0",
    "pegelonline": "Water temperature: PEGELONLINE, Wasserstraßen- und Schifffahrtsverwaltung des Bundes (WSV), DL-DE Zero 2.0",
    "bafu": "Water temperature: Bundesamt für Umwelt BAFU (Swiss Federal Office for the Environment), via api.existenz.ch",
}


RIVER_LEVEL_CREDIT = "River level: WSV PEGELONLINE, DL-DE Zero 2.0"


# lake_level.ATTRIBUTION with its topic, written out so the scripts above find it.
LAKE_LEVEL_CREDIT = "Lake level: Gewässerkundlicher Dienst Bayern, CC BY 4.0"


@dataclass(frozen=True)
class PlaceSources:
    """Where a place's data came from, for its credit lines."""

    country: str
    water_kind: str  # "lake" or "river"
    has_outline: bool
    weather_from_dwd: bool = False
    visibility_blend: bool = False
    has_outlook: bool = False
    water_network: str | None = None  # the station's network when the water temperature was measured


def place_credits(place: PlaceSources) -> list[str]:
    """The credit lines for the weather, warnings, outline and measured water of one club or lake."""
    lines = [WEATHER_CREDIT["dwd" if place.weather_from_dwd else "open-meteo"]]
    if place.visibility_blend:
        lines.append(VISIBILITY_CREDIT)
    if place.weather_from_dwd and place.has_outlook:
        lines.append(UV_CREDIT)
    if place.country in WARNING_CREDIT:
        lines.append(WARNING_CREDIT[place.country])
    if place.has_outline:
        lines.append(OUTLINE_CREDIT.get(place.water_kind, OUTLINE_CREDIT["lake"]))
    if place.water_network in WATER_STATION_CREDIT:
        lines.append(WATER_STATION_CREDIT[place.water_network])
    return lines


def _from_now(weather: list, now: datetime, hours: int = FORECAST_HOURS) -> list:
    """The forecast from the current hour on; stored forecasts can be a few hours old."""
    hour = now.replace(minute=0, second=0, microsecond=0)
    return [h for h in weather if h.time >= hour][:hours]


def finish_night(hours: list[RowingHour], lat: float, lon: float, table_hours: int = FORECAST_HOURS) -> list[RowingHour]:
    """The first `table_hours` hours and, when they end in the night, the rest of that night:
    the hours after them that are dark all through, up to the one the sun rises in. So the
    table's last night line reads "17–07" instead of stopping at the 48th hour."""
    table = hours[:table_hours]
    rest = hours[table_hours:]
    if not table or not rest:
        return table
    days = sun_days(rest[0].weather.time, rest[-1].weather.time + timedelta(hours=1), lat, lon)
    for h in rest:
        start, end = h.weather.time, h.weather.time + timedelta(hours=1)
        if any(d.sunrise < end and d.sunset > start for d in days):
            break
        table.append(h)
    return table


def _section_width_m(lake: locations.Lake, rings) -> float | None:
    """A river section's mean width: its water area over its length."""
    if lake.section is None or not rings or not lake.section.length_km:
        return None
    lons = [x for ring in rings for x, _ in ring]
    lats = [y for ring in rings for _, y in ring]
    lon0, lat0 = (min(lons) + max(lons)) / 2, (min(lats) + max(lats)) / 2
    area = lake_view._water_area_m2([[lake_view._local(x, y, lon0, lat0) for x, y in ring] for ring in rings])
    return area / (lake.section.length_km * 1000)


def _utc(t: datetime) -> str:
    return t.astimezone(UTC).replace(microsecond=0).isoformat()


def _reasons_json(reasons: list[tuple[str, Light]], warning_topic: str | None) -> list[dict]:
    """The weather warning reason also says what the warning is about ("wind", "thunderstorm", ...)."""
    out = []
    for name, light in reasons:
        item = {"condition": name, "light": light.name.lower()}
        if name == "weather_warning" and warning_topic:
            item["topic"] = warning_topic
        out.append(item)
    return out


def _hour_json(h: RowingHour) -> dict:
    w = h.weather
    return {
        "time": w.time.isoformat(),
        "light": h.assessment.light.name.lower(),
        "reasons": _reasons_json(h.assessment.reasons, h.warning_topic),
        "windSpeedMs": w.wind_speed_ms,
        "windGustMs": w.wind_gust_ms,
        "windFromDeg": w.wind_from_deg,
        "waveHeightM": None if h.wave_height_m is None else round(h.wave_height_m, 2),
        "fetchM": None if h.fetch_m is None else round(h.fetch_m),
        "visibilityM": w.visibility_m,
        "temperatureC": w.temperature_c,
        "apparentTemperatureC": w.apparent_temperature_c,
        "humidityPct": w.humidity_pct,
        "dewPointC": w.dew_point_c,
        "pressureHpa": w.pressure_hpa,
        "cloudCoverPct": w.cloud_cover_pct,
        "cloudCoverLowPct": w.cloud_cover_low_pct,
        "cloudCoverMidPct": w.cloud_cover_mid_pct,
        "cloudCoverHighPct": w.cloud_cover_high_pct,
        "uvIndex": w.uv_index,
        "capeJkg": w.cape_jkg,
        "precipitationMm": w.precipitation_mm,
        "weatherCode": w.weather_code,
        "sunUp": h.sun_up,
    }


def _water_station_json(
    station: water_stations.Station | None, lake: locations.Lake | None = None, club: locations.Club | None = None
) -> dict | None:
    """Where the water temperature comes from, for the detail view: name, place, distance from the launch point
    and, for GKD, the station's page. The lake's own GKD station takes its place from locations.json."""
    if station is None:
        return None
    name, lat, lon = station.name, station.lat, station.lon
    if lake is not None and station.network == "gkd" and station.id == lake.gkd_water_temperature_station:
        name = name or lake.gkd_station_name
        if lat is None and lake.gkd_station_point is not None:
            lat, lon = lake.gkd_station_point.lat, lake.gkd_station_point.lon
    if name is None:
        return None
    point = None if lat is None or lon is None else locations.Point(lat=lat, lon=lon)
    distance_m = None if point is None or club is None else round(locations._distance_m(club.launch_point, point))
    url = None
    if station.network == "gkd":
        url = gkd.PAGE_URL.format(kind=gkd.KINDS.get(station.kind, "lakes"), station=station.id).removesuffix("/table")
    return {
        "network": station.network,
        "name": name,
        "lat": lat,
        "lon": lon,
        "distanceKm": station.distance_km if station.distance_km is not None else (None if distance_m is None else round(distance_m / 1000, 1)),
        "distanceM": distance_m,
        "url": url,
    }


def _water_estimate_json(e: water_estimate.WaterEstimate | None) -> dict | None:
    if e is None:
        return None
    r = e.reading
    return {
        "celsius": e.celsius,
        "basis": "satellite",
        "reading": {
            "source": r.source,
            # "landsat-8" / "landsat-9" for Landsat, None for Copernicus LSWT.
            "platform": r.platform,
            "date": r.day.isoformat(),
            # The ten days an LSWT reading averages; None for Landsat.
            "from": None if r.first is None else r.first.isoformat(),
            "to": None if r.last is None else r.last.isoformat(),
            "celsius": r.celsius,
        },
    }


def ice_credit(year: int) -> str:
    """The credit for the Copernicus Lake Ice Extent map, with the notice for its year."""
    return f"{ICE_CREDIT} · {SERVICE_NOTICE.format(year=year)}"


def _water_estimate_credit(estimate) -> str:
    """The satellite water estimate's credit; Copernicus' (LSWT, carried forward with the air
    temperatures, so changed) with the notice for its reading's year."""
    credit = SATELLITE_WATER_CREDIT[estimate.reading.source]
    if estimate.reading.source == "copernicus-lswt":
        return f"{credit} · {SERVICE_NOTICE.format(year=estimate.reading.day.year)}"
    return credit


def _club_credits(
    club: locations.Club, lake: locations.Lake, inputs: ClubInputs, picked: weather_models.Choice | None, has_outline: bool
) -> list[str]:
    """The club's credit lines: only the sources its own forecast used (the river or lake level's are added by build)."""
    lines = place_credits(PlaceSources(
        country=club.country,
        water_kind=lake.kind,
        has_outline=has_outline,
        weather_from_dwd=inputs.weather_from_dwd,
        visibility_blend=fog_blend.ifs_on(),
        has_outlook=bool(inputs.outlook),
        water_network=inputs.station.network if inputs.water is not None and inputs.station is not None else None,
    ))
    if picked is not None:
        # A picked model gets its own weather credit; the hours past its reach stay DWD's.
        lines[0] = picked.credit
    if inputs.estimate is not None:
        lines.append(_water_estimate_credit(inputs.estimate))
    if inputs.ice_estimate is not None and inputs.ice_estimate.satellite is not None:
        lines.append(ice_credit(inputs.ice_estimate.satellite.day.year))
    return lines


def _ice_json(e: ice.IceEstimate | None) -> dict:
    if e is None:
        return {"status": "unavailable", "light": None, "days": []}
    return {
        "status": e.status,
        "light": Light(e.light).name.lower(),
        "thicknessCm": e.thickness_cm,
        "waterTemperatureC": e.water_c,
        "basis": e.basis,
        "frostDegreeDays7": e.frost_degree_days_7,
        "satellite": None
        if e.satellite is None
        else {
            "date": e.satellite.day.isoformat(),
            "seenShare": round(e.satellite.seen_share, 2),
            "iceShare": round(e.satellite.ice_share, 2),
        },
        "days": [{"date": d.day.isoformat(), "status": d.status, "thicknessCm": d.thickness_cm} for d in e.days],
    }


def offers_choices(club: locations.Club) -> bool:
    # Only the confirmed clubs, because each model costs extra Open-Meteo calls.
    return club.source is None


@dataclass
class ClubInputs:
    """Everything a club's forecast is built from, as loaded (or prepared) for it.

    _club_inputs loads it; build_club_forecast turns it into the JSON without
    any network, so the building can be tested and reused on its own (code
    review finding 4).
    """

    weather: list
    outlook: list | None
    station: water_stations.Station | None
    water: gkd.WaterTemperature | None
    water_history: list
    warnings_block: dict
    warnings: list
    estimate: water_estimate.WaterEstimate | None
    water_model_c: float | None
    ice_estimate: ice.IceEstimate | None
    air_days: list | None
    gauge: river.Gauge | None
    readings: tuple | None
    level_lake: lake_level.LevelLake | None
    levels: tuple | None
    # The lake view's forecast points, for the water near the launch point (option C);
    # only when already loaded for the lake view, never fetched for the club alone.
    lake_weather: list | None = None
    # The weather came from the DWD ladder (decision 0096), not from Open-Meteo.
    weather_from_dwd: bool = False


def _with_nearby(hour: dict, n: lake_view.Nearby | None) -> dict:
    """Adds the water near the launch point to an hour: its values for the app's boat limits,
    and where it is worse than the launch point, a "nearby_water" reason that sets the light."""
    if n is None:
        return hour
    hour["nearby"] = {
        "light": n.light.name.lower(),
        "windMs": round(n.wind_ms, 1),
        "gustMs": round(n.gust_ms, 1),
        "waveM": round(n.wave_m, 2),
        "visM": None if n.vis_m is None else round(n.vis_m),
        "rainMm": None if n.rain_mm is None else round(n.rain_mm, 1),
        "other": n.other.name.lower(),
        "otherCause": n.other_cause,
    }
    own = Light[hour["light"].upper()]
    if n.light > own and n.cause:
        value = None if n.value is None else round(n.value, 2 if n.cause == "waves" else 1 if n.cause != "fog" else 0)
        hour["reasons"] = [{"condition": "nearby_water", "light": n.light.name.lower(), "topic": n.cause, "value": value}] + hour["reasons"]
        hour["light"] = n.light.name.lower()
    return hour


class ClubForecasts:
    """Builds club forecasts from their inputs. nearby_of gives the water within 1 km of the launch
    point per hour; api.py passes its _nearby, which keeps the lake view's grid and cache."""

    def __init__(self, nearby_of: Callable[[locations.Club, list | None, float | None, datetime], dict]) -> None:
        self.nearby_of = nearby_of

    def build(
        self, club: locations.Club, lake: locations.Lake, inputs: ClubInputs, picked: weather_models.Choice | None, now: datetime
    ) -> dict:
        """A club's forecast JSON from its inputs; no network."""
        weather, outlook, station = inputs.weather, inputs.outlook, inputs.station
        water, water_history, warnings_block, warnings = inputs.water, inputs.water_history, inputs.warnings_block, inputs.warnings
        estimate, water_model_c, ice_estimate, air_days = inputs.estimate, inputs.water_model_c, inputs.ice_estimate, inputs.air_days
        gauge, readings, level_lake, levels = inputs.gauge, inputs.readings, inputs.level_lake, inputs.levels
        ice_by_day = {} if ice_estimate is None else {d.day: Light(ice.STATUS_LIGHT[d.status]) for d in ice_estimate.days}
        weather = _from_now(weather, now, FORECAST_HOURS + NIGHT_TAIL_HOURS)
        if not weather:
            raise Unavailable(status_code=503, detail="forecast too old, try again shortly")
        rings = outlines.load(club.lake_id)
        river_now = None
        if gauge and readings:
            river_now = river.now_at(gauge, readings, _section_width_m(lake, rings), lake.name, now)
        river_reason = river_now.light if river_now else None
        river_until = now + timedelta(hours=river.GAUGE_HOURS)
        level_now = lake_level.now_at(level_lake, levels, now) if level_lake and levels else None
        if level_now is not None and level_now.light:
            # A lake's level changes over days, so a lowered lake counts for the whole forecast.
            river_reason, river_until = level_now.light, now + timedelta(days=30)
        # The light follows the water as measured, else as estimated (satellite or
        # air), so two clubs with water below 15 °C get the same advice.
        water_c = water.celsius if water else estimate.celsius if estimate else water_model_c
        water_forecast = water_by_day = None
        if water_c is not None and air_days:
            water_forecast = water_estimate.forecast(water_c, air_days, now.astimezone(LOCAL).date())
            water_by_day = dict(water_forecast)
        around = Around(water_c, warnings, ice_by_day=ice_by_day, water_by_day=water_by_day, river=river_reason, river_until=river_until)
        hours = rowing_forecast(club, weather, rings, around)
        hours = finish_night(hours, club.launch_point.lat, club.launch_point.lon)
        outlook_hours = (
            rowing_forecast(club, outlook, rings, around)
            if outlook
            else None
        )
        chain = weather_models.chain_for(club.launch_point.lat, club.launch_point.lon)
        # Option C: the light also counts the water within 1 km of the launch point.
        nearby = self.nearby_of(club, inputs.lake_weather, water_c, now)
        return {
            "clubId": club.id,
            "lakeId": club.lake_id,
            "generatedAt": now.replace(microsecond=0).isoformat(),
            "waterTemperature": None
            if water is None
            else {
                "celsius": water.celsius,
                "measuredAt": water.time.astimezone(UTC).isoformat(),
                # The station page's history, one value per hour, for the water temperature chart.
                "history": [{"time": _utc(r.time), "celsius": r.celsius} for r in water_history],
                "station": _water_station_json(station, lake, club),
            },
            # Without a station: the newest satellite reading carried forward to today (water_estimate.py).
            "waterEstimate": _water_estimate_json(estimate),
            "waterModelC": water_model_c,
            # Today's water carried on with the forecast air, one value per day (lakes only).
            "waterForecast": None if water_forecast is None else [{"date": d.isoformat(), "celsius": c} for d, c in water_forecast],
            "warnings": warnings_block,
            "ice": _ice_json(ice_estimate),
            # Rivers: level, trend and current now from the gauge, for the Current tile (river.py);
            # without a gauge an empty block, so the app still shows the tile instead of the ice tile.
            "river": river.to_json(river_now, gauge) if gauge else {"gauge": None, "now": None} if lake.kind == "river" else None,
            # Lakes lowered on purpose: the level from the lake's gauge (lake_level.py); while
            # the lake is lowered the app shows the Water level tile instead of the ice tile.
            "waterLevel": lake_level.to_json(level_now, level_lake) if level_lake else None,
            "attribution": _club_credits(club, lake, inputs, picked, bool(rings))
            + ([RIVER_LEVEL_CREDIT] if river_now is not None else [])
            + ([LAKE_LEVEL_CREDIT] if level_now is not None else []),
            "forecastSource": weather_models.source_json(chain, len(hours))
            if picked is None
            else weather_models.picked_source_json(chain, picked, len(hours)),
            "modelChoices": weather_models.choices_json(club.launch_point.lat, club.launch_point.lon)
            if offers_choices(club)
            else [],
            "daylight": [
                {"date": d.day.isoformat(), "sunrise": _utc(d.sunrise), "sunset": _utc(d.sunset)}
                for d in sun_days(now, now + timedelta(hours=len(hours)), club.launch_point.lat, club.launch_point.lon)
            ],
            "hours": [_with_nearby(_hour_json(h), nearby.get(h.weather.time)) for h in hours],
            "outlook": None if outlook_hours is None else [_hour_json(h) for h in outlook_hours],
        }
