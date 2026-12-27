import asyncio
from dataclasses import replace

import httpx
from fastapi.testclient import TestClient

from rowfrog import api, locations
from rowfrog.forecast import rowing_forecast
from rowfrog.score import Light
from rowfrog.sources import open_meteo

from .test_waves import LAKE

PAYLOAD = {
    "hourly": {
        "time": ["2026-10-18T06:00", "2026-10-18T07:00"],
        "temperature_2m": [6.1, 7.0],
        "wind_speed_10m": [1.5, 9.0],
        "wind_gusts_10m": [3.0, 14.0],
        "wind_direction_10m": [0, 0],
        "cloud_cover": [100, 80],
        "cloud_cover_low": [100, 60],
        "visibility": [400, 20_000],
        "precipitation": [0, 0],
        "cape": [0, 0],
        "weather_code": [45, 96],
        "apparent_temperature": [5.2, 9.8],
        "relative_humidity_2m": [93, 71],
        "dew_point_2m": [6.1, 4.0],
        "pressure_msl": [1016.4, 1015.2],
        "is_day": [1, 1],
    }
}


def test_parse_open_meteo_payload():
    hours = open_meteo.parse(PAYLOAD)
    assert len(hours) == 2
    assert hours[0].time.isoformat() == "2026-10-18T06:00:00+00:00"
    assert hours[1].wind_gust_ms == 14.0
    # The 07:00 row's hail fell from 06:00 to 07:00, so it belongs to the 06:00 hour (decision 0043).
    assert hours[0].weather_code == 96
    assert hours[1].weather_code is None
    assert hours[0].apparent_temperature_c == 5.2


def _hour(time: str, mm, code) -> open_meteo.ForecastHour:
    return open_meteo.ForecastHour(
        time=open_meteo.datetime.fromisoformat(time).replace(tzinfo=open_meteo.UTC), temperature_c=5, wind_speed_ms=2,
        wind_gust_ms=4, wind_from_deg=0, cloud_cover_pct=90, cloud_cover_low_pct=None, visibility_m=20000,
        precipitation_mm=mm, cape_jkg=0, is_day=True, weather_code=code,
    )


def test_rain_moves_to_the_hour_it_fell():
    """Open-Meteo's 13:00 row holds 12:00-13:00; the 12:00 hour gets it (decision 0043)."""
    hours = open_meteo.rain_to_hour_start([
        _hour("2026-11-16T11:00", 0.0, 3),
        _hour("2026-11-16T12:00", 0.0, 3),
        _hour("2026-11-16T13:00", 0.8, 61),
        _hour("2026-11-16T14:00", 0.0, 2),
    ])
    assert [h.precipitation_mm for h in hours] == [0.0, 0.8, 0.0, None]
    # A falling code goes with its rain; the hour it leaves takes the next row's code; cloud codes stay.
    assert [h.weather_code for h in hours] == [3, 61, 2, 2]


def test_rain_does_not_jump_a_gap():
    hours = open_meteo.rain_to_hour_start([_hour("2026-11-16T11:00", 0.0, 3), _hour("2026-11-16T13:00", 1.0, 63)])
    assert hours[0].precipitation_mm is None
    assert hours[0].weather_code == 3


def test_parse_tolerates_missing_variables():
    payload = {"hourly": {"time": ["2026-10-18T06:00"], "wind_speed_10m": [2.0]}}
    (hour,) = open_meteo.parse(payload)
    assert hour.visibility_m is None
    assert hour.is_day is None


def test_fetch_retries_one_connect_timeout():
    calls = []

    def handler(request):
        calls.append(request)
        if len(calls) == 1:
            raise httpx.ConnectTimeout("timed out", request=request)
        return httpx.Response(200, json=PAYLOAD)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await open_meteo.fetch(client, 47.9, 11.3)

    assert len(asyncio.run(run())) == 2
    assert len(calls) == 2


def test_rowing_forecast_combines_fog_and_waves():
    club = locations.Club(
        id="test",
        name="Test RC",
        short_name="Test RC",
        lake_id="test-lake",
        address="",
        website=None,
        launch_point=locations.Point(lat=47.90 + 100 / 111_195, lon=LAKE[0][0][0] + 0.0134),
        launch_point_verified=False,
    )
    fog_hour, windy_hour = rowing_forecast(club, open_meteo.parse(PAYLOAD), LAKE)
    assert fog_hour.assessment.light == Light.RED
    assert ("fog", Light.RED) in fog_hour.assessment.reasons
    assert windy_hour.wave_height_m > 0.30
    assert windy_hour.assessment.light == Light.RED


def test_lakes_endpoint_lists_starnberger_see_clubs():
    body = TestClient(api.app).get("/lakes").json()
    starnberg = next(l for l in body if l["id"] == "starnberger-see")
    assert {c["id"] for c in starnberg["clubs"]} == {"mrc-1880", "mrsv-bayern", "tutzinger-rv"}


def test_unknown_club_is_404():
    assert TestClient(api.app).get("/clubs/nope/forecast").status_code == 404


def test_forecast_reports_sun_times_and_sun_up(monkeypatch):
    async def fake_fetch(client, lat, lon, hours=48):
        return open_meteo.parse(PAYLOAD)

    async def no_water(*args, **kwargs):
        return None

    async def fake_outlook(client, lat, lon):
        return [replace(h, uv_index=2.5, cloud_cover_high_pct=40) for h in open_meteo.parse(PAYLOAD)]

    monkeypatch.setattr(open_meteo, "fetch", fake_fetch)
    monkeypatch.setattr(open_meteo, "fetch_outlook", fake_outlook)
    async def no_warnings(client, club, now):
        return {"status": "ok", "lakeArea": None, "items": []}, []

    monkeypatch.setattr(api.gkd, "fetch_latest", no_water)

    async def no_water_history(*args, **kwargs):
        return None, []

    async def no_air_days(*args, **kwargs):
        return []

    monkeypatch.setattr(api.gkd, "fetch_recent", no_water_history)
    monkeypatch.setattr(api.open_meteo, "fetch_daily_mean", no_air_days)  # no live Open-Meteo call
    monkeypatch.setattr(api, "_warnings", no_warnings)
    api.run.forecasts.clear()
    body = TestClient(api.app).get("/clubs/mrc-1880/forecast").json()
    api.run.forecasts.clear()
    assert body["daylight"], "sunrise and sunset for each day"
    day = body["daylight"][0]
    assert day["sunrise"] < day["sunset"]
    assert body["hours"][0]["sunUp"] is True
    assert body["hours"][0]["weatherCode"] == 96
    assert body["hours"][1]["apparentTemperatureC"] == 9.8
    assert body["hours"][0]["humidityPct"] == 93
    assert body["hours"][0]["dewPointC"] == 6.1
    assert body["hours"][1]["pressureHpa"] == 1015.2
    assert body["hours"][0]["precipitationMm"] == 0
    assert len(body["outlook"]) == len(body["hours"])
    assert body["outlook"][0]["uvIndex"] == 2.5
    assert body["outlook"][0]["cloudCoverHighPct"] == 40
    assert "waveHeightM" in body["outlook"][0]


def test_outlook_takes_uv_from_the_default_models_when_icon_has_none():
    seen = []

    def handler(request):
        seen.append(dict(request.url.params))
        if "models" in request.url.params:
            return httpx.Response(200, json={"hourly": {**PAYLOAD["hourly"]}})
        times = PAYLOAD["hourly"]["time"]
        return httpx.Response(200, json={"hourly": {"time": times, "uv_index": [3.1] * len(times)}})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await open_meteo.fetch_outlook(client, 47.9, 11.3)

    hours = asyncio.run(run())
    assert seen[0]["past_hours"] == "24" and seen[0]["forecast_hours"] == "168"
    assert seen[1]["hourly"] == "uv_index" and "models" not in seen[1]
    assert all(h.uv_index == 3.1 for h in hours)


def test_outlook_ends_where_temperature_and_rain_end():
    """The last hour has no rain after the shift (and a rain symbol there turns to null), and while
    Open-Meteo loads DWD's newest global run the hours past the run before come back empty."""
    hourly = {
        "time": [f"2026-12-26T0{h}:00" for h in range(5)],
        "temperature_2m": [1.0, 1.1, 1.2, None, None],
        "relative_humidity_2m": [90, 90, 90, None, None],
        "precipitation": [0, 0.2, 0.4, None, None],
        "weather_code": [3, 61, 61, None, None],
    }
    hours = open_meteo.without_empty_end(open_meteo.parse({"hourly": hourly}))
    assert [h.time.hour for h in hours] == [0, 1]
    assert [h.weather_code for h in hours] == [61, 61]
    assert all(h.apparent_temperature_c is not None and h.precipitation_mm is not None for h in hours)
    assert open_meteo.without_empty_end([]) == []


def test_fetch_many_reads_one_forecast_per_point():
    import asyncio

    import httpx

    from rowfrog.sources import open_meteo

    one = {"hourly": {"time": ["2026-10-20T12:00"], "temperature_2m": [10.0]}}
    seen = {}

    def handler(request):
        seen["lat"] = request.url.params["latitude"]
        return httpx.Response(200, json=[one, one])

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await open_meteo.fetch_many(client, [(47.9, 11.3), (48.0, 11.1)])

    forecasts = asyncio.run(run())
    assert seen["lat"] == "47.9000,48.0000"
    assert [f[0].temperature_c for f in forecasts] == [10.0, 10.0]
