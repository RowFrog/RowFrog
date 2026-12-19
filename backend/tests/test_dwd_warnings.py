import asyncio
import io
import zipfile
from datetime import UTC, datetime

import httpx
from fastapi.testclient import TestClient

from rowfrog import api, club_forecast, locations
from rowfrog.forecast import Around, rowing_forecast, warning_topic
from rowfrog.score import Light
from rowfrog.sources import dwd_warnings, open_meteo

from .test_forecast import PAYLOAD

# Shapes as DWD's GeoServer returns them (18.10.2026): lake areas in lon/lat,
# warnings without geometry.
SQUARE = [[[11.30, 47.90], [11.40, 47.90], [11.40, 48.00], [11.30, 48.00], [11.30, 47.90]]]
AREAS = {
    "type": "FeatureCollection",
    "features": [
        {
            "type": "Feature",
            "geometry": {"type": "MultiPolygon", "coordinates": [SQUARE]},
            "properties": {"WARNCELLID": 209904000, "NAME": "Starnberger See"},
        }
    ],
}


def _warning(cell, event, severity, onset="2026-10-18T06:00:00Z", expires="2026-10-18T07:00:00Z", **extra):
    props = {
        "WARNCELLID": cell,
        "STATUS": "Actual",
        "MSGTYPE": "Alert",
        "EVENT": event,
        "SEVERITY": severity,
        "HEADLINE": f"Amtliche WARNUNG vor {event}",
        "DESCRIPTION": "Es treten Windböen auf.",
        "INSTRUCTION": None,
        "ONSET": onset,
        "EXPIRES": expires,
    }
    props.update(extra)
    return {"type": "Feature", "geometry": None, "properties": props}


def test_lake_area_found_inside_and_just_off_the_polygon():
    areas = dwd_warnings.parse_lake_areas(AREAS)
    assert dwd_warnings.lake_area_for(11.35, 47.95, areas).name == "Starnberger See"
    # 500 m west of the edge: a boathouse on the shore still belongs to the lake.
    assert dwd_warnings.lake_area_for(11.30 - 0.0067, 47.95, areas) is not None
    assert dwd_warnings.lake_area_for(11.20, 47.95, areas) is None


def test_geometry_in_lat_lon_order_is_normalised():
    flipped = [[[lat, lon] for lon, lat in ring] for ring in SQUARE]
    areas = dwd_warnings.parse_lake_areas(
        {"features": [{"geometry": {"type": "Polygon", "coordinates": flipped}, "properties": {"WARNCELLID": 1, "NAME": "x"}}]}
    )
    assert dwd_warnings.lake_area_for(11.35, 47.95, areas) is not None


def test_parse_warnings_drops_tests_and_cancels():
    parsed = dwd_warnings.parse_warnings(
        {
            "features": [
                _warning(1, "STURM", "Severe"),
                _warning(1, "STURM", "Severe", STATUS="Test"),
                _warning(1, "STURM", "Severe", MSGTYPE="Cancel"),
            ]
        },
        "lake",
    )
    assert len(parsed) == 1
    cell, w = parsed[0]
    assert cell == 1 and w.level == 2
    assert w.onset == datetime(2026, 10, 18, 6, tzinfo=UTC)


def _club():
    return locations.Club(
        id="t", name="T", short_name="T", lake_id="l", address="", website=None,
        launch_point=locations.Point(lat=47.95, lon=11.35), launch_point_verified=True,
    )


def test_lake_storm_warning_turns_its_hours_red():
    (_, storm), = dwd_warnings.parse_warnings({"features": [_warning(1, "STURM", "Severe")]}, "lake")
    calm, windy = rowing_forecast(_club(), open_meteo.parse(PAYLOAD), None, Around(warnings=[storm]))
    assert ("lake_warning", Light.RED) in calm.assessment.reasons
    assert all(name != "lake_warning" for name, _ in windy.assessment.reasons)  # expired by 07:00


def test_minor_weather_warning_is_amber_and_thunderstorm_red():
    ws = [w for _, w in dwd_warnings.parse_warnings({"features": [_warning(1, "WINDBÖEN", "Minor")]}, "local")]
    (hour, _) = rowing_forecast(_club(), open_meteo.parse(PAYLOAD), None, Around(warnings=ws))
    assert ("weather_warning", Light.AMBER) in hour.assessment.reasons
    ws = [w for _, w in dwd_warnings.parse_warnings({"features": [_warning(1, "GEWITTER", "Minor")]}, "local")]
    (hour, _) = rowing_forecast(_club(), open_meteo.parse(PAYLOAD), None, Around(warnings=ws))
    assert ("weather_warning", Light.RED) in hour.assessment.reasons


def test_frost_and_heat_warnings_leave_the_light_alone():
    for event in ("FROST", "STRENGER FROST", "GLÄTTE", "GLATTEIS", "TAUWETTER", "HITZE"):
        ws = [w for _, w in dwd_warnings.parse_warnings({"features": [_warning(1, event, "Moderate")]}, "local")]
        (hour, _) = rowing_forecast(_club(), open_meteo.parse(PAYLOAD), None, Around(warnings=ws))
        assert all(name != "weather_warning" for name, _ in hour.assessment.reasons), event
        assert hour.warning_topic is None


def test_warning_topic_names_what_the_warning_is_about():
    assert warning_topic("STURMBÖEN") == "wind"
    assert warning_topic("SCHWERES GEWITTER mit HAGEL") == "thunderstorm"
    assert warning_topic("DAUERREGEN") == "rain"
    assert warning_topic("SCHNEEVERWEHUNG") == "snow"
    assert warning_topic("NEBEL") == "fog"
    assert warning_topic("FROST") is None
    assert warning_topic("WARNUNG") == "other"  # unknown events still count


def test_worst_weather_warning_names_the_topic():
    ws = [
        w
        for _, w in dwd_warnings.parse_warnings(
            {"features": [_warning(1, "NEBEL", "Minor"), _warning(1, "STURMBÖEN", "Moderate"), _warning(1, "FROST", "Moderate")]},
            "local",
        )
    ]
    (hour, _) = rowing_forecast(_club(), open_meteo.parse(PAYLOAD), None, Around(warnings=ws))
    assert ("weather_warning", Light.RED) in hour.assessment.reasons
    assert hour.warning_topic == "wind"
    assert {"condition": "weather_warning", "light": "red", "topic": "wind"} in club_forecast._hour_json(hour)["reasons"]


def test_sample_frost_warning_shows_but_leaves_the_light_alone(monkeypatch):
    _fake_weather(monkeypatch)

    def handler(request):
        return httpx.Response(200, json={"features": []})

    monkeypatch.setattr(api.httpx, "AsyncClient", _serve(handler))
    monkeypatch.setattr(api, "SAMPLE_FROST_CLUBS", {"mrc-1880"})
    _reset()
    body = TestClient(api.app).get("/clubs/mrc-1880/forecast").json()
    _reset()
    assert [i["event"] for i in body["warnings"]["items"]] == ["FROST"]
    assert all(r["condition"] != "weather_warning" for h in body["hours"] for r in h["reasons"])


def test_shore_lights_list_covers_every_dwd_lake_area():
    # The 23 areas DWD's GeoServer listed on 30.10.2026 (scripts/lake_lights_check.py).
    assert dwd_warnings.has_shore_lights(209904000)  # Starnberger See
    assert dwd_warnings.has_shore_lights(208439000)  # Bodensee - West
    assert not dwd_warnings.has_shore_lights(202006000)  # Alster: DWD warns, no lights
    assert not dwd_warnings.has_shore_lights(213010000)  # Müritz: lights only planned
    assert not dwd_warnings.has_shore_lights(1)  # unknown areas: no lights claimed


def test_shore_lights_season():
    assert dwd_warnings.shore_lights_season(209904000) == "apr-oct"  # Starnberger See
    assert dwd_warnings.shore_lights_season(208439000) == "all-year"  # Bodensee - West
    assert dwd_warnings.shore_lights_season(209903000) is None  # Forggensee: own start date, not known
    assert dwd_warnings.shore_lights_season(202006000) is None  # Alster: no lights
    assert dwd_warnings.shore_lights_season(1) is None


def _serve(handler):
    original = httpx.AsyncClient

    class Mocked(original):
        def __init__(self, *args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(handler)
            super().__init__(*args, **kwargs)

    return Mocked


def _reset():
    api.run.forecasts.clear()
    api.run.warnings.clear()
    api.run.lake_areas = None
    api.run.swiss_alerts = None
    api.run.lake_warnings = None
    api.run.english = None
    api.prepared.local_warnings.clear()


def _fake_weather(monkeypatch):
    async def fake_fetch(client, lat, lon, hours=48):
        return open_meteo.parse(PAYLOAD)

    async def no_water(*args, **kwargs):
        return None

    async def no_outlook(client, lat, lon):
        return None

    monkeypatch.setattr(open_meteo, "fetch", fake_fetch)
    monkeypatch.setattr(open_meteo, "fetch_outlook", no_outlook)
    monkeypatch.setattr(api.gkd, "fetch_latest", no_water)

    async def no_water_history(*args, **kwargs):
        return None, []

    monkeypatch.setattr(api.gkd, "fetch_recent", no_water_history)


def test_forecast_says_no_warning_after_checking(monkeypatch):
    _fake_weather(monkeypatch)
    seen = []

    def handler(request):
        layer = request.url.params["typeName"]
        seen.append(layer)
        if layer == "dwd:Warngebiete_Binnenseen":
            return httpx.Response(200, json={"features": [{"geometry": {"type": "Polygon", "coordinates": [[[11.2, 47.8], [11.5, 47.8], [11.5, 48.1], [11.2, 48.1]]]}, "properties": {"WARNCELLID": 209904000, "NAME": "Starnberger See"}}]})
        return httpx.Response(200, json={"features": []})

    monkeypatch.setattr(api.httpx, "AsyncClient", _serve(handler))
    _reset()
    body = TestClient(api.app).get("/clubs/mrc-1880/forecast").json()
    _reset()
    assert body["warnings"] == {
        "status": "ok",
        "lakeArea": "Starnberger See",
        "items": [],
        "local": {"source": "dwd", "service": "Deutscher Wetterdienst (DWD)", "url": "https://www.wettergefahren.de/", "checked": True},
        "shoreLights": True,
        "shoreLightsSeason": "apr-oct",
        "checkedAt": "2026-10-18T06:00:00+00:00",
    }
    assert "dwd:Warnungen_Binnenseen" in seen and "dwd:Warnungen_Gemeinden" in seen


def test_forecast_reports_unavailable_warnings(monkeypatch):
    _fake_weather(monkeypatch)
    monkeypatch.setattr(dwd_warnings, "RETRY_DELAYS_S", (0, 0))
    monkeypatch.setattr(api.httpx, "AsyncClient", _serve(lambda request: httpx.Response(503)))
    _reset()
    body = TestClient(api.app).get("/clubs/mrc-1880/forecast").json()
    _reset()
    assert body["warnings"]["status"] == "unavailable"
    assert body["hours"], "the forecast still comes through"


def test_failed_check_shows_the_last_good_one(monkeypatch):
    """One failed DWD answer keeps the warnings of the last check, with its time, instead of blanking the card
    (owner's screenshot, MRC 1880, 17 Nov 2026: "could not be loaded" while a gust warning was out)."""
    _fake_weather(monkeypatch)
    monkeypatch.setattr(dwd_warnings, "RETRY_DELAYS_S", (0, 0))
    checked = datetime(2026, 10, 18, 5, tzinfo=UTC)
    gusts = {"event": "WINDBÖEN", "expires": "2026-10-18T09:00:00+00:00"}
    ended = {"event": "FROST", "expires": "2026-10-18T05:30:00+00:00"}
    block = {"status": "ok", "lakeArea": "Starnberger See", "items": [gusts, ended], "local": {}}
    api.prepared.last_warnings["mrc-1880"] = (checked, block, [])
    monkeypatch.setattr(api.httpx, "AsyncClient", _serve(lambda request: httpx.Response(503)))
    _reset()
    body = TestClient(api.app).get("/clubs/mrc-1880/forecast").json()
    _reset()
    assert body["warnings"]["status"] == "ok"
    assert body["warnings"]["checkedAt"] == "2026-10-18T05:00:00+00:00"
    assert [i["event"] for i in body["warnings"]["items"]] == ["WINDBÖEN"], "the warning that ended is left out"


def test_last_good_check_is_not_kept_for_ever(monkeypatch):
    _fake_weather(monkeypatch)
    monkeypatch.setattr(dwd_warnings, "RETRY_DELAYS_S", (0, 0))
    old = datetime(2026, 10, 18, 2, tzinfo=UTC)  # four hours before the test's "now"
    api.prepared.last_warnings["mrc-1880"] = (old, {"status": "ok", "lakeArea": None, "items": [], "local": {}}, [])
    monkeypatch.setattr(api.httpx, "AsyncClient", _serve(lambda request: httpx.Response(503)))
    _reset()
    body = TestClient(api.app).get("/clubs/mrc-1880/forecast").json()
    _reset()
    assert body["warnings"]["status"] == "unavailable"


def test_a_club_checked_every_6_h_keeps_its_last_check_until_an_hour_past_the_next(monkeypatch):
    """29 Nov 2026 10:00 UTC: a failed DWD check in an all-clubs run left 606 clubs without warnings,
    their last check being 6 h old; a club checked every 6 h now keeps it up to 7 h."""
    from datetime import timedelta

    _fake_weather(monkeypatch)
    monkeypatch.setattr(dwd_warnings, "RETRY_DELAYS_S", (0, 0))
    monkeypatch.setattr(api.httpx, "AsyncClient", _serve(lambda request: httpx.Response(503)))
    now = datetime(2026, 10, 18, 6, tzinfo=UTC)  # the test's "now"
    block = {"status": "ok", "lakeArea": None, "items": [], "local": {}}
    for age, every, status in ((6, 6, "ok"), (7.5, 6, "unavailable"), (6, 0.5, "unavailable"), (9, 12, "unavailable")):
        api.prepared.last_warnings["mrc-1880"] = (now - timedelta(hours=age), block, [], timedelta(hours=every))
        _reset()
        body = TestClient(api.app).get("/clubs/mrc-1880/forecast").json()
        _reset()
        assert body["warnings"]["status"] == status, (age, every)


def test_a_new_check_keeps_the_time_since_the_one_before(monkeypatch):
    from datetime import timedelta

    _fake_weather(monkeypatch)
    monkeypatch.setattr(api.httpx, "AsyncClient", _serve(lambda request: httpx.Response(200, json={"features": []})))
    now = datetime(2026, 10, 18, 6, tzinfo=UTC)
    api.prepared.last_warnings["mrc-1880"] = (now - timedelta(hours=6), {"status": "ok", "items": []}, [])
    _reset()
    TestClient(api.app).get("/clubs/mrc-1880/forecast")
    _reset()
    kept = api.prepared.last_warnings["mrc-1880"]
    assert len(kept) == 4 and kept[3] == kept[0] - (now - timedelta(hours=6))


def test_geoserver_error_report_is_asked_again(monkeypatch):
    """GeoServer can answer 200 with an XML error report; that is asked again, not taken as a failure."""
    monkeypatch.setattr(dwd_warnings, "RETRY_DELAYS_S", (0, 0))
    answers = iter([
        httpx.Response(200, text="<ows:ExceptionReport>busy</ows:ExceptionReport>"),
        httpx.Response(429),
        httpx.Response(200, json={"features": []}),
    ])

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request: next(answers))) as client:
            return await dwd_warnings.fetch_local_warnings(client, 11.35, 47.99)

    assert asyncio.run(go()) == []


ENGLISH_CAP = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<alert xmlns="urn:oasis:names:tc:emergency:cap:1.2">
  <identifier>2.49.0.0.276.0.DWD.PVW.1.abc.ENG</identifier>
  <info>
    <language>en</language>
    <event>wind gusts</event>
    <headline>Official WARNING of WIND GUSTS</headline>
    <description>There is a risk of wind gusts (level 1 of 4).</description>
    <instruction>NOTE: be aware that this is an automatically generated product.</instruction>
  </info>
</alert>"""


def _english_zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("2.49.0.0.276.0.DWD.PVW.1.abc.ENG.xml", ENGLISH_CAP)
    return buf.getvalue()


def test_english_cap_is_keyed_like_the_german_warning():
    texts = dwd_warnings.parse_english_cap(_english_zip())
    (_, w), = dwd_warnings.parse_warnings(
        {"features": [_warning(1, "WINDBÖEN", "Minor", IDENTIFIER="2.49.0.0.276.0.DWD.PVW.1.abc.DEU")]}, "local"
    )
    english = texts[w.identifier]
    assert english.headline == "Official WARNING of WIND GUSTS" and english.official


def test_english_fallback_translates_event_and_headline_only():
    (_, w), = dwd_warnings.parse_warnings({"features": [_warning(1, "STURMBÖEN", "Moderate")]}, "local")
    english = dwd_warnings.english_fallback(w)
    assert english.headline == "Official WARNING of GALE-FORCE GUSTS"
    assert english.description is None and not english.official


def test_forecast_warning_carries_english_and_german(monkeypatch):
    _fake_weather(monkeypatch)

    def handler(request):
        if request.url.host == "opendata.dwd.de":
            return httpx.Response(200, content=_english_zip())
        layer = request.url.params["typeName"]
        if layer == "dwd:Warnungen_Gemeinden":
            return httpx.Response(200, json={"features": [_warning(1, "WINDBÖEN", "Minor", IDENTIFIER="2.49.0.0.276.0.DWD.PVW.1.abc.DEU", EXPIRES="2099-01-01T00:00:00Z")]})
        return httpx.Response(200, json={"features": []})

    monkeypatch.setattr(api.httpx, "AsyncClient", _serve(handler))
    _reset()
    body = TestClient(api.app).get("/clubs/mrc-1880/forecast").json()
    _reset()
    (item,) = body["warnings"]["items"]
    assert item["headline"] == "Amtliche WARNUNG vor WINDBÖEN"
    assert item["english"]["headline"] == "Official WARNING of WIND GUSTS"
    assert item["english"]["official"] is True


def _local(cell: int, event: str) -> dict:
    return {"properties": {"WARNCELLID": cell, "NAME": f"Gemeinde {cell}", "EVENT": event, "SEVERITY": "Minor", "IDENTIFIER": f"{cell}.{event}.DEU"}}


def test_local_warnings_for_many_cells_take_a_few_queries(monkeypatch):
    queries = []

    def handler(request):
        cql = request.url.params["CQL_FILTER"]
        queries.append(cql)
        asked = [int(x) for x in cql[cql.index("(") + 1 : -1].split(",")]
        return httpx.Response(200, json={"features": [_local(c, "WINDBÖEN") for c in asked if c % 100 == 0]})

    cells = list(range(1, 401))

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await dwd_warnings.fetch_local_warnings_for_cells(client, cells)

    got = asyncio.run(run())
    assert len(queries) == 3 and all(q.startswith("WARNCELLID IN (") for q in queries)
    assert set(got) == set(cells), "every cell asked for gets a list"
    assert [w.event for w in got[100]] == ["WINDBÖEN"] and got[101] == []


def test_warn_cell_lookup_reads_the_municipality(monkeypatch):
    def handler(request):
        assert request.url.params["typeName"] == "dwd:Warngebiete_Gemeinden"
        assert request.url.params["CQL_FILTER"] == "INTERSECTS(SHAPE,POINT(47.99 11.34))"
        return httpx.Response(200, json={"features": [{"properties": {"WARNCELLID": 809188139}}]})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await dwd_warnings.fetch_warn_cell(client, 11.34, 47.99)

    assert asyncio.run(run()) == 809188139


def test_primed_local_warnings_are_used_without_asking_dwd(monkeypatch):
    _fake_weather(monkeypatch)
    seen = []

    def handler(request):
        seen.append(request.url.params["typeName"])
        return httpx.Response(200, json={"features": []})

    monkeypatch.setattr(api.httpx, "AsyncClient", _serve(handler))
    _reset()
    api.prepared.local_warnings["mrc-1880"] = [w for _, w in dwd_warnings.parse_warnings({"features": [_local(809188139, "WINDBÖEN")]}, "local")]
    body = TestClient(api.app).get("/clubs/mrc-1880/forecast").json()
    _reset()
    assert [i["event"] for i in body["warnings"]["items"]] == ["WINDBÖEN"]
    assert "dwd:Warnungen_Gemeinden" not in seen


def test_clubs_without_a_warning_service_do_not_claim_no_warning(monkeypatch):
    _fake_weather(monkeypatch)
    seen = []

    def handler(request):
        seen.append(request.url.params.get("typeName"))
        return httpx.Response(200, json={"features": []})

    monkeypatch.setattr(api.httpx, "AsyncClient", _serve(handler))
    # A country without a service the app reads (as Switzerland was before MeteoAlarm).
    monkeypatch.setattr(api, "CHECKED_COUNTRIES", {"de", "at"})
    _reset()
    body = TestClient(api.app).get("/clubs/seeclub-zuerich/forecast").json()
    mrc = TestClient(api.app).get("/clubs/mrc-1880/forecast").json()
    _reset()
    assert body["warnings"]["local"]["checked"] is False and body["warnings"]["local"]["service"] == "MeteoSwiss"
    assert seen.count("dwd:Warnungen_Gemeinden") == 1, "DWD is asked for the German club only"
    assert mrc["warnings"]["local"]["checked"] is True


def test_dwd_requests_are_retried_after_a_dropped_connection_or_server_error(monkeypatch):
    monkeypatch.setattr(dwd_warnings, "RETRY_DELAYS_S", (0, 0))
    answers = [httpx.ConnectError(""), httpx.Response(502), httpx.Response(200, json={"features": []})]

    def handler(request):
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await dwd_warnings.fetch_lake_warnings(client)

    assert asyncio.run(run()) == [] and answers == []


def test_dwd_gives_up_after_three_tries(monkeypatch):
    monkeypatch.setattr(dwd_warnings, "RETRY_DELAYS_S", (0, 0))
    tries = []

    def handler(request):
        tries.append(1)
        raise httpx.ConnectError("")

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await dwd_warnings.fetch_local_warnings(client, 11.34, 47.99)

    try:
        asyncio.run(run())
        raise AssertionError("expected ConnectError")
    except httpx.ConnectError:
        pass
    assert len(tries) == 3


def _club_at(lon, lat):
    from types import SimpleNamespace

    return SimpleNamespace(launch_point=SimpleNamespace(lon=lon, lat=lat))


def test_kept_lake_areas_are_not_asked_again_and_serve_when_dwd_fails(monkeypatch):
    # Decision 0090: the areas are kept in the state for a day; DWD's failure keeps the older copy.
    _reset()
    areas = dwd_warnings.parse_lake_areas(AREAS)
    asked = []

    async def fetch(client):
        asked.append(1)
        raise httpx.ConnectError("DWD down")

    monkeypatch.setattr(dwd_warnings, "fetch_lake_areas", fetch)
    club = _club_at(*areas[0].rings[0][0])
    api.kept_lake_areas(areas, 3600)
    got = asyncio.run(api._lake_area(None, club))
    assert got == areas[0] and asked == []
    age, kept = api.lake_areas_now()
    assert kept == areas and 3600 <= age < 3700
    # A day later they are asked for again; DWD fails, so the old copy serves.
    api.kept_lake_areas(areas, api.LAKE_AREAS_CACHE_SECONDS + 1)
    assert asyncio.run(api._lake_area(None, club)) == areas[0]
    assert asked == [1]
    _reset()


def test_the_lake_areas_note_says_unchanged_changed_or_failed(monkeypatch):
    # Run log line "lake warning areas: …": a fingerprint of the re-fetched areas against the kept ones.
    _reset()
    areas = dwd_warnings.parse_lake_areas(AREAS)
    answers = [areas, areas[:-1], httpx.ConnectError("DWD down")]

    async def fetch(client):
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(dwd_warnings, "fetch_lake_areas", fetch)
    club = _club_at(*areas[0].rings[0][0])
    api.run.lake_areas_note = None
    api.kept_lake_areas(areas, 3600)
    asyncio.run(api._lake_area(None, club))
    assert api.run.lake_areas_note is None  # the kept copy served, nothing was asked
    api.kept_lake_areas(areas, api.LAKE_AREAS_CACHE_SECONDS + 1)
    asyncio.run(api._lake_area(None, club))
    assert api.run.lake_areas_note == f"re-fetched, {len(areas)} unchanged"
    api.kept_lake_areas(areas, api.LAKE_AREAS_CACHE_SECONDS + 1)
    asyncio.run(api._lake_area(None, club))
    assert api.run.lake_areas_note == f"re-fetched, changed ({len(areas) - 1} areas, were {len(areas)})"
    api.kept_lake_areas(areas, api.LAKE_AREAS_CACHE_SECONDS + 7200)
    asyncio.run(api._lake_area(None, club))
    assert api.run.lake_areas_note.startswith("DWD failed, kept copy 26 h old used (ConnectError(")
    api.run.lake_areas_note = None
    _reset()
