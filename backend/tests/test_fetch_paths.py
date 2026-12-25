"""The fetch paths of the backend files tested least (combined test plan, row 7):
PEGELONLINE, the Cloudflare analytics readers, the outline reader and the
model check's Open-Meteo and DWD fetches. Every reply is a saved or made-up
answer served by httpx.MockTransport, so nothing goes to the network."""

import asyncio
import gzip
import io
import json
import zipfile
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest

from rowfrog import cloudflare_usage as cf
from rowfrog import model_check as mc
from rowfrog import outlines
from rowfrog.sources import pegelonline

UTC = UTC
# conftest.py swaps PEGELONLINE's fetch for a quiet one in every test; these tests
# call the real one, kept here before that swap.
_fetch_recent = pegelonline.fetch_recent


# --- PEGELONLINE -----------------------------------------------------------


def _gauge(rows, seen):
    def handler(request):
        seen.append(request)
        return httpx.Response(200, json=rows)
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_pegelonline_recent_reading_and_hours():
    rows = [
        {"timestamp": "2026-10-25T11:00:00+01:00", "value": 11.5},
        {"timestamp": "2026-10-25T11:15:00+01:00", "value": 11.6},
        {"timestamp": "2026-10-25T12:00:00+01:00", "value": 11.8},
    ]
    seen = []

    async def go(now):
        async with _gauge(rows, seen) as client:
            return await _fetch_recent(client, "uuid-1", now)

    newest, hours = asyncio.run(go(datetime(2026, 10, 25, 12, tzinfo=UTC)))
    assert newest.celsius == 11.8 and newest.time == datetime(2026, 10, 25, 11, tzinfo=UTC)
    assert [h.celsius for h in hours] == [11.5, 11.8]  # the first reading of each hour, oldest first
    assert "/stations/uuid-1/WT/" in str(seen[0].url) and seen[0].url.params["start"] == "P2D"
    # A gauge that has gone quiet still gives its hours, but no newest reading.
    newest, hours = asyncio.run(go(datetime(2026, 10, 26, 12, tzinfo=UTC)))
    assert newest is None and len(hours) == 2


def test_pegelonline_series_oldest_first_without_gaps():
    rows = [
        {"timestamp": "2026-10-25T12:00:00+01:00", "value": 312},
        {"timestamp": "2026-10-25T11:00:00+01:00", "value": 310},
        {"timestamp": "2026-10-25T11:30:00+01:00", "value": None},
        {"value": 1},
    ]
    seen = []

    async def go():
        async with _gauge(rows, seen) as client:
            return await pegelonline.fetch_series(client, "uuid-1", "W", days=3)

    found = asyncio.run(go())
    assert found == [(datetime(2026, 10, 25, 10, tzinfo=UTC), 310.0), (datetime(2026, 10, 25, 11, tzinfo=UTC), 312.0)]
    assert "/stations/uuid-1/W/" in str(seen[0].url) and seen[0].url.params["start"] == "P3D"


def test_pegelonline_refused_answer_raises():
    async def go():
        transport = httpx.MockTransport(lambda r: httpx.Response(503))
        async with httpx.AsyncClient(transport=transport) as client:
            await _fetch_recent(client, "uuid-1", datetime(2026, 10, 25, tzinfo=UTC))

    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(go())


# --- Outlines --------------------------------------------------------------

SQUARE = [[11.0, 47.0], [11.1, 47.0], [11.1, 47.1], [11.0, 47.0]]


def test_outline_rings_from_each_geojson_shape():
    island = [[11.04, 47.04, 500.0], [11.05, 47.04, 500.0], [11.05, 47.05, 500.0]]
    multi = {"type": "MultiPolygon", "coordinates": [[SQUARE, island], [SQUARE]]}
    rings = outlines.rings_from_geojson({"type": "FeatureCollection", "features": [{"type": "Feature", "geometry": multi}]})
    # Closed rings lose their repeated last point; heights are dropped; open rings stay as they are.
    assert [len(r) for r in rings] == [3, 3, 3]
    assert rings[1][0] == (11.04, 47.04)
    feature = {"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [SQUARE]}}
    assert outlines.rings_from_geojson(feature) == [[(11.0, 47.0), (11.1, 47.0), (11.1, 47.1)]]
    with pytest.raises(ValueError, match="LineString"):
        outlines.rings_from_geojson({"type": "LineString", "coordinates": SQUARE})


def test_river_flow_line(tmp_path):
    shore = {"type": "Feature", "properties": {"role": "shore"}, "geometry": {"type": "Polygon", "coordinates": [SQUARE]}}
    flow = {"type": "Feature", "properties": {"role": "flow"},
            "geometry": {"type": "MultiLineString", "coordinates": [[[11.0, 47.0], [11.1, 47.1, 3.0]], [[11.1, 47.1], [11.2, 47.2]]]}}
    (tmp_path / "isar.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": [shore, flow]}))
    assert outlines.flow("isar", tmp_path) == [[(11.0, 47.0), (11.1, 47.1)], [(11.1, 47.1), (11.2, 47.2)]]
    flow["geometry"] = {"type": "LineString", "coordinates": [[11.0, 47.0], [11.1, 47.1]]}
    (tmp_path / "loisach.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": [flow]}))
    assert outlines.flow("loisach", tmp_path) == [[(11.0, 47.0), (11.1, 47.1)]]
    # A lake outline (no flow feature, or not a collection) and a missing file have no flow line.
    (tmp_path / "pond.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": [shore]}))
    (tmp_path / "tarn.geojson").write_text(json.dumps(shore["geometry"]))
    assert outlines.flow("pond", tmp_path) == outlines.flow("tarn", tmp_path) == outlines.flow("missing", tmp_path) == []


# --- Cloudflare analytics --------------------------------------------------

TODAY = date(2026, 11, 30)


def _cloudflare(answers, seen):
    """A client that answers each GraphQL query by the first of its fields found in `answers`."""
    def handler(request):
        seen.append(request)
        if request.url.path.endswith("/zones"):
            return httpx.Response(200, json=answers["zones"])
        query = json.loads(request.content)["query"]
        for field, answer in answers.items():
            if field != "zones" and field in query:
                return answer if isinstance(answer, httpx.Response) else httpx.Response(200, json=answer)
        return httpx.Response(400)
    return httpx.Client(transport=httpx.MockTransport(handler))


def _account(**groups):
    return {"data": {"viewer": {"accounts": [groups]}}}


@pytest.fixture
def token(monkeypatch):
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "t")
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "acc")
    monkeypatch.delenv("CLOUDFLARE_ZONE_ID", raising=False)


def test_cloudflare_readers_need_the_token(monkeypatch):
    for name in ("CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID"):
        monkeypatch.delenv(name, raising=False)
    assert cf.daily(TODAY) is None and cf.r2_daily(TODAY) is None and cf.r2_storage(TODAY) is None


def test_cloudflare_daily_rows(token):
    seen = []
    answer = _account(
        workersInvocationsAdaptive=[{"sum": {"requests": 1200}, "dimensions": {"date": "2026-11-29"}}],
        d1AnalyticsAdaptiveGroups=[{"sum": {"rowsWritten": 40, "rowsRead": 90}, "dimensions": {"date": "2026-11-29"}}],
    )
    rows = cf.daily(TODAY, days=7, client=_cloudflare({"workersInvocationsAdaptive": answer}, seen))
    assert {r["service"]: r["calls"] for r in rows} == {
        "cloudflare-workers": 1200, "cloudflare-d1-writes": 40, "cloudflare-d1-reads": 90}
    body = json.loads(seen[0].content)
    assert body["variables"] == {"a": "acc", "s": "2026-11-23", "e": "2026-11-30"}
    assert seen[0].headers["Authorization"] == "Bearer t"


def test_cloudflare_r2_operations_by_class(token):
    seen = []
    ops = [("PutObject", 30), ("ListObjects", 2), ("GetObject", 500), ("HeadObject", 5),
           ("DeleteObject", 9), ("AbortMultipartUpload", 1), ("SomethingNew", 1)]
    answer = _account(r2OperationsAdaptiveGroups=[
        {"sum": {"requests": n}, "dimensions": {"date": "2026-11-29", "actionType": a}} for a, n in ops])
    rows = cf.r2_daily(TODAY, days=90, client=_cloudflare({"r2OperationsAdaptiveGroups": answer}, seen))
    # Deletes are free; an unknown kind counts as a write, to be safe.
    assert rows == [
        {"day": "2026-11-29", "service": "cloudflare-r2-reads", "job": "all", "calls": 505},
        {"day": "2026-11-29", "service": "cloudflare-r2-writes", "job": "all", "calls": 33},
    ]
    # Cloudflare answers R2 for at most 30 days back.
    assert json.loads(seen[0].content)["variables"]["s"] == (TODAY - timedelta(days=cf.R2_MAX_DAYS)).isoformat()


def test_cloudflare_r2_storage_newest_day_of_all_buckets(token):
    def row(day, bucket, size, objects):
        return {"max": {"payloadSize": size, "metadataSize": 10, "objectCount": objects}, "dimensions": {"date": day, "bucketName": bucket}}

    answer = _account(r2StorageAdaptiveGroups=[
        row("2026-11-28", "rowfrog", 100, 1), row("2026-11-29", "rowfrog", 200, 3), row("2026-11-29", "spare", 50, 2)])
    got = cf.r2_storage(TODAY, client=_cloudflare({"r2StorageAdaptiveGroups": answer}, []))
    assert got == {"day": "2026-11-29", "bytes": 270, "objects": 5}
    assert cf.parse_r2_storage(_account(r2StorageAdaptiveGroups=[])) is None


@pytest.mark.parametrize("reply", [
    httpx.Response(500),
    httpx.Response(200, json={"errors": [{"message": "not authorized"}], "data": None}),
    httpx.Response(200, text="not json"),
    httpx.Response(200, json={"data": {"viewer": None}}),
])
def test_cloudflare_readers_give_none_when_cloudflare_fails(token, reply, capsys):
    fields = ("workersInvocationsAdaptive", "r2OperationsAdaptiveGroups", "r2StorageAdaptiveGroups")
    client = _cloudflare(dict.fromkeys(fields, reply), [])
    assert cf.daily(TODAY, client=client) is None
    assert cf.r2_daily(TODAY, client=client) is None
    assert cf.r2_storage(TODAY, client=client) is None
    assert capsys.readouterr().out.count("Cloudflare") == 3


def test_cloudflare_app_requests_look_up_the_zone(token):
    seen = []
    zone = {"viewer": {"zones": [{"all": [{"count": 10}], "v1": [{"count": 8}], "club_forecast": [{"count": 5}],
                                  "club_models": [{"count": 1}], "lake_view": [{"count": 2}]}]}}
    answers = {"zones": {"result": [{"id": "z1"}]}, "httpRequestsAdaptiveGroups": {"data": zone}}
    got = cf.app_requests(date(2026, 11, 29), client=_cloudflare(answers, seen))
    assert got == {"club-forecast": 4, "club-models": 1, "lake-view": 2, "maps": 0, "pictures": 0,
                   "status": 0, "other-files": 1, "backend": 2, "monitors": 0, "monitors-rowfrog": 0,
                   "monitors-raspiminga": 0, "monitors-raspiwoid": 0}
    assert seen[0].url.params["name"] == "rowfrog.com"
    assert json.loads(seen[1].content)["variables"] == {"z": "z1", "s": "2026-11-29T00:00:00Z", "e": "2026-11-30T00:00:00Z"}


def test_cloudflare_app_requests_use_the_set_zone_and_fail_softly(token, monkeypatch, capsys):
    seen = []
    no_zone = _cloudflare({"zones": {"result": []}}, seen)
    assert cf.app_requests(date(2026, 11, 29), client=no_zone) is None
    assert "zone rowfrog.com not found" in capsys.readouterr().out
    monkeypatch.setenv("CLOUDFLARE_ZONE_ID", " z9 ")
    assert cf.zone_id("t", client=no_zone) == "z9"
    unknown = _cloudflare({"httpRequestsAdaptiveGroups": {"data": {"viewer": {"zones": []}}}}, seen)
    assert cf.app_requests(date(2026, 11, 29), client=unknown) is None
    assert "zone not found" in capsys.readouterr().out


# --- Model check fetches ---------------------------------------------------

P = [mc.Point("a", "A", 47.9, 11.3, 1), mc.Point("b", "B", 48.0, 11.1, 1)]


def _hours(winds):
    return {"hourly": {"time": ["2026-11-29T10:00", "2026-11-29T11:00"], "wind_speed_10m": winds,
                       "wind_gusts_10m": [5.0, 6.0], "wind_direction_10m": [200, 210],
                       "temperature_2m": [4.0, 5.0], "precipitation": [0.0, 0.1]}}


def _open_meteo(seen):
    def handler(request):
        seen.append(request)
        model = request.url.params["models"]
        if model == "broken":
            return httpx.Response(400, json={"reason": "unknown model"})
        if model == "garbled":
            return httpx.Response(200, text="<html>")
        return httpx.Response(200, json=[_hours([3.0, 4.0]), _hours([None, None])])
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_model_check_forecasts_one_failing_model_does_not_stop_the_others():
    seen = []
    rows, log = mc.fetch_forecasts(_open_meteo(seen), P, ["broken", "icon_d2", "garbled"], datetime(2026, 11, 29, 4, 20, tzinfo=UTC))
    assert [(r["model"], r["point"], r["lead_h"]) for r in rows] == [("icon_d2", "a", 6), ("icon_d2", "a", 7)]
    assert log[0].startswith("broken: HTTPStatusError") and log[2].startswith("garbled: ")
    assert log[1] == "icon_d2: 2 hours, 1 of 2 points"
    assert seen[1].url.params["latitude"] == "47.9000,48.0000" and seen[1].url.params["forecast_hours"] == "48"


def test_model_check_archive_asks_for_the_past_days():
    seen = []
    rows, log = mc.fetch_archive(_open_meteo(seen), P, ["icon_d2", "broken"], 3, date(2026, 11, 30))
    assert {r["issued"] for r in rows} == {"archive"} and len(rows) == 2
    assert log[0] == "archive icon_d2: 2 hours" and log[1].startswith("archive broken: HTTPStatusError")
    params = seen[0].url.params
    assert (params["start_date"], params["end_date"]) == ("2026-11-27", "2026-11-29") and "forecast_hours" not in params


def test_model_check_rows_round_trip_through_the_files(tmp_path):
    rows = mc.rows_from_payload([_hours([3.0, 4.0]), _hours([1.0, 2.0])], P, "icon_d2", datetime(2026, 11, 29, 4, tzinfo=UTC))
    mc.write_rows(tmp_path / "forecasts" / "2026-11" / "29T04.csv.gz", rows[:2])
    mc.write_rows(tmp_path / "forecasts" / "2026-11" / "29T16.csv.gz", rows[2:])
    back = mc.read_rows(tmp_path)
    assert [(r["point"], r["wind"], r["water"]) for r in back] == [("a", "3.0", ""), ("a", "4.0", ""), ("b", "1.0", ""), ("b", "2.0", "")]
    with gzip.open(tmp_path / "forecasts" / "2026-11" / "29T04.csv.gz", "rt") as f:
        assert f.readline().strip() == ",".join(mc.FIELDS)


STATIONS = (
    "Stations_id von_datum bis_datum Stationshoehe geoBreite geoLaenge Stationsname Bundesland Abgabe\n"
    "----------- --------- ---------\n"
    "03739 19930101 20261129 586 48.0816 11.2836 Oberpfaffenhofen Bayern Frei\n"
)


def _zip(produkt: str) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("Metadaten_Geographie_03739.txt", "x")
        if produkt:
            z.writestr("produkt_zehn_min_ff_20250528_20261129_03739.txt", produkt)
    return out.getvalue()


def _dwd(seen, temp_fails=False, gust_files=True):
    def handler(request):
        seen.append(request.url.path)
        path = request.url.path
        if temp_fails and "/air_temperature/" in path:
            return httpx.Response(404)
        if path.endswith("Beschreibung_Stationen.txt"):
            return httpx.Response(200, content=STATIONS.replace("Oberpfaffenhofen", "Oberpfaffenhofen-Süd").encode("latin-1"))
        if path.endswith("/recent/"):
            if "/extreme_wind/" in path and not gust_files:
                return httpx.Response(200, text="<a href=\"other.zip\">")
            return httpx.Response(200, text='<a href="10minutenwerte_ff_03739_akt.zip">x</a>')
        if path.endswith("_akt.zip"):
            column = next(c for k, (folder, _, (c,)) in mc.PRODUCTS.items() if f"/{folder}/" in path)
            if "/air_temperature/" in path:
                return httpx.Response(200, content=_zip(""))
            return httpx.Response(200, content=_zip(f"STATIONS_ID;MESS_DATUM;QN;{column};eor\n3739;202611291000;3;4.2;eor\n"))
        return httpx.Response(404)
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_model_check_observations_from_the_nearest_dwd_station():
    seen = []
    obs, used, log = mc.observations(_dwd(seen, gust_files=False), P, date(2026, 11, 20))
    ten = datetime(2026, 11, 29, 10, tzinfo=UTC)
    assert obs["a"]["wind"] == obs["b"]["wind"] == {ten: 4.2}
    assert obs["a"]["gust"] == {} and obs["a"]["temp"] == {}  # no station file, and a zip without a produkt file
    assert used["a"]["wind"]["name"] == "Oberpfaffenhofen-Süd" and used["a"]["wind"]["station"] == "03739"
    assert log == []
    # Each list, folder and station file is read once for both points.
    assert len(seen) == len(set(seen)) == 8


def test_model_check_observations_note_failures_and_far_stations():
    seen = []
    far = [mc.Point("z", "Far", 53.5, 10.0, 1)]
    obs, used, log = mc.observations(_dwd(seen), far, date(2026, 11, 20))
    assert obs == {} and used == {}
    assert log == ["z wind: no DWD station within 35 km", "z gust: no DWD station within 35 km", "z temp: no DWD station within 35 km"]
    obs, used, log = mc.observations(_dwd(seen, temp_fails=True), P[:1], date(2026, 11, 20))
    assert set(obs["a"]) == {"wind", "gust"} and log[0].startswith("a temp: HTTPStatusError")
