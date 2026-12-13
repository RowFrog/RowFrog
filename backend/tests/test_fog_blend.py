import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from rowfrog.sources import fog_blend, open_meteo

T0 = datetime(2026, 12, 12, 6, tzinfo=timezone.utc)


def hour(i: int, humidity: float | None) -> open_meteo.ForecastHour:
    return open_meteo.ForecastHour(
        time=T0 + timedelta(hours=i),
        temperature_c=2.0,
        wind_speed_ms=1.0,
        wind_gust_ms=2.0,
        wind_from_deg=90.0,
        cloud_cover_pct=100.0,
        cloud_cover_low_pct=100.0,
        visibility_m=None,
        precipitation_mm=0.0,
        cape_jkg=0.0,
        is_day=True,
        humidity_pct=humidity,
    )


@pytest.mark.parametrize("rh, km", [(95, 10.0), (97, 6.1), (99, 2.0), (100, 0.0)])
def test_humidity_formula(rh, km):
    assert fog_blend.from_humidity(rh) / 1000 == pytest.approx(km, abs=0.1)


def test_humidity_formula_is_capped_and_handles_missing():
    assert fog_blend.from_humidity(10) == fog_blend.from_humidity(30) <= fog_blend.CAP_M
    assert fog_blend.from_humidity(None) is None


def test_blend_is_the_geometric_mean():
    assert fog_blend.blend(300, 5000) == pytest.approx(1225, abs=1), "an IFS false alarm is damped to mist"
    assert fog_blend.blend(400, 600) < 1000, "both low: fog"
    assert fog_blend.blend(20000, 2000) == pytest.approx(6325, abs=1)


def test_blend_uses_the_one_there():
    assert fog_blend.blend(None, 2000) == 2000
    assert fog_blend.blend(800, None) == 800
    assert fog_blend.blend(None, None) is None
    assert fog_blend.blend(0, 0) == fog_blend.FLOOR_M, "never zero metres"


def test_fill_blends_per_point_and_hour():
    forecasts = [[hour(0, 100.0), hour(1, 95.0)], None, [hour(0, None)]]
    ifs = [{T0: 200.0}, {}, {T0: 9000.0}]
    out = fog_blend.fill(forecasts, ifs)
    assert out[0][0].visibility_m == pytest.approx(100, abs=1), "100 % humidity (floor 50 m) and IFS 200 m"
    assert out[0][1].visibility_m == pytest.approx(10000, abs=200), "no IFS for that hour: humidity alone"
    assert out[1] is None
    assert out[2][0].visibility_m == 9000, "no humidity: IFS alone"


def test_fill_without_ifs_is_humidity_alone():
    out = fog_blend.fill([[hour(0, 99.0)]], None)
    assert out[0][0].visibility_m == pytest.approx(2000, abs=100)


def test_ifs_is_off_in_tests():
    assert asyncio.run(fog_blend.ifs_for([(47.9, 11.3)])) is None


def test_ifs_series_are_kept_for_twelve_hours(monkeypatch):
    monkeypatch.setenv("RW_FOG_IFS", "on")
    monkeypatch.setattr(fog_blend, "CACHE", {})
    asked = []

    async def fake_fetch(client, points, hours, past_hours=0):
        asked.append(list(points))
        assert (hours, past_hours) == (168, 24), "one series serves club weather and outlook"
        return [{T0: 1000.0 + i} for i in range(len(points))]

    monkeypatch.setattr(fog_blend, "fetch_ifs", fake_fetch)
    a, b = (47.9, 11.3), (48.0, 11.1)
    assert asyncio.run(fog_blend.ifs_for([a, b, a], T0)) == [{T0: 1000.0}, {T0: 1001.0}, {T0: 1000.0}]
    assert asked == [[a, b]], "each point once"
    asyncio.run(fog_blend.ifs_for([a, b], T0 + timedelta(hours=11)))
    assert len(asked) == 1, "kept: nothing asked within 12 hours"
    asyncio.run(fog_blend.ifs_for([a], T0 + timedelta(hours=12)))
    assert asked[-1] == [a], "asked again after 12 hours"


def test_close_points_share_one_ifs_series(monkeypatch):
    monkeypatch.setenv("RW_FOG_IFS", "on")
    monkeypatch.setattr(fog_blend, "CACHE", {})
    asked = []

    async def fake_fetch(client, points, hours, past_hours=0):
        asked.append(list(points))
        return [{T0: 1000.0 + i} for i in range(len(points))]

    monkeypatch.setattr(fog_blend, "fetch_ifs", fake_fetch)
    # Two sample points of one lake 3 km apart, and one in the next 0.1 degree cell.
    got = asyncio.run(fog_blend.ifs_for([(47.912, 11.318), (47.938, 11.284), (47.96, 11.31)], T0))
    assert asked == [[(47.9, 11.3), (48.0, 11.3)]], "asked once per 0.1 degree cell, at its centre"
    assert got == [{T0: 1000.0}, {T0: 1000.0}, {T0: 1001.0}]


def test_ifs_failure_keeps_the_forecasts(monkeypatch):
    import httpx

    monkeypatch.setenv("RW_FOG_IFS", "on")
    monkeypatch.setattr(fog_blend, "CACHE", {})

    async def broken(client, points, hours, past_hours=0):
        raise httpx.ConnectError("down")

    monkeypatch.setattr(fog_blend, "fetch_ifs", broken)
    assert asyncio.run(fog_blend.ifs_for([(47.9, 11.3)], T0)) == [{}]


def test_fetch_ifs_asks_one_variable_of_ecmwf_ifs(monkeypatch):
    seen = {}

    async def fake_get(client, url, params):
        seen.update(params)
        return [
            {"hourly": {"time": ["2026-12-12T06:00", "2026-12-12T07:00"], "visibility": [300.0, None]}},
            {"hourly": {"time": ["2026-12-12T06:00", "2026-12-12T07:00"], "visibility": [24000.0, 18000.0]}},
        ]

    monkeypatch.setattr(open_meteo, "_get", fake_get)
    got = asyncio.run(fog_blend.fetch_ifs(None, [(47.9, 11.3), (48.0, 11.1)], 48))
    assert seen["models"] == "ecmwf_ifs" and seen["hourly"] == "visibility"
    assert seen["latitude"] == "47.9000,48.0000"
    assert got == [{T0: 300.0}, {T0: 24000.0, T0 + timedelta(hours=1): 18000.0}]
