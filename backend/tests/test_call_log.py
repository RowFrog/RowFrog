"""Calls by category (rowfrog.call_log, call_costs, decision 0069)."""

from __future__ import annotations

import asyncio
import gzip
import json
import re
from datetime import UTC, date, datetime
from pathlib import Path

import httpx
import pytest

from rowfrog import call_costs, call_log, cloudflare_usage, source_status, usage
from rowfrog.sources import open_meteo

NOW = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)


@pytest.fixture
def net(monkeypatch, tmp_path):
    """httpx's real transports answered without a network; the counter's POSTs collected."""
    answers: dict[str, object] = {}
    posts: list[dict] = []

    def answer(request):
        if request.url.host == "api.rowfrog.com" and request.url.path == "/calls":
            what = answers.get("calls", 200)
            if what == 200:
                posts.append(json.loads(request.content))
            return httpx.Response(what, json={"ok": True}, request=request)
        what = answers.get(request.url.host, 200)
        if isinstance(what, Exception):
            raise what
        if isinstance(what, str):
            return httpx.Response(429, text=what, request=request)
        return httpx.Response(what, json={}, request=request)

    async def answer_async(self, request):
        return answer(request)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda self, request: answer(request))
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", answer_async)
    monkeypatch.setattr(source_status, "_HOOKED", False)
    monkeypatch.setattr(source_status, "RECORDER", None)
    monkeypatch.setattr(source_status, "LISTENERS", [])
    monkeypatch.setattr(call_log, "LOG", None)
    monkeypatch.delenv("SOURCES_STATUS", raising=False)
    monkeypatch.setenv("CALL_LOG_DIR", str(tmp_path / "state" / "call_log"))
    monkeypatch.setenv("CALL_LOG_ARCHIVE", str(tmp_path / "archive"))
    monkeypatch.setenv("SERVICES_STATE", str(tmp_path / "services_state.json"))
    monkeypatch.setenv("RW_USAGE_KEY", "secret")
    return answers, posts


def by_key(post: dict) -> dict[tuple[str, str, str], dict]:
    return {(l["service"], l["category"], l["part"]): l for l in post["lines"]}


def test_every_open_meteo_request_gets_its_category():
    def cat(params, url=open_meteo.BASE_URL):
        u = httpx.URL(url)
        return call_log.open_meteo_category(u.host, u.path, params)

    club = open_meteo.request_params((47.9, 11.1), 60)
    lake = open_meteo.request_params((47.9, 11.1), 60, hourly=open_meteo.LAKE_HOURLY)
    outlook = open_meteo.request_params((47.9, 11.1), open_meteo.OUTLOOK_HOURS, open_meteo.OUTLOOK_PAST_HOURS)
    uv = {**{k: v for k, v in outlook.items() if k != "models"}, "hourly": "uv_index"}
    assert cat(club) == "club-48h"
    assert cat(lake) == "lake-views"
    assert cat(outlook) == "outlook"
    assert cat(uv) == "uv"
    fog = open_meteo.request_params((47.9, 11.1), 168, 24, hourly=["visibility"], models="ecmwf_ifs")
    assert cat(fog) == "fog-ifs", "not counted as outlook although it reaches back 24 hours"
    assert cat(open_meteo.request_params((47.9, 11.1), 60, models="ecmwf_ifs025")) == "other-models"
    assert cat(open_meteo.daily_params(47.9, 11.1)) == "daily-mean"
    assert cat({"daily": "temperature_2m_mean"}, open_meteo.ARCHIVE_URL) == "archive"
    assert cat({}, open_meteo.META_URL.format(model="dwd_icon_d2")) == "model-run-check"


@pytest.mark.parametrize("source,url,category", [
    ("dwd", "https://maps.dwd.de/geoserver/dwd/wms?x=1", "radar"),
    ("dwd", "https://maps.dwd.de/geoserver/dwd/ows", "warnings"),
    ("dwd", "https://opendata.dwd.de/weather/alerts/cap/COMMUNEUNION_DWD_STAT/x.zip", "warnings"),
    ("dwd", "https://opendata.dwd.de/weather/nwp/icon-d2/grib/09/t_2m/x.grib2.bz2", "weather-maps"),
    ("dwd", "https://opendata.dwd.de/climate_environment/CDC/observations_germany/climate/10_minutes/x", "observations"),
    ("copernicus", "https://identity.dataspace.copernicus.eu/auth/realms/CDSE/protocol/openid-connect/token", "token"),
    ("copernicus", "https://sh.dataspace.copernicus.eu/api/v1/catalog/1.0.0/search", "picture-search"),
    ("copernicus", "https://sh.dataspace.copernicus.eu/api/v1/process", "pictures"),
    ("copernicus", "https://catalogue.dataspace.copernicus.eu/odata/v1/Products", "ice-search"),
    ("copernicus", "https://download.dataspace.copernicus.eu/odata/v1/Products(1)/$value", "ice-download"),
    ("planetary", "https://planetarycomputer.microsoft.com/api/stac/v1/search", "landsat-search"),
    ("planetary", "https://planetarycomputer.microsoft.com/api/sas/v1/token/landsat-c2-l2", "token"),
    ("planetary", "https://landsateuwest.blob.core.windows.net/x.tif", "landsat-download"),
    ("gkd", "https://www.gkd.bayern.de/en/lakes/watertemperature/bayern/1/current-values/table", "water-temperature"),
    ("gkd", "https://www.gkd.bayern.de/en/lakes/waterlevel/bayern/1/current-values/table", "water-level"),
    ("gkd", "https://www.gkd.bayern.de/en/meteo/wind/isar/1/current-values/table", "wind"),
    ("gkd", "https://www.gkd.bayern.de/en/meteo/air-temperature/isar/1/current-values/table", "air-temperature"),
    ("pegelonline", "https://www.pegelonline.wsv.de/webservices/rest-api/v2/stations/x/WT/measurements.json", "water-temperature"),
    ("pegelonline", "https://www.pegelonline.wsv.de/webservices/rest-api/v2/stations/x/W/measurements.json", "water-level"),
    ("dwd", "https://opendata.dwd.de/weather/nwp/v1/m/icon-d2-ruc/p/VIS/r/2026-12-06T12:00/s/PT003H00M.grib2", "icon-d2-ruc"),
    ("dwd", "https://opendata.dwd.de/weather/nwp/v1/m/icon-d2/p/T_2M/r/2026-12-06T12:00/s/PT030H00M.grib2", "icon-d2"),
    ("dwd", "https://opendata.dwd.de/weather/nwp/v1/m/icon-eu/p/T_2M/r/2026-12-06T12:00/s/PT060H00M.grib2", "icon-eu"),
    ("dwd", "https://opendata.dwd.de/weather/nwp/v1/m/icon/p/T_2M/r/2026-12-06T12:00/s/PT150H00M.grib2", "icon-global"),
    ("dwd", "https://opendata.dwd.de/weather/nwp/icon-d2/grib/12/t_2m/x.grib2.bz2", "weather-maps"),
    ("bafu", "https://api.existenz.ch/apiv1/hydro/latest", "water-stations"),
    ("meteoalarm", "https://feeds.meteoalarm.org/api/v1/warnings/feeds-switzerland", "warnings"),
    ("geosphere", "https://warnungen.zamg.at/wsapp/api/getWarningsForCoords", "warnings"),
    ("rowfrogapi", "https://api.rowfrog.com/usage", "usage-read"),
    ("cloudflare", "https://api.cloudflare.com/client/v4/graphql", "analytics"),
])
def test_other_services_by_address(source, url, category):
    u = httpx.URL(url)
    assert source_status.source_for(u.host) == source
    assert call_log.category_for(source, u.host, u.path) == category


def test_a_run_sends_its_lines_once_and_keeps_them_on_the_pi(net, tmp_path):
    answers, posts = net
    call_log.start("publish")

    async def go():
        async with httpx.AsyncClient() as client:
            with call_log.part(True):
                # 2 used clubs in the cold band: 16 variables, Schneeregen's 2 on a line of their own.
                await open_meteo._get(client, open_meteo.BASE_URL, {
                    **open_meteo.request_params((47.9, 11.1), 60, hourly=open_meteo.HOURLY + ["rain", "snowfall"]),
                    "latitude": "47.9,47.8", "longitude": "11.1,11.2"})
            with call_log.part(False):
                await open_meteo._get(client, open_meteo.BASE_URL, open_meteo.request_params((47.9, 11.1), 60, hourly=open_meteo.LAKE_HOURLY))

    asyncio.run(go())
    with httpx.Client() as client:
        client.get("https://maps.dwd.de/geoserver/dwd/wms")
        client.get("http://localhost:8000/v1/clubs")  # local: never counted
    post = call_log.finish(now=NOW)

    lines = by_key(post)
    assert set(lines) == {("open-meteo", "club-48h", "used"), ("open-meteo", "sleet", "used"),
                          ("open-meteo", "lake-views", "other"), ("dwd", "radar", "all")}
    club = lines[("open-meteo", "club-48h", "used")]
    assert club["requests"] == 1 and club["points"] == 2 and club["calls"] == 3.0
    assert club["variables"] == ",".join(sorted(open_meteo.HOURLY))
    sleet = lines[("open-meteo", "sleet", "used")]
    assert sleet["requests"] == 0 and sleet["calls"] == 0.4 and sleet["variables"] == "rain,snowfall"
    assert lines[("open-meteo", "lake-views", "other")]["calls"] == 1.0
    assert lines[("dwd", "radar", "all")] == {**lines[("dwd", "radar", "all")], "requests": 1, "calls": 0, "points": 0}
    assert posts == [post] and post["job"] == "publish" and post["day"] == "2026-11-28"

    day_file = tmp_path / "state" / "call_log" / "2026-11-28.jsonl"
    kept = [json.loads(l) for l in day_file.read_text().splitlines()]
    assert len(kept) == 1 and kept[0]["run"] == post["run"] and kept[0]["net"] == "ok"
    assert not (tmp_path / "state" / "call_log" / "outbox.json").exists()
    assert call_log.finish(now=NOW) is None  # finished: nothing more to send


def test_unsent_lines_wait_in_the_outbox_and_go_with_the_next_run(net, tmp_path):
    answers, posts = net
    answers["calls"] = 503
    answers["www.gkd.bayern.de"] = httpx.ConnectError("no network")
    (tmp_path / "services_state.json").write_text(json.dumps({"state": "down", "time": "2026-11-28T11:58:00Z"}))
    call_log.start("publish")
    with httpx.Client() as client, pytest.raises(httpx.ConnectError):
        client.get("https://www.gkd.bayern.de/en/lakes/watertemperature/bayern/1/current-values/table")
    first = call_log.finish(now=NOW)
    gkd = by_key(first)[("gkd", "water-temperature", "all")]
    assert gkd["failed"] == 1 and gkd["offline"] == 1
    outbox = tmp_path / "state" / "call_log" / "outbox.json"
    assert json.loads(outbox.read_text()) == [first] and posts == []

    answers["calls"] = 200
    call_log.start("publish")
    with httpx.Client() as client:
        client.get("https://api.existenz.ch/apiv1/hydro/latest")
    second = call_log.finish(now=NOW.replace(minute=30))
    assert [p["run"] for p in posts] == [first["run"], second["run"]]
    assert by_key(second)[("bafu", "water-stations", "all")]["offline"] == 0  # the connection monitor's state is too old now
    assert not outbox.exists()
    assert len((tmp_path / "state" / "call_log" / "2026-11-28.jsonl").read_text().splitlines()) == 2


def test_without_a_key_the_lines_stay_on_the_pi(net, tmp_path, monkeypatch):
    monkeypatch.delenv("RW_USAGE_KEY")
    answers, posts = net
    call_log.start("model-check")
    with httpx.Client() as client:
        client.get("https://api.open-meteo.com/v1/forecast", params={
            "latitude": "47.9", "longitude": "11.1", "hourly": "wind_speed_10m,temperature_2m",
            "models": "icon_d2,ecmwf_ifs025", "forecast_hours": "48"})
    post = call_log.finish(now=NOW)
    assert by_key(post)[("open-meteo", "other-models", "all")]["calls"] == 2.0  # 2 models count twice
    assert posts == [] and not (tmp_path / "state" / "call_log" / "outbox.json").exists()


def test_the_daily_limit_answer_gets_a_line(net):
    answers, posts = net
    answers["api.open-meteo.com"] = '{"error":true,"reason":"Daily API request limit exceeded. Please try again tomorrow."}'
    call_log.start("publish")

    async def go():
        async with httpx.AsyncClient() as client:
            with pytest.raises(httpx.HTTPStatusError):
                await open_meteo._get(client, open_meteo.BASE_URL, open_meteo.request_params((47.9, 11.1), 60))

    asyncio.run(go())
    lines = by_key(call_log.finish(now=NOW))
    assert lines[("open-meteo", "limit-exceeded", "all")]["requests"] == 1
    assert lines[("open-meteo", "club-48h", "all")]["failed"] == 1


def test_past_months_are_packed(tmp_path, monkeypatch):
    base = tmp_path / "state" / "call_log"
    base.mkdir(parents=True)
    monkeypatch.setenv("CALL_LOG_ARCHIVE", str(tmp_path / "archive"))
    (base / "2026-10-30.jsonl").write_text('{"run":"a"}\n')
    (base / "2026-10-31.jsonl").write_text('{"run":"b"}\n')
    (base / "2026-11-01.jsonl").write_text('{"run":"c"}\n')
    packs = call_log.pack_months(base, date(2026, 11, 28))
    assert packs == [tmp_path / "archive" / "2026" / "call_log_2026-10.jsonl.gz"]
    assert gzip.decompress(packs[0].read_bytes()).decode() == '{"run":"a"}\n{"run":"b"}\n'
    assert sorted(p.name for p in base.iterdir()) == ["2026-11-01.jsonl"]
    # A late day file of a packed month goes into the same pack.
    (base / "2026-10-29.jsonl").write_text('{"run":"z"}\n')
    call_log.pack_months(base, date(2026, 11, 28))
    assert gzip.decompress(packs[0].read_bytes()).decode().splitlines() == ['{"run":"a"}', '{"run":"b"}', '{"run":"z"}']


def test_the_archive_sits_next_to_the_state(monkeypatch):
    monkeypatch.delenv("CALL_LOG_ARCHIVE", raising=False)
    assert call_log.archive_folder(Path("/home/rowfrog/data/rowfrog/state/call_log")) == Path("/home/rowfrog/data/rowfrog/archive")


ROWS = [
    {"day": "2026-11-27", "job": "publish", "service": "open-meteo", "category": "club-48h", "part": "used",
     "requests": 40, "failed": 1, "offline": 0, "points": 400, "calls": 560.0, "variables": "cape,temperature_2m"},
    {"day": "2026-11-27", "job": "publish", "service": "open-meteo", "category": "lake-views", "part": "other",
     "requests": 80, "failed": 0, "offline": 0, "points": 4000, "calls": 4000.0, "variables": "cape"},
    {"day": "2026-11-27", "job": "publish", "service": "dwd", "category": "radar", "part": "used",
     "requests": 960, "failed": 2, "offline": 2, "points": 0, "calls": 0.0, "variables": ""},
    {"day": "2026-11-26", "job": "publish", "service": "open-meteo", "category": "club-48h", "part": "used",
     "requests": 40, "failed": 0, "offline": 0, "points": 400, "calls": 440.0, "variables": "cape,temperature_2m"},
]


def test_report_and_summary():
    app = {"club-forecast": 120, "lake-view": 30, "maps": 900, "backend": 60}
    text = call_costs.report(ROWS, date(2026, 11, 28), app)
    assert "## Calls by category, 2026-11-27" in text
    assert "| open-meteo | lake-views | other | publish | 4,000.0 | 80 | 0.0 | 0 | 4,000 | 2,000.0 | cape |" in text
    assert "| dwd | radar | used | publish | 0.0 | 960 | 0.0 | 2 (2 offline) |" in text
    assert "12% for used clubs and lakes" in text
    assert "| maps | 900 |" in text
    body = call_costs.summary(ROWS, date(2026, 11, 28), NOW, app)
    assert body["day"] == "2026-11-27" and body["ok"] and body["app"] == app
    assert body["services"][0] == {"key": "open-meteo", "calls": 4560.0, "requests": 120, "failed": 1, "bytes_in": 0}
    assert body["open_meteo"]["top"][0] == {"category": "lake-views", "calls": 4000.0, "share": 0.8772}
    assert body["open_meteo"]["used_share"] == 0.1228
    assert call_costs.summary(None, date(2026, 11, 28), NOW)["ok"] is False
    assert "could not be read" in call_costs.report(None, date(2026, 11, 28))
    post = call_costs.app_post(app, date(2026, 11, 27))
    assert post["run"] == "app-2026-11-27" and post["job"] == "app" and len(post["lines"]) == 4


def test_app_side_from_cloudflare_analytics():
    answer = {"data": {"viewer": {"zones": [{
        "all": [{"count": 1100}], "v1": [{"count": 1000}], "club_forecast": [{"count": 150}],
        "club_models": [{"count": 30}], "lake_view": [{"count": 40}], "maps": [{"count": 600}],
        "pictures": [{"count": 20}], "status": [{"count": 10}], "monitors": [{"count": 7}],
        "monitors_raspiminga": [{"count": 3}]}]}}}
    assert cloudflare_usage.app_kinds(answer) == {
        "club-forecast": 120, "club-models": 30, "lake-view": 40, "maps": 600, "pictures": 20,
        "status": 10, "other-files": 180, "backend": 100,
        "monitors": 7, "monitors-rowfrog": 0, "monitors-raspiminga": 3, "monitors-raspiwoid": 0}
    query = cloudflare_usage.app_query()
    # One count per Pi page address (owner 25 Dec 2026: all four).
    for alias, host in (("monitors", "monitors.rowfrog.com"), ("monitors_rowfrog", "monitors-rowfrog.rowfrog.com"),
                        ("monitors_raspiminga", "monitors-raspiminga.rowfrog.com"), ("monitors_raspiwoid", "monitors-raspiwoid.rowfrog.com")):
        assert f'{alias}: httpRequestsAdaptiveGroups' in query and f'clientRequestHTTPHost: "{host}"' in query
    assert "monitor.rowfrog.com" not in query
    # The Pi pages are their own service in the call lines, one category per address, never part of rowfrog-api.
    post = call_costs.app_post({"maps": 600, "monitors": 7, "monitors-raspiminga": 3, "monitors-raspiwoid": 0}, date(2026, 11, 27))
    assert {(l["service"], l["category"], l["requests"]) for l in post["lines"]} == {
        ("rowfrog-api", "maps", 600), ("monitor", "monitors", 7), ("monitor", "monitors-raspiminga", 3)}
    assert 'clientRequestPath_like: "/v1/lakes/%/view"' in query and "zoneTag: $z" in query
    with pytest.raises(ValueError):
        cloudflare_usage.app_kinds({"errors": [{"message": "no access"}]})


def test_app_side_without_a_token_is_none(monkeypatch):
    monkeypatch.delenv("CLOUDFLARE_API_TOKEN", raising=False)
    assert cloudflare_usage.app_requests(date(2026, 11, 27)) is None


def test_report_lines_and_calls(monkeypatch):
    monkeypatch.setenv("RW_USAGE_KEY", "secret")
    seen = []

    def handler(request):
        seen.append((request.method, request.url.path))
        if request.method == "GET":
            return httpx.Response(200, json={"days": 8, "rows": ROWS})
        return httpx.Response(200, json={"ok": True})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    assert usage.report_lines({"run": "r", "job": "publish", "day": "2026-11-28", "lines": []}, client)
    assert usage.calls(8, client) == ROWS
    assert seen == [("POST", "/calls"), ("GET", "/calls")]


def test_report_budget(monkeypatch):
    monkeypatch.setenv("RW_USAGE_KEY", "secret")
    seen = []

    def handler(request):
        seen.append((request.method, request.url.path, request.headers["Authorization"], json.loads(request.content)))
        return httpx.Response(200, json={"ok": True})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    report = {"kind": "budget", "day": "2026-11-29", "time": "2026-11-29T06:10:25Z", "summary": {"version": 1}, "markdown": "# Usage limits"}
    assert usage.report_budget(report, client)
    assert seen == [("POST", "/reports", "Bearer secret", report)]
    failing = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    assert not usage.report_budget(report, failing)
    monkeypatch.delenv("RW_USAGE_KEY")
    assert not usage.report_budget(report, client)


def test_a_run_sends_its_info_with_failures_and_reasons(net, tmp_path):
    answers, posts = net
    answers["maps.dwd.de"] = 503
    answers["www.gkd.bayern.de"] = httpx.ReadTimeout("slow")
    (tmp_path / "services_state.json").write_text(json.dumps({"state": "partial", "time": "2026-11-28T11:58:00Z"}))
    call_log.start("publish")
    with httpx.Client() as client:
        client.get("https://maps.dwd.de/geoserver/dwd/wms")
        client.get("https://maps.dwd.de/geoserver/dwd/wms")
        with pytest.raises(httpx.ReadTimeout):
            client.get("https://www.gkd.bayern.de/en/lakes/watertemperature/bayern/1/current-values/table")
    call_log.run_info("ok", clubs={"fresh": 5, "kept": 1, "none": 0})
    call_log.run_info(views=4)
    post = call_log.finish(now=NOW)
    info = post["info"]
    assert info["status"] == "ok" and info["net"] == "partial"
    assert info["summary"] == {"clubs": {"fresh": 5, "kept": 1, "none": 0}, "views": 4, "calls": {}}
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", info["start"]) and info["seconds"] >= 0
    assert [(f["service"], f["failed"], f["reasons"]) for f in info["failures"]] == [
        ("dwd", 2, {"http-503": 2}), ("gkd", 1, {"timeout": 1})]
    assert posts == [post]


def test_a_run_without_requests_still_sends_its_info(net, tmp_path):
    answers, posts = net
    call_log.start("publish")
    post = call_log.finish(now=NOW)
    assert post["lines"] == [] and post["info"]["status"] == "unknown" and post["info"]["net"] == "none"
    assert posts == [post]


def test_the_connection_state_for_the_info(tmp_path, monkeypatch):
    path = tmp_path / "s.json"
    monkeypatch.setenv("SERVICES_STATE", str(path))
    assert call_log.services_state(NOW) == "none"
    path.write_text(json.dumps({"state": "ok", "time": "2026-11-28T09:00:00Z"}))
    assert call_log.services_state(NOW) == "old"
    path.write_text("not json")
    assert call_log.services_state(NOW) == "old"
    path.write_text(json.dumps({"state": "LAN!", "time": "2026-11-28T11:59:00Z"}))
    assert call_log.services_state(NOW) == "lan"


def test_each_line_carries_its_bytes_without_a_status_file(net):
    """The DWD model files on lines of their own, with what they brought (no sources_status.json set)."""
    call_log.start("dwd-download")
    with httpx.Client() as client:
        client.get("https://opendata.dwd.de/weather/nwp/v1/m/icon-d2-ruc/p/VIS/r/2026-12-06T12:00/s/PT003H00M.grib2")
        client.get("https://opendata.dwd.de/weather/nwp/v1/m/icon-d2-ruc/p/VIS/r/2026-12-06T12:00/s/PT004H00M.grib2")
        client.get("https://opendata.dwd.de/weather/nwp/v1/m/icon-eu/p/T_2M/r/2026-12-06T12:00/s/PT060H00M.grib2")
    assert source_status.RECORDER is None
    lines = by_key(call_log.finish(now=NOW))
    ruc, eu = lines[("dwd", "icon-d2-ruc", "all")], lines[("dwd", "icon-eu", "all")]
    assert ruc["requests"] == 2 and eu["requests"] == 1
    # Each mock answer: headers plus the body "{}"; each request: its line and headers.
    assert ruc["bytes_in"] == 2 * eu["bytes_in"] and eu["bytes_in"] > len(b"{}")
    assert ruc["bytes_out"] > eu["bytes_out"] > 0


def test_old_lines_without_bytes_still_add_up():
    rows = [{"day": "2026-11-27", "job": "publish", "service": "dwd", "category": "radar", "part": "all",
             "requests": 3, "failed": 0, "points": 0, "calls": 0.0},
            {"day": "2026-11-27", "job": "publish", "service": "dwd", "category": "radar", "part": "all",
             "requests": 2, "failed": 0, "points": 0, "calls": 0.0, "bytes_in": 5000, "bytes_out": 300}]
    [line] = call_log.summary_lines(rows)
    assert line["requests"] == 5 and line["bytes_in"] == 5000 and line["bytes_out"] == 300


@pytest.mark.parametrize("name, kind", [
    ("clubs/mrc-1880/forecast", "club-forecast"),
    ("clubs/mrc-1880/models/icon_d2/forecast", "club-models"),
    ("lakes/starnberger-see/view", "lake-view"),
    ("lakes/starnberger-see/satellite", "pictures"),
    ("lakes/starnberger-see/2026-12-01.jpg", "pictures"),
    ("lakes/starnberger-see/ice.png", "pictures"),
    ("maps/2026-12-06T12/wind/47_11.png", "maps"),
    ("status/model-runs", "status"),
    ("lakes/index", "other-files"),
])
def test_uploads_by_kind_of_file(name, kind):
    assert call_log.upload_kind(name) == kind


def test_an_upload_batch_is_a_line_per_kind(monkeypatch):
    monkeypatch.setattr(call_log, "LOG", call_log.Log())
    names = ["clubs/a/forecast", "clubs/b/forecast", "lakes/c/view"]
    call_log.uploaded(names, {"clubs/a/forecast": 100, "clubs/b/forecast": 50, "lakes/c/view": 3000}, True)
    call_log.uploaded(["maps/r/x.png"], {}, False, "exit-1")
    lines = {(l["service"], l["category"]): l for l in call_log.current_rows()}
    assert lines[("r2", "club-forecast")] == {**lines[("r2", "club-forecast")], "requests": 2, "failed": 0, "bytes_out": 150}
    assert lines[("r2", "lake-view")]["bytes_out"] == 3000
    assert lines[("r2", "maps")]["failed"] == 1 and lines[("r2", "maps")]["bytes_out"] == 0


def test_services_state_path(tmp_path, monkeypatch):
    """SERVICES_STATE when set, else services_state.json in ~/data/connection (decision 0100)."""
    monkeypatch.delenv("SERVICES_STATE", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    assert call_log.services_state_path() == tmp_path / "data" / "connection" / "services_state.json"
    monkeypatch.setenv("SERVICES_STATE", str(tmp_path / "elsewhere.json"))
    assert call_log.services_state_path() == tmp_path / "elsewhere.json"

