from datetime import UTC, datetime, timedelta

from rowfrog import river
from rowfrog.score import HourConditions, Light, assess

NOW = datetime(2026, 10, 28, 15, tzinfo=UTC)
# Like Köln on the Rhine: mean water 300 cm, mean high water 700, shipping stops at 830.
KOELN = river.Gauge("koeln", "Köln", "Rhein", 688.0, 50.94, 6.96, 1.9, ("W", "Q"),
                    {"W": {"MW": 300, "MHW": 700, "HSW I": 830, "HSW II": 1000}, "Q": {"MQ": 2100}})


def levels(*cm, step=timedelta(hours=1)):
    return [river.Reading(NOW - step * (len(cm) - 1 - i), v) for i, v in enumerate(cm)]


def test_level_states():
    assert river.level_state(320, KOELN) == "normal"
    assert river.level_state(520, KOELN) == "raised"
    assert river.level_state(700, KOELN) == "high"
    assert river.level_state(830, KOELN) == "shipping_stopped"
    assert KOELN.hsw_cm == 830, "the Rhine's first shipping mark counts"
    bare = river.Gauge("x", "X", "Ilmenau", None, 53, 10, 1, ("W",), {})
    assert river.level_state(100, bare) == ""


def test_high_from_shipping_mark_i():
    # Köln: Marke I 620 cm comes before MHW 725 cm (Kölner RG 1891: restricted shipping from 6.20 m).
    koeln = river.Gauge("koeln", "KÖLN", "RHEIN", 688.0, 50.94, 6.96, 1.0, ("W",),
                        {"W": {"MW": 297, "M_I": 620, "MHW": 725, "HSW": 830}})
    assert river.level_state(610, koeln) == "raised"
    assert river.level_state(620, koeln) == "high"
    # Duisburg-Ruhrort: MHW 835 cm comes before Marke I 930 cm.
    ruhrort = river.Gauge("ruhrort", "DUISBURG-RUHRORT", "RHEIN", 780.8, 51.45, 6.73, 1.0, ("W",),
                          {"W": {"MW": 394, "M_I": 930, "MHW": 835, "HSW": 1130}})
    assert river.level_state(840, ruhrort) == "high"


def test_trend_over_six_hours():
    assert river.trend(levels(300, 302, 303, 305, 307, 309, 312)) == "rising"
    assert river.trend(levels(312, 310, 309, 308, 306, 305, 304)) == "falling"
    assert river.trend(levels(300, 301, 300, 301, 302, 301, 302)) == "steady"
    assert river.trend(levels(300, 301)) == ""


def test_speed_from_discharge_width_and_depth():
    # 2,100 m³/s through 400 m x 4 m at mean water: about 1.3 m/s.
    assert river.estimate_speed(2100, 400, 300, KOELN, "Rhein") == 1.31
    # Two metres higher, the same discharge is spread over more depth.
    assert river.estimate_speed(2100, 400, 500, KOELN, "Rhein") == 0.88


def test_river_now_and_its_light():
    now = river.now_at(KOELN, (levels(840, 845, 850, 852, 855, 857, 860), levels(6000), []), 400, "Rhein", NOW)
    assert (now.state, now.trend, now.speed_measured) == ("shipping_stopped", "rising", False)
    assert now.light == ("shipping_stopped", Light.RED)
    high = river.now_at(KOELN, (levels(720), levels(2100), []), 400, "Rhein", NOW)
    assert high.light == ("high_water", Light.AMBER)
    fast = river.now_at(KOELN, (levels(300), [], levels(2.7)), None, "Rhein", NOW)
    assert fast.speed_measured and fast.light == ("current", Light.RED)
    calm = river.now_at(KOELN, (levels(300), levels(500), []), 400, "Rhein", NOW)
    assert calm.light is None
    assert river.now_at(KOELN, ([river.Reading(NOW - timedelta(hours=7), 300)], [], []), 400, "Rhein", NOW) is None, "too old"


def test_river_reason_in_the_verdict():
    a = assess(HourConditions(wind_speed_ms=1, wind_gust_ms=2, river_name="shipping_stopped", river=Light.RED))
    assert a.light == Light.RED and ("shipping_stopped", Light.RED) in a.reasons


def test_json_block():
    now = river.now_at(KOELN, (levels(300, 301), levels(2000), []), 400, "Rhein", NOW)
    block = river.to_json(now, KOELN)
    assert block["gauge"]["shippingStopsCm"] == 830 and block["now"]["state"] == "normal"
    assert block["now"]["light"] == "green" and len(block["now"]["history"]) == 2
    assert river.to_json(None, KOELN)["now"] is None


def test_river_clubs_forecast_carries_the_gauge(monkeypatch):
    from fastapi.testclient import TestClient

    from rowfrog import api
    from rowfrog.sources import open_meteo

    from .test_forecast import PAYLOAD

    async def fake_fetch(client, lat, lon, hours=48):
        return open_meteo.parse(PAYLOAD)

    async def nothing(*args, **kwargs):
        return None

    async def no_history(*args, **kwargs):
        return None, []

    async def no_warnings(client, club, now):
        return {"status": "ok", "lakeArea": None, "items": []}, []

    now = datetime.now(UTC)

    async def series(client, station, name, days=2):
        values = {"W": [840, 850, 860], "Q": [6000, 6100, 6200]}[name]
        return [(now - timedelta(hours=2 - i), v) for i, v in enumerate(values)]

    club = next(c for c in api._locations.clubs.values() if api._locations.lakes[c.lake_id].kind == "river")
    monkeypatch.setattr(open_meteo, "fetch", fake_fetch)
    monkeypatch.setattr(open_meteo, "fetch_outlook", nothing)
    monkeypatch.setattr(api.gkd, "fetch_latest", nothing)
    monkeypatch.setattr(api.gkd, "fetch_recent", no_history)
    monkeypatch.setattr(api.pegelonline, "fetch_recent", no_history)
    monkeypatch.setattr(api.bafu, "fetch_recent", no_history, raising=False)
    monkeypatch.setattr(api, "_warnings", no_warnings)
    monkeypatch.setattr(api, "_air_days", nothing)
    monkeypatch.setattr(river, "gauge_for", lambda club_id: KOELN if club_id == club.id else None)
    monkeypatch.setattr(api.pegelonline, "fetch_series", series)
    api.run.forecasts.clear()
    api.run.gauges.clear()
    body = TestClient(api.app).get(f"/clubs/{club.id}/forecast").json()
    api.run.forecasts.clear()
    api.run.gauges.clear()
    assert body["river"]["now"]["state"] == "shipping_stopped"
    assert body["river"]["gauge"]["name"] == "Köln"
    first = body["hours"][0]
    assert first["light"] == "red" and any(r["condition"] == "shipping_stopped" for r in first["reasons"])


def test_groynes_covered():
    # Kölner RG 1891: groynes covered from 4.50 m at Köln (mean water 297 cm).
    koeln = river.Gauge("koeln", "KÖLN", "RHEIN", 688.0, 50.94, 6.96, 1.0, ("W",), {"W": {"MW": 297, "MHW": 725}})
    assert not river.groynes_covered(440, koeln)
    assert river.groynes_covered(450, koeln)
    # The Main is held by weirs and has no groynes.
    main = river.Gauge("ffm", "FRANKFURT OSTHAFEN", "MAIN", 35.0, 50.1, 8.7, 1.0, ("W",), {"W": {"MW": 177, "MHW": 361}})
    assert not river.groynes_covered(400, main)


# Heidelberg Up on the Neckar: "Abflussermittlung unter W=221cm nicht möglich" (owner 18 Dec 2026).
HEIDELBERG = river.Gauge("hd", "Heidelberg Up", "Neckar", 26.1, 49.41, 8.72, 0.8, ("Q", "W"), {"W": {"MW": 220}}, 221.0)


def test_discharge_limit_from_the_station_remark():
    assert river.q_min_from_remark("Abflussermittlung unter W=221cm nicht möglich") == 221
    assert river.q_min_from_remark("Abflussermittlung unter W = 120cm aktuell nicht möglich") == 120
    assert river.q_min_from_remark("Pegel wird umgebaut") is None
    assert river.q_min_from_remark(None) is None
    assert not river.discharge_expected(HEIDELBERG, 203)
    assert river.discharge_expected(HEIDELBERG, 221) and river.discharge_expected(HEIDELBERG, None)
    assert river.discharge_expected(KOELN, 100), "no limit known: Q is always expected"


def test_missing_discharge_is_explained():
    low = river.now_at(HEIDELBERG, (levels(203), [], []), 100, "Neckar", NOW)
    assert (low.speed_ms, low.speed_note) == (None, "low_water")
    high = river.now_at(HEIDELBERG, (levels(240), [], []), 100, "Neckar", NOW)
    assert high.speed_note == "no_discharge"
    with_q = river.now_at(HEIDELBERG, (levels(240), levels(300), []), 100, "Neckar", NOW)
    assert with_q.speed_ms is not None and with_q.speed_note == ""
    block = river.to_json(low, HEIDELBERG)
    assert block["now"]["speedNote"] == "low_water" and block["gauge"]["dischargeFromCm"] == 221


def test_old_discharge_counts_as_missing():
    # Fulda, 17 Dec 2026: the level was fresh, the newest discharge 14 hours old.
    old_q = [river.Reading(NOW - timedelta(hours=14), 80)]
    now = river.now_at(KOELN, (levels(300), old_q, []), 400, "Rhein", NOW)
    assert (now.discharge_m3s, now.speed_ms, now.speed_note) == (None, None, "no_discharge")
    fresh = river.now_at(KOELN, (levels(300), [river.Reading(NOW - timedelta(hours=5), 2100)], []), 400, "Rhein", NOW)
    assert fresh.discharge_m3s == 2100


def test_missing_discharge_below_the_limit_is_no_warning(caplog):
    import asyncio
    import logging

    import httpx

    from rowfrog import api

    now = datetime.now(UTC)

    def run_with(level, old_q=None):
        async def series(client, station, name, days=2):
            if name == "Q":
                if old_q is not None:
                    return [(now - timedelta(hours=14), old_q)]
                raise httpx.HTTPStatusError("404", request=httpx.Request("GET", "https://x"), response=httpx.Response(404))
            return [(now, level)]

        api.run.gauges.clear()
        api.run.failed_at.clear()
        caplog.clear()
        with caplog.at_level(logging.INFO, logger="rowfrog.api"):
            orig = api.pegelonline.fetch_series
            api.pegelonline.fetch_series = series
            try:
                readings = asyncio.run(api._gauge_readings(None, HEIDELBERG))
            finally:
                api.pegelonline.fetch_series = orig
                api.run.gauges.clear()
        return readings, [(r.levelname, r.getMessage()) for r in caplog.records if "PEGELONLINE" in r.getMessage()]

    readings, logged = run_with(203)
    assert readings[0] and readings[1] == []
    assert logged and all(level == "INFO" for level, _ in logged) and "below 221 cm" in logged[0][1]
    _, logged = run_with(240)
    assert [level for level, _ in logged] == ["WARNING"] and "Heidelberg Up Q failed" in logged[0][1]
    _, logged = run_with(240, old_q=300)
    assert [level for level, _ in logged] == ["WARNING"] and "no value in the last 6 h" in logged[0][1]
