"""The publishing job's schedule and satellite picture choices (scripts/publish_static.py)."""

import asyncio
import importlib.util
import sys
import types
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from rowfrog.sources import open_meteo, sentinel2

_spec = importlib.util.spec_from_file_location(
    "publish_static", Path(__file__).resolve().parents[2] / "scripts" / "publish_static.py"
)
publish = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(publish)


def utc(day, hour, minute=0):
    return datetime(2026, 10, day, hour, minute, tzinfo=UTC)


def test_weather_is_loaded_once_per_model_run():
    # The 09 UTC run is ready at 11:30; a forecast from 11:40 stays until the 12 UTC run is ready at 14:30.
    assert not publish.due(utc(23, 11, 40), utc(23, 14, 0), 3)
    assert publish.due(utc(23, 11, 40), utc(23, 14, 30), 3)
    assert publish.due(None, utc(23, 14, 0), 3)


def test_weather_waits_for_the_model_run_open_meteo_really_has(monkeypatch):
    # 12 UTC run not on Open-Meteo yet at 14:31: the 09 UTC run (there since 11:25) stays, no call.
    monkeypatch.setattr(publish.this_run, "model_run", open_meteo.ModelRun(utc(23, 9), utc(23, 11, 25)))
    assert not publish.due(utc(23, 11, 35), utc(23, 14, 31), 3)
    # It came at 14:40: the 15:00 run loads it, and the forecast from 15:00 then stays.
    monkeypatch.setattr(publish.this_run, "model_run", open_meteo.ModelRun(utc(23, 12), utc(23, 14, 40)))
    assert publish.due(utc(23, 11, 35), utc(23, 15, 0), 3)
    assert not publish.due(utc(23, 15, 0), utc(23, 15, 30), 3)
    # Clubs on the 6-hour plan take the 12 UTC run, not the 09 UTC one.
    assert publish.last_ready(utc(23, 15, 0), 6) == utc(23, 14, 40)
    monkeypatch.setattr(publish.this_run, "model_run", open_meteo.ModelRun(utc(23, 9), utc(23, 11, 25)))
    assert publish.last_ready(utc(23, 12, 0), 6) == utc(23, 8, 25)


def test_newest_run_reads_open_meteos_meta_file():
    import asyncio

    import httpx

    def answer(request):
        assert request.url.path == "/data/dwd_icon_d2/static/meta.json"
        return httpx.Response(200, json={"last_run_initialisation_time": 1793268000,
                                         "last_run_availability_time": 1793276400})

    async def ask():
        async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
            return await open_meteo.newest_run(client)

    run = asyncio.run(ask())
    assert run.started == datetime.fromtimestamp(1793268000, UTC)
    assert run.available - run.started == timedelta(hours=2, minutes=20)


def test_newest_run_follows_open_meteos_redirect():
    # Since 2 Dec 2026 dwd_icon_d2 answers 307 and points to dwd_icon_d2_native.
    import asyncio

    import httpx

    def answer(request):
        if request.url.path == "/data/dwd_icon_d2/static/meta.json":
            return httpx.Response(307, headers={"Location": "/data/dwd_icon_d2_native/static/meta.json"})
        assert request.url.path == "/data/dwd_icon_d2_native/static/meta.json"
        return httpx.Response(200, json={"last_run_initialisation_time": 1793268000,
                                         "last_run_availability_time": 1793276400})

    async def ask():
        async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
            return await open_meteo.newest_run(client)

    assert asyncio.run(ask()).started == datetime.fromtimestamp(1793268000, UTC)


def test_a_newest_run_hours_old_is_not_believed(monkeypatch, capsys):
    # 30 Nov to 2 Dec 2026: Open-Meteo kept naming the 30 Nov 15 UTC run, and no weather was due.
    async def stuck(client, model="dwd_icon_d2", **_):
        return open_meteo.ModelRun(datetime(2026, 11, 30, 15, tzinfo=UTC),
                                   datetime(2026, 11, 30, 16, 26, tzinfo=UTC))

    monkeypatch.setattr(open_meteo, "newest_run", stuck)
    monkeypatch.setattr(publish.this_run, "counts", publish.RunCounts())
    monkeypatch.setattr(publish.this_run, "model_run", None)  # put back after the test
    state = publish.State(None)
    now = datetime(2026, 12, 1, 10, 30, tzinfo=UTC)
    publish.check_model_run(state, now)
    assert publish.this_run.model_run is None
    assert publish.this_run.counts.model_run == "too-old"
    assert "not believed" in capsys.readouterr().out
    # Back on the clock: weather loaded on 30 Nov is due again.
    assert publish.due(datetime(2026, 11, 30, 16, 30, tzinfo=UTC), now, 3)
    # A run 4 hours old is the newest one, and is kept.
    publish.check_model_run(state, datetime(2026, 11, 30, 19, 0, tzinfo=UTC))
    assert publish.this_run.model_run is not None and publish.this_run.counts.model_run == "2026-11-30T15:00:00+00:00"


def test_a_failed_ask_keeps_the_run_seen_last(monkeypatch, capsys):
    # 13 Dec 2026 12 UTC: meta.json did not answer once; the used clubs loaded again by the clock
    # and their files lost the "Model run" line. The run seen at 11 UTC stands in instead.
    import httpx

    async def down(client, model="dwd_icon_d2", **_):
        raise httpx.ConnectTimeout("no answer")

    monkeypatch.setattr(open_meteo, "newest_run", down)

    async def no_wait(seconds):
        pass

    monkeypatch.setattr(publish.asyncio, "sleep", no_wait)
    monkeypatch.setattr(publish.this_run, "counts", publish.RunCounts())
    monkeypatch.setattr(publish.this_run, "model_run", None)  # put back after the test
    state = publish.State(None)
    state.model_runs = [{"started": "2026-12-13T09:00:00+00:00", "available": "2026-12-13T10:28:50+00:00",
                         "seen": "2026-12-13T11:00:01+00:00"}]
    now = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)
    publish.check_model_run(state, now)
    assert publish.this_run.model_run.started == datetime(2026, 12, 13, 9, tzinfo=UTC)
    assert publish.this_run.model_run.available == datetime(2026, 12, 13, 10, 28, 50, tzinfo=UTC)
    assert publish.this_run.counts.model_run == "unknown"
    assert "keeping the run seen last" in capsys.readouterr().out
    # Weather loaded at 11:00 from that run is not due again.
    assert not publish.due(datetime(2026, 12, 13, 11, 0, tzinfo=UTC), now, 3)
    # A run seen last more than 6 hours ago is not kept: back on the clock.
    publish.check_model_run(state, datetime(2026, 12, 13, 15, 30, tzinfo=UTC))
    assert publish.this_run.model_run is None
    # Nothing seen yet: on the clock as before.
    publish.check_model_run(publish.State(None), now)
    assert publish.this_run.model_run is None


class FakeOpenMeteo:
    """meta.json answering in turn with the given codes ("timeout": no answer in the time allowed),
    on a clock that moves only by the check's waits and the timeouts."""

    def __init__(self, monkeypatch, answers):
        import httpx

        self.answers, self.now, self.asked_at, self.timeouts = list(answers), 0.0, [], []
        real_client = httpx.AsyncClient
        monkeypatch.setattr(httpx, "AsyncClient", lambda: real_client(transport=httpx.MockTransport(self.answer)))
        monkeypatch.setattr(publish, "seconds_now", lambda: self.now)

        async def wait(seconds):
            self.now += seconds

        monkeypatch.setattr(publish.asyncio, "sleep", wait)
        monkeypatch.setattr(publish.this_run, "counts", publish.RunCounts())
        monkeypatch.setattr(publish.this_run, "model_run", None)  # put back after the test

    def answer(self, request):
        import httpx

        timeout = request.extensions["timeout"]["read"]
        self.asked_at.append(self.now)
        self.timeouts.append(timeout)
        code = self.answers.pop(0)
        if code == "timeout":
            self.now += timeout
            raise httpx.ReadTimeout("no answer", request=request)
        if code != 200:
            return httpx.Response(code)
        return httpx.Response(200, json={"last_run_initialisation_time": 1797152400,
                                         "last_run_availability_time": 1797157730})


NOON = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)


def test_a_busy_open_meteo_is_asked_again(monkeypatch, capsys):
    # 503 at the full hour twice, then an answer at 30 s: the run is known and nothing falls back.
    fake = FakeOpenMeteo(monkeypatch, [503, 503, 200])
    publish.check_model_run(publish.State(None), NOON)
    assert fake.asked_at == [0, 10, 30]
    assert publish.this_run.model_run.started == datetime(2026, 12, 13, 9, tzinfo=UTC)
    assert publish.this_run.counts.model_run == "2026-12-13T09:00:00+00:00"
    out = capsys.readouterr().out
    assert out.count("newest model run: HTTP 503 after") == 2 and out.count("asking again") == 2


def test_the_checks_503s_do_not_take_open_meteo_down():
    # outage.py point 8: three 503s to the check leave Open-Meteo up for the weather calls;
    # the same answers to an ordinary request take it down, as agreed in November.
    url = "https://api.open-meteo.com/data/dwd_icon_d2/static/meta.json"
    for flagged, down in ((True, False), (False, True)):
        guard = publish.outage.Guard(checker=lambda: (True, "ok"))
        extensions = {publish.outage.BUSY_IS_NOT_DOWN: True} if flagged else {}
        request = httpx.Request("GET", url, extensions=extensions)
        for _ in range(3):
            guard.before("openmeteo", request)
            guard.after("openmeteo", request, httpx.Response(503, request=request), None)
        assert (guard.sources["openmeteo"].down_since is not None) is down


def test_the_check_asks_with_the_busy_mark(monkeypatch):
    fake = FakeOpenMeteo(monkeypatch, [200])
    marks = []
    real_answer = fake.answer
    monkeypatch.setattr(fake, "answer", lambda request: marks.append(
        request.extensions.get(publish.outage.BUSY_IS_NOT_DOWN)) or real_answer(request))
    publish.check_model_run(publish.State(None), NOON)
    assert marks == [True]


def test_a_request_the_outage_rule_held_back_is_not_asked_again(monkeypatch):
    fake = FakeOpenMeteo(monkeypatch, [])

    async def held_back(client, model="dwd_icon_d2", **_):
        fake.asked_at.append(fake.now)
        raise publish.outage.SourceDown("openmeteo down; not sent (outage rule)")

    monkeypatch.setattr(open_meteo, "newest_run", held_back)
    publish.check_model_run(publish.State(None), NOON)
    assert fake.asked_at == [0]


def test_a_timeout_is_asked_again_at_once_and_the_check_ends_at_40_s(monkeypatch):
    # A timeout has used up its 20 s: the next ask follows at once, with only the time left to 40 s.
    fake = FakeOpenMeteo(monkeypatch, ["timeout", "timeout"])
    publish.check_model_run(publish.State(None), NOON)
    assert fake.asked_at == [0, 20]
    assert fake.timeouts == [20, 20]
    assert fake.now == 40
    assert publish.this_run.model_run is None and publish.this_run.counts.model_run == "unknown"


def test_a_503_then_timeouts_never_go_past_40_s(monkeypatch):
    fake = FakeOpenMeteo(monkeypatch, [503, "timeout", "timeout"])
    publish.check_model_run(publish.State(None), NOON)
    assert fake.asked_at == [0, 10, 30]
    assert fake.timeouts == [20, 20, 10]
    assert fake.now == 40


def test_the_check_stops_before_its_timeouts_could_take_open_meteo_down(monkeypatch):
    # With short timeouts three would fit in 40 s; the third would be the rule's third failure in a row.
    monkeypatch.setattr(open_meteo, "META_TIMEOUT_S", 5)
    fake = FakeOpenMeteo(monkeypatch, ["timeout", "timeout", "timeout"])
    publish.check_model_run(publish.State(None), NOON)
    assert len(fake.asked_at) == publish.outage.DOWN_AFTER_TIMEOUT - 1


def test_a_missing_file_is_not_asked_again(monkeypatch):
    fake = FakeOpenMeteo(monkeypatch, [404])
    publish.check_model_run(publish.State(None), NOON)
    assert fake.asked_at == [0]
    assert publish.this_run.counts.model_run == "unknown"


def test_only_a_busy_server_is_asked_again():
    import httpx

    request = httpx.Request("GET", "https://api.open-meteo.com/data/dwd_icon_d2/static/meta.json")

    def status(code):
        return httpx.HTTPStatusError("x", request=request, response=httpx.Response(code, request=request))

    assert publish.busy(status(503))
    assert not publish.busy(status(404))
    assert publish.busy(httpx.ReadTimeout("slow", request=request))
    assert not publish.busy(httpx.ConnectError("refused", request=request))


def test_lakes_nobody_uses_load_at_five_and_seventeen():
    looks = publish.LAKE_OTHER_LOOKS
    assert publish.due_at(utc(23, 4, 30), utc(23, 5, 0), looks)  # the 04:30 maps run no longer reloads them
    assert not publish.due_at(utc(23, 5, 0), utc(23, 16, 30), looks)
    assert publish.due_at(utc(23, 5, 0), utc(23, 17, 0), looks)
    assert not publish.due_at(utc(22, 17, 0), utc(23, 4, 30), looks)
    assert publish.due_at(None, utc(23, 4, 30), looks)


def test_ice_map_is_looked_at_twice_a_day():
    assert publish.ice_map_due(utc(23, 5, 0), utc(23, 6, 30))
    assert not publish.ice_map_due(utc(23, 6, 30), utc(23, 17, 59))
    assert publish.ice_map_due(utc(23, 6, 30), utc(23, 18, 0))
    assert not publish.ice_map_due(utc(22, 18, 30), utc(23, 2, 0))


def fake_render(monkeypatch, render):
    """Stands in for Copernicus: `render` makes every picture and tile; the card's pictures see the whole frame."""
    monkeypatch.setattr(sentinel2, "jpeg", render)
    monkeypatch.setattr(sentinel2, "picture", lambda client, bbox, w, h, day: (render(client, bbox, w, h, day), 0.0))


def test_latest_and_clearest_pass():
    passes = [
        sentinel2.Pass(date(2026, 10, 3), 0.05),
        sentinel2.Pass(date(2026, 10, 8), 0.3),
        sentinel2.Pass(date(2026, 10, 13), 0.95),  # the latest, however cloudy
    ]
    latest, mostly_clear, clearest = sentinel2.choose(passes)
    assert latest.day == date(2026, 10, 13) and clearest.day == date(2026, 10, 3)
    assert mostly_clear.day == date(2026, 10, 8)
    assert sentinel2.choose([]) == (None, None, None)


def test_pictures_are_rendered_only_when_new(tmp_path, monkeypatch):
    rendered = []
    fake_render(monkeypatch, lambda client, bbox, w, h, day: rendered.append(day) or b"jpg")
    ring = [(11.0, 48.0), (11.01, 48.0), (11.01, 48.005), (11.0, 48.005)]
    same = sentinel2.Pass(date(2026, 10, 8), 0.05)
    body = publish._picture_meta(tmp_path, ring, {}, publish.Found(same, same))
    assert rendered == [date(2026, 10, 8)], "one pass, one picture"
    assert body["latest"]["date"] == body["clearest"]["date"] == "2026-10-08"
    assert (tmp_path / "satellite-clearest.jpg").read_bytes() == b"jpg"
    # A newer cloudy pass: only the latest picture changes, the clear one stays.
    cloudy = sentinel2.Pass(date(2026, 10, 13), 0.4)
    body = publish._picture_meta(tmp_path, ring, body, publish.Found(cloudy, None))
    assert rendered == [date(2026, 10, 8), date(2026, 10, 13)]
    assert body["latest"]["lakeCloud"] == 0.4 and body["clearest"]["date"] == "2026-10-08"
    assert body["attribution"] == "Contains modified Copernicus Sentinel data 2026"
    assert "mostlyClear" not in body


def test_mostly_clear_picture_only_when_it_adds_something(tmp_path, monkeypatch):
    fake_render(monkeypatch, lambda client, bbox, w, h, day: b"jpg")
    ring = [(11.0, 48.0), (11.01, 48.0), (11.01, 48.005), (11.0, 48.005)]
    clear = sentinel2.Pass(date(2026, 10, 3), 0.05)
    mostly = sentinel2.Pass(date(2026, 10, 8), 0.25)
    cloudy = sentinel2.Pass(date(2026, 10, 13), 0.9)
    body = publish._picture_meta(tmp_path, ring, {}, publish.Found(cloudy, clear, mostly))
    assert body["mostlyClear"]["date"] == "2026-10-08"
    # The latest pass itself is mostly clear: no third picture.
    body = publish._picture_meta(tmp_path, ring, {}, publish.Found(mostly, clear, mostly))
    assert "mostlyClear" not in body


def test_club_cloud_measured_once_per_pass(monkeypatch):
    asked = []
    monkeypatch.setattr(sentinel2, "cloud_on", lambda client, ring, day: asked.append((ring[0], day)) or 0.95)
    areas = {"a": publish.square(48.0, 11.3, publish.CLUB_AREA_M), "b": publish.square(47.9, 11.3, publish.CLUB_AREA_M)}
    entry = {"date": "2026-11-08", "lakeCloud": 1.0, "image": "satellite-latest.jpg"}
    publish._club_cloud(None, entry, areas, None)
    assert entry["clubCloud"] == {"a": 0.95, "b": 0.95} and len(asked) == 2
    # The same pass again, with one more club: only the new club costs a request.
    areas["c"] = publish.square(47.8, 11.3, publish.CLUB_AREA_M)
    again = {"date": "2026-11-08", "lakeCloud": 1.0, "image": "satellite-latest.jpg"}
    publish._club_cloud(None, again, areas, entry)
    assert set(again["clubCloud"]) == {"a", "b", "c"} and len(asked) == 3
    # A new pass measures every club again; a pass that missed a club leaves it out.
    monkeypatch.setattr(sentinel2, "cloud_on", lambda client, ring, day: None)
    newer = {"date": "2026-11-13", "lakeCloud": 0.2, "image": "satellite-latest.jpg"}
    publish._club_cloud(None, newer, areas, again)
    assert "clubCloud" not in newer
    # The square is about 2 x 2 km.
    ring = publish.square(48.0, 11.3, publish.CLUB_AREA_M)
    assert abs((ring[2][1] - ring[0][1]) * 110_540 - 2000) < 1


def test_club_requests_stay_small():
    # 15 variables (14 plus sunshine for feels-like, decision 0129) count as 1.5 calls per club, a lake point as one.
    assert open_meteo.params_weight(open_meteo.request_params((48, 11), 60)) == 1.5
    assert open_meteo.call_weight(len(open_meteo.LAKE_HOURLY), 15) == 15


def test_dew_point_and_feels_like_are_worked_out():
    payload = {"hourly": {"time": ["2026-10-18T06:00"], "temperature_2m": [10.0], "relative_humidity_2m": [70], "wind_speed_10m": [3.0]}}
    hour = open_meteo.parse(payload)[0]
    assert hour.dew_point_c == 4.8
    # Open-Meteo's formula (decision 0129): 10 + 0.348 x 8.59 hPa - 0.70 x 2.25 m/s - 4.25; no sunshine given.
    assert hour.apparent_temperature_c == 7.2


def test_feels_like_matches_open_meteo_with_and_without_sun():
    """Open-Meteo's Meteorology.apparentTemperature (read 20 Dec 2026): sunshine counts only above 550 W/m²."""
    assert open_meteo.apparent_temperature(10.0, 70, 3.0) == 7.2
    assert open_meteo.apparent_temperature(10.0, 70, 3.0, 400.0) == 7.2
    # 800 W/m²: 0.1 x 250 = 25 absorbed, + 0.70 x 25 / 12.25 = +1.4 °C
    assert open_meteo.apparent_temperature(10.0, 70, 3.0, 800.0) == 8.6
    # Stronger wind cools more, at 2 m height: 10 m/s at 10 m -> 7.5 m/s
    assert open_meteo.apparent_temperature(10.0, 70, 10.0) == 3.5


def test_the_maps_feels_like_is_the_forecasts_without_sun():
    np = pytest.importorskip("numpy")
    from rowfrog.sources import icon_d2_maps

    got = icon_d2_maps.feels_like(np.array([10.0, -3.0]), np.array([70.0, 95.0]), np.array([3.0, 8.0]))
    want = [open_meteo.apparent_temperature(10.0, 70, 3.0), open_meteo.apparent_temperature(-3.0, 95, 8.0)]
    assert np.round(got, 1).tolist() == want


def test_old_forecast_hours_are_left_out():
    from rowfrog import club_forecast


    payload = {"hourly": {"time": [f"2026-10-18T{h:02d}:00" for h in range(3, 9)]}}
    weather = open_meteo.parse(payload)
    kept = club_forecast._from_now(weather, utc(18, 5, 40))
    assert [h.time.hour for h in kept] == [5, 6, 7, 8]


def test_only_clubs_people_load_count_as_used(monkeypatch):
    from types import SimpleNamespace

    from rowfrog import locations

    monkeypatch.setattr(publish, "usage", None)
    clubs, _, counted = publish.usage_now()
    assert not counted and clubs == set(locations.load(catalog_paths=()).clubs)

    loaded = SimpleNamespace(used=lambda days: SimpleNamespace(clubs={"mrc-1880": 4}, lakes={"ammersee": 1}))
    monkeypatch.setattr(publish, "usage", loaded)
    clubs, lakes, counted = publish.usage_now()
    assert counted and clubs == {"mrc-1880"}
    assert lakes == {"starnberger-see", "ammersee"}


def test_other_models_load_only_for_confirmed_clubs_once_per_run(monkeypatch):
    from rowfrog import api, locations

    asked = []

    async def fake_many(client, points, hours=48, hourly=open_meteo.HOURLY, models="icon_seamless"):
        asked.append((models, len(points)))
        return [[] for _ in points]

    runs_asked = []

    async def fake_run(client, model="dwd_icon_d2", timeout=None, busy_is_not_down=False):
        runs_asked.append((model, busy_is_not_down))
        if model == "ecmwf_ifs025":
            raise httpx.ConnectError("no meta.json")
        return open_meteo.ModelRun(utc(23, 12, 0), utc(23, 13, 40))

    monkeypatch.setattr(open_meteo, "fetch_many", fake_many)
    monkeypatch.setattr(open_meteo, "newest_run", fake_run)
    every = list(locations.load().clubs.values())
    confirmed = [c for c in every if c.source is None]
    others = [c for c in every if c.source is not None][:5]
    state = publish.State(None)
    pairs = publish.model_weather(state, confirmed + others, utc(23, 14, 30))
    assert len(asked) == 3, "one request per model"
    assert all(n == len(confirmed) for _, n in asked)
    assert {club.id for club, _ in pairs} == {c.id for c in confirmed}
    # Each picked model's run, asked once with its weather, for the "Data from" line (decision 0135).
    assert sorted(runs_asked) == [("ecmwf_ifs025", True), ("geosphere_arome_austria", True), ("meteoswiss_icon_ch1", True)]
    club = confirmed[0].id
    assert state.picked_runs[f"{club}@meteoswiss_icon_ch1"] == {
        "started": utc(23, 12, 0).isoformat(), "available": utc(23, 13, 40).isoformat(), "model": "ICON-CH1"}
    assert f"{club}@ecmwf_ifs025" not in state.picked_runs, "an unreadable run stays unknown"
    asked.clear()
    runs_asked.clear()
    publish.model_weather(state, confirmed, utc(23, 15, 0))
    assert asked == [] and runs_asked == [], "nothing new until the next model run"
    for key in list(api.prepared.weather):
        if "@" in key:
            del api.prepared.weather[key]


def test_warn_cells_are_looked_up_once_and_warnings_read_in_bulk(monkeypatch):
    from rowfrog import api, locations
    from rowfrog.sources import dwd_warnings

    looked, bulk = [], []

    async def fake_cell(client, lon, lat):
        looked.append((lon, lat))
        return None if lat < 47.5 else 800000000 + len(looked) % 3

    async def fake_bulk(client, cells):
        bulk.append(sorted(cells))
        return {c: [] for c in cells}

    monkeypatch.setattr(dwd_warnings, "fetch_warn_cell", fake_cell)
    monkeypatch.setattr(dwd_warnings, "fetch_local_warnings_for_cells", fake_bulk)
    clubs = [c for c in locations.load().clubs.values() if c.country == "de"][:20]
    state = publish.State(None)
    api.prepared.local_warnings.clear()
    publish.local_warnings(state, clubs, utc(25, 12))
    assert len(looked) == 20 and len(bulk) == 1
    assert set(api.prepared.local_warnings) == {c.id for c in clubs}
    publish.local_warnings(state, clubs, utc(25, 12, 30))
    assert len(looked) == 20, "cells are kept between runs"
    publish.local_warnings(state, clubs, utc(25, 12) + timedelta(days=publish.WARN_CELL_DAYS + 1))
    assert len(looked) == 40, "and looked up again after a while"
    api.prepared.local_warnings.clear()


def test_lake_warn_cells_are_kept_and_their_warnings_read_in_bulk(monkeypatch):
    """Decision 0130: each German lake's own warn cells, looked up once, warnings in the bulk query."""
    from rowfrog import api
    from rowfrog.sources import dwd_warnings

    looked, bulk = [], []

    async def fake_cells(client, water, shores):
        looked.append(len(shores))
        return dwd_warnings.LakeCells(809188451, [[809188139], [], [809190152]][: len(shores)])

    async def fake_bulk(client, cells):
        bulk.append(sorted(cells))
        return {c: (["fog"] if c == 809188139 else []) for c in cells}

    monkeypatch.setattr(dwd_warnings, "fetch_lake_cells", fake_cells)
    monkeypatch.setattr(dwd_warnings, "fetch_local_warnings_for_cells", fake_bulk)
    state = publish.State(None)
    api.prepared.lake_cell_warnings.clear()
    api.prepared.lake_cells_read.clear()
    publish.lake_cell_warnings(state, ["starnberger-see"], utc(25, 12))
    assert looked == [3] and bulk == [[809188139, 809188451, 809190152]]
    assert api.prepared.lake_cell_warnings["starnberger-see"] == ([], [["fog"], [], []])
    publish.lake_cell_warnings(state, ["starnberger-see"], utc(25, 12))
    assert len(bulk) == 1, "the club pages and the lake views of one run share one read"
    publish.lake_cell_warnings(state, ["starnberger-see"], utc(25, 12, 30))
    assert looked == [3], "cells are kept between runs"
    publish.lake_cell_warnings(state, ["starnberger-see"], utc(25, 12) + timedelta(days=publish.WARN_CELL_DAYS + 1))
    assert looked == [3, 3], "and looked up again after a while"
    api.prepared.lake_cell_warnings.clear()


def test_lake_views_get_their_warnings_in_the_bulk_query(monkeypatch):
    """A lake reload asked DWD once per lake (about 314 requests); now the lakes' first clubs go into one query."""
    from rowfrog import api, locations
    from rowfrog.sources import dwd_warnings

    bulk, alone = [], []

    async def fake_cell(client, lon, lat):
        return 800000000 + round(lat * 10)

    async def fake_bulk(client, cells):
        bulk.append(sorted(cells))
        return {c: [] for c in cells}

    async def fake_alone(client, lon, lat):
        alone.append((lon, lat))
        return []

    monkeypatch.setattr(dwd_warnings, "fetch_warn_cell", fake_cell)
    monkeypatch.setattr(dwd_warnings, "fetch_local_warnings_for_cells", fake_bulk)
    monkeypatch.setattr(dwd_warnings, "fetch_local_warnings", fake_alone)
    catalog = locations.load()
    lakes = [i for i in catalog.lakes if any(c.country == "de" for c in catalog.clubs_on(i)[:1])][:12]
    firsts = [catalog.clubs_on(i)[0] for i in lakes]
    state = publish.State(None)
    api.prepared.local_warnings.clear()
    publish.local_warnings(state, firsts[:2], utc(25, 12))  # two of them belong to the run's own clubs
    bulk.clear()
    publish.lake_warnings(state, lakes, utc(25, 12, 10))
    assert len(bulk) == 1, "one query for all lakes"
    assert {c.id for c in firsts} <= set(api.prepared.local_warnings)
    on_lakes = {c.id for i in lakes for c in catalog.clubs_on(i) if c.country == "de"}
    assert on_lakes <= set(api.prepared.local_warnings), "every German club on the lakes (decision 0130)"
    publish.lake_warnings(state, lakes, utc(25, 12, 11))
    assert len(bulk) == 1, "nothing asked again for clubs already loaded"
    assert alone == []
    api.prepared.local_warnings.clear()


def test_a_club_whose_launch_point_moved_gets_its_new_towns_warn_cell(monkeypatch):
    """Stale copies audit #9: the cell is kept with the point it was looked up for."""
    import dataclasses

    from rowfrog import api, locations
    from rowfrog.sources import dwd_warnings

    looked, broken = [], {"on": False}

    async def fake_cell(client, lon, lat):
        if broken["on"]:
            raise dwd_warnings.httpx.HTTPError("down")
        looked.append((lon, lat))
        return 800000000 + round(lat * 100)

    async def fake_bulk(client, cells):
        return {c: [] for c in cells}

    monkeypatch.setattr(dwd_warnings, "fetch_warn_cell", fake_cell)
    monkeypatch.setattr(dwd_warnings, "fetch_local_warnings_for_cells", fake_bulk)
    club = next(c for c in locations.load().clubs.values() if c.country == "de")
    state = publish.State(None)
    publish.local_warnings(state, [club], utc(25, 12))
    first = state.warn_cells[club.id][1]
    moved = dataclasses.replace(club, launch_point=dataclasses.replace(club.launch_point, lat=club.launch_point.lat + 0.5))
    publish.local_warnings(state, [moved], utc(25, 12, 30))
    assert len(looked) == 2, "a moved launch point is looked up again at once"
    assert state.warn_cells[club.id][1] != first and state.warn_cells[club.id][2] == publish.warn_point(moved)
    publish.local_warnings(state, [moved], utc(25, 13))
    assert len(looked) == 2, "and then kept as before"
    # Moved again while DWD is down: the old town's cell is dropped, so the club asks DWD itself.
    broken["on"] = True
    api.prepared.local_warnings.clear()
    publish.local_warnings(state, [club], utc(25, 13, 30))
    assert club.id not in state.warn_cells and club.id not in api.prepared.local_warnings
    api.prepared.local_warnings.clear()


def test_cells_kept_without_a_point_are_renewed_a_few_per_run(monkeypatch):
    from rowfrog import api, locations
    from rowfrog.sources import dwd_warnings

    looked = []

    async def fake_cell(client, lon, lat):
        looked.append((lon, lat))
        return 809188139

    async def fake_bulk(client, cells):
        return {c: [] for c in cells}

    monkeypatch.setattr(dwd_warnings, "fetch_warn_cell", fake_cell)
    monkeypatch.setattr(dwd_warnings, "fetch_local_warnings_for_cells", fake_bulk)
    monkeypatch.setattr(publish, "WARN_CELL_RENEW_OLD", 3)
    clubs = [c for c in locations.load().clubs.values() if c.country == "de"][:5]
    state = publish.State(None)
    state.warn_cells = {c.id: (utc(20, 12), 809188139) for c in clubs}  # the old two-part form
    api.prepared.local_warnings.clear()
    publish.local_warnings(state, clubs, utc(25, 12))
    assert len(looked) == 3 and set(api.prepared.local_warnings) == {c.id for c in clubs}
    publish.local_warnings(state, clubs, utc(25, 12, 30))
    assert len(looked) == 5 and all(len(state.warn_cells[c.id]) == 3 for c in clubs)
    api.prepared.local_warnings.clear()


def test_failed_bulk_warnings_leave_each_club_to_ask_itself(monkeypatch):
    from rowfrog import api, locations
    from rowfrog.sources import dwd_warnings

    async def fake_cell(client, lon, lat):
        return 809188139

    async def broken(client, cells):
        raise dwd_warnings.httpx.HTTPError("down")

    monkeypatch.setattr(dwd_warnings, "fetch_warn_cell", fake_cell)
    monkeypatch.setattr(dwd_warnings, "fetch_local_warnings_for_cells", broken)
    api.prepared.local_warnings.clear()
    publish.local_warnings(publish.State(None), list(locations.load().clubs.values())[:3], utc(25, 12))
    assert api.prepared.local_warnings == {}


def test_refresh_block_tells_the_app_how_often_a_club_is_renewed():
    assert publish.refresh_block(True) == {"used": True, "fileEveryHours": 0.5, "weatherEveryHours": 3}
    slow = publish.refresh_block(False)
    assert slow["used"] is False and slow["fileEveryHours"] == 6 and slow["weatherEveryHours"] == 12


def test_local_warnings_skip_clubs_outside_germany(monkeypatch):
    from rowfrog import api, locations
    from rowfrog.sources import dwd_warnings

    looked = []

    async def fake_cell(client, lon, lat):
        looked.append((lon, lat))
        return 809188139

    async def fake_bulk(client, cells):
        return {c: [] for c in cells}

    monkeypatch.setattr(dwd_warnings, "fetch_warn_cell", fake_cell)
    monkeypatch.setattr(dwd_warnings, "fetch_local_warnings_for_cells", fake_bulk)
    every = locations.load().clubs.values()
    clubs = [c for c in every if c.country == "de"][:2] + [c for c in every if c.country != "de"][:3]
    api.prepared.local_warnings.clear()
    publish.local_warnings(publish.State(None), clubs, utc(25, 12))
    assert len(looked) == 2
    assert set(api.prepared.local_warnings) == {c.id for c in clubs[:2]}
    api.prepared.local_warnings.clear()


def test_big_lakes_get_sharp_tiles_once_per_pass(tmp_path, monkeypatch):
    rendered = []
    fake_render(monkeypatch, lambda client, bbox, w, h, day: rendered.append((w, h)) or b"jpg")
    monkeypatch.setattr(publish.this_run, "sharp_tiles_left", 1000)
    # About 30 x 20 km: 1280 px wide in the card, about 3300 px at 10 m, so tiles but no overview.
    ring = [(11.0, 48.0), (11.4, 48.0), (11.4, 48.17), (11.0, 48.17)]
    day = sentinel2.Pass(date(2026, 10, 8), 0.05)
    body = publish._picture_meta(tmp_path, ring, {}, publish.Found(day, day))
    sharp = body["sharp"]
    assert 3000 < sharp["width"] < 4000 and sharp["columns"] == 4 and sharp["rows"] == 3
    tiles = sharp["rows"] * sharp["columns"]
    assert len(rendered) == 1 + tiles, "the card's picture and the tiles of the latest; the clearest copies them"
    assert body["latest"]["tiles"] == "satellite-latest-tiles" and "overview" not in body["latest"]
    assert len(list((tmp_path / "satellite-clearest-tiles").iterdir())) == tiles
    # Nothing new: nothing rendered again.
    body = publish._picture_meta(tmp_path, ring, body, publish.Found(None, None))
    assert len(rendered) == 1 + tiles and body["clearest"]["tiles"] == "satellite-clearest-tiles"


def test_tiles_line_up_with_the_picture():
    box = (11.0, 48.0, 11.3, 48.1)
    grid = sentinel2.tiles(box, 2500, 1100)
    assert len(grid) == 3 * 2
    assert grid[0][2][0] == 11.0 and grid[0][2][3] == 48.1  # top left
    assert abs(grid[-1][2][2] - 11.3) < 1e-9 and abs(grid[-1][2][1] - 48.0) < 1e-9  # bottom right
    assert (grid[-1][3], grid[-1][4]) == (2500 - 2048, 1100 - 1024)


def test_only_the_biggest_lakes_get_an_overview():
    assert sentinel2.overview_size(3600, 2900) is None
    assert sentinel2.overview_size(7800, 4350) == (2500, 1394)


def test_tiles_wait_for_a_later_run_when_the_run_has_used_its_share(tmp_path, monkeypatch):
    fake_render(monkeypatch, lambda client, bbox, w, h, day: b"jpg")
    monkeypatch.setattr(publish.this_run, "sharp_tiles_left", 3)
    ring = [(11.0, 48.0), (11.4, 48.0), (11.4, 48.17), (11.0, 48.17)]
    day = sentinel2.Pass(date(2026, 10, 8), 0.05)
    body = publish._picture_meta(tmp_path, ring, {}, publish.Found(day, day))
    assert "tiles" not in body["latest"] and publish._lacks_sharp(body, ring)
    monkeypatch.setattr(publish.this_run, "sharp_tiles_left", 100)
    body = publish._picture_meta(tmp_path, ring, body, publish.Found(day, day))
    assert body["latest"]["tiles"] and not publish._lacks_sharp(body, ring)


def test_small_lakes_get_no_sharp_files(tmp_path, monkeypatch):
    fake_render(monkeypatch, lambda client, bbox, w, h, day: b"jpg")
    ring = [(11.0, 48.0), (11.01, 48.0), (11.01, 48.005), (11.0, 48.005)]
    day = sentinel2.Pass(date(2026, 10, 8), 0.05)
    body = publish._picture_meta(tmp_path, ring, {}, publish.Found(day, day))
    assert "sharp" not in body and "tiles" not in body["latest"] and not publish._lacks_sharp(body, ring)


def test_clubs_without_an_outline_get_a_place_around_their_launch_point():
    import dataclasses

    from rowfrog import locations

    clubs = locations.load().clubs.values()
    # A river club whose river has no section (no outline).
    river = dataclasses.replace(next(c for c in clubs if c.lake_id.startswith("river-")), lake_id="river-without-a-section")
    lake = next(c for c in clubs if c.lake_id == "starnberger-see")
    places = publish.club_places([river, lake])
    assert list(places) == [f"club-{river.id}"]
    (west, south, east, north), width, height = sentinel2.frame(places[f"club-{river.id}"][0])
    assert (width, height) == (400, 300)
    assert west < river.launch_point.lon < east and south < river.launch_point.lat < north


def test_big_lakes_nobody_uses_get_no_tiles(tmp_path, monkeypatch):
    fake_render(monkeypatch, lambda client, bbox, w, h, day: b"jpg")
    monkeypatch.setattr(publish.this_run, "sharp_tiles_left", 1000)
    ring = [(11.0, 48.0), (11.4, 48.0), (11.4, 48.17), (11.0, 48.17)]
    day = sentinel2.Pass(date(2026, 10, 8), 0.05)
    used = publish._picture_meta(tmp_path, ring, {}, publish.Found(day, day))
    assert (tmp_path / "satellite-latest-tiles").exists()
    # No longer used: the tiles go, the pictures stay.
    body = publish._picture_meta(tmp_path, ring, used, publish.Found(None, None), publish.Render(sharp_ok=False))
    assert "sharp" not in body and "tiles" not in body["latest"] and body["latest"]["date"] == "2026-10-08"
    assert not (tmp_path / "satellite-latest-tiles").exists() and (tmp_path / "satellite-latest.jpg").exists()


def test_river_sections_get_a_picture_of_about_10_km_around_their_clubs():
    from rowfrog import locations

    box = (8.65, 50.05, 8.79, 50.14)
    section = locations.RiverSection("river-main", "Offenbach", "river", 14.5, None, None, box)
    lakes = {
        "river-main-offenbach": locations.Lake("river-main-offenbach", "Main", locations.Point(50.1, 8.72), None, None, None, False, "river", section=section),
        "starnberger-see": locations.load().lakes["starnberger-see"],
    }
    places = publish.river_places(lakes, ["river-main-offenbach", "starnberger-see"])
    assert list(places) == ["river-main-offenbach"]
    (west, south, east, north), width, height = sentinel2.frame(places["river-main-offenbach"][0])
    assert west <= 8.65 and east >= 8.79 and width < 1300


def test_new_used_clubs_per_day_can_be_capped(monkeypatch):
    from types import SimpleNamespace

    week = {"mrc-1880": 9, "real-new": 5, "fake-1": 1, "fake-2": 1}
    today = {"mrc-1880": 2, "real-new": 5, "fake-1": 1, "fake-2": 1}
    assert publish.capped(week, today, 1) == {"mrc-1880", "real-new"}
    assert publish.capped(week, today, 10) == set(week)

    counts = {7: SimpleNamespace(clubs=week, lakes={}), 1: SimpleNamespace(clubs=today, lakes={})}
    monkeypatch.setattr(publish, "usage", SimpleNamespace(used=lambda days: counts[days]))
    assert publish.NEW_USED_PER_DAY == 0, "off until the owner switches it on before launch"
    clubs, _, _ = publish.usage_now()
    assert clubs == set(week)
    monkeypatch.setattr(publish, "NEW_USED_PER_DAY", 1)
    clubs, _, _ = publish.usage_now()
    assert clubs == {"mrc-1880", "real-new"}


def test_the_publisher_uses_only_public_names_of_the_api():
    """The publisher hands its bulk loads over through api.prepared, never by
    filling api.py's private globals, so renaming one of those can't break
    publishing unnoticed (code review finding 4)."""
    import re

    source = (Path(__file__).resolve().parents[2] / "scripts" / "publish_static.py").read_text()
    assert re.findall(r"\bapi\._\w+", source) == []


def test_a_file_that_only_differs_in_build_time_is_left_as_published(tmp_path):
    path = tmp_path / "clubs" / "x" / "forecast"
    publish.write(path, {"clubId": "x", "generatedAt": "2026-11-06T15:00:00+00:00", "hours": [1.5, 2]})
    first = path.read_bytes()
    # Same content half an hour later: the published bytes stay, so the gateway answers 304.
    publish.write(path, {"clubId": "x", "generatedAt": "2026-11-06T15:30:00+00:00", "hours": [1.5, 2]})
    assert path.read_bytes() == first
    # A real change is written, with its new build time.
    publish.write(path, {"clubId": "x", "generatedAt": "2026-11-06T16:00:00+00:00", "hours": [3]})
    assert b"16:00:00" in path.read_bytes()
    # Lists and files without a build time are compared whole.
    other = tmp_path / "lakes" / "index"
    publish.write(other, [1, 2])
    publish.write(other, [1, 2, 3])
    assert other.read_text() == "[1,2,3]"


def test_kept_prints_tell_unchanged_files_without_reading_them_back(tmp_path, monkeypatch):
    # Pi speed-up (22 Nov 2026): the print kept from the last run stands in for reading the file
    # back, but only while the file is still the one it was kept for (same size and time).
    import os

    prints: dict = {}
    monkeypatch.setattr(publish.this_run, "file_prints", prints)
    monkeypatch.setattr(publish.this_run, "file_prints_root", tmp_path)
    path = tmp_path / "lakes" / "x" / "view"
    publish.write(path, {"lakeId": "x", "generatedAt": "2026-11-22T15:00:00+00:00", "hours": [1.5, 2]})
    first = path.read_bytes()
    assert list(prints) == ["lakes/x/view"]  # kept by path inside the output folder, short
    read_back = []
    real_unchanged = publish.unchanged
    monkeypatch.setattr(publish, "unchanged", lambda p, b: read_back.append(p) or real_unchanged(p, b))
    # Same content later: left as published, and the old file is not read.
    publish.write(path, {"lakeId": "x", "generatedAt": "2026-11-22T15:30:00+00:00", "hours": [1.5, 2]})
    assert path.read_bytes() == first and read_back == []
    # A real change is written, again without reading the old file.
    publish.write(path, {"lakeId": "x", "generatedAt": "2026-11-22T16:00:00+00:00", "hours": [3]})
    assert b"16:00:00" in path.read_bytes() and read_back == []
    # Put back by something else (say a restored backup): the print no longer counts, the file is read.
    path.write_text('{"lakeId":"x","generatedAt":"2026-11-22T14:00:00+00:00","hours":[1.5,2]}', encoding="utf-8")
    os.utime(path, ns=(1, 1))
    publish.write(path, {"lakeId": "x", "generatedAt": "2026-11-22T16:30:00+00:00", "hours": [3]})
    assert read_back == [path] and b"16:30:00" in path.read_bytes()
    # Lists have no build time and are compared whole, as before.
    other = tmp_path / "lakes" / "index"
    publish.write(other, [1, 2])
    publish.write(other, [1, 2, 3])
    assert other.read_text() == "[1,2,3]" and "lakes/index" not in prints


def test_file_prints_are_kept_in_the_state(tmp_path):
    path = tmp_path / "state.pickle"
    state = publish.State(path)
    state.file_prints["/site/v1/lakes/x/view"] = ("abc", 10, 20)
    state.save()
    assert publish.State(path).file_prints == {"/site/v1/lakes/x/view": ("abc", 10, 20)}


def test_the_sources_status_is_written_once_the_clubs_are(monkeypatch, capsys):
    flushed = []
    monkeypatch.setattr(publish.source_status, "flush", lambda: flushed.append(True))
    publish.clubs_written()
    assert capsys.readouterr().out == ""
    assert flushed == [True]


def test_lake_views_built_on_several_cores_match_the_api(tmp_path, monkeypatch):
    # Pi speed-up, Nov 2026: the lake views are built in worker processes; the files must be the API's own answer.
    import asyncio
    import json
    from concurrent.futures.process import BrokenProcessPool

    from rowfrog import api

    now = datetime(2026, 11, 10, 9, tzinfo=UTC)
    monkeypatch.setattr(api, "_now", lambda: now)

    async def no_water(client, station, now):
        return None, []

    async def no_warnings(client, club, now):
        return {"status": "ok", "lakeArea": None, "items": []}, []

    monkeypatch.setattr(api, "_water", no_water)
    monkeypatch.setattr(api, "_warnings", no_warnings)
    lake_ids = ["starnberger-see", "ammersee", "bodensee"]
    expected = {}
    for k, lake_id in enumerate(lake_ids):
        grid = api.lake_grid(lake_id, publish.outlines.load(lake_id))
        api.prepared.lake_weather[lake_id] = [
            [open_meteo.ForecastHour(now + timedelta(hours=h), 8.0, 2.0 + p + h % 7, 5.0 + h % 9, (40.0 * p + 25 * h + k) % 360,
                                     50.0, 10.0, 300.0 if h == 3 else 20_000.0, 0.0, 0.0, True) for h in range(12)]
            for p in range(len(grid.samples))
        ]
        expected[lake_id] = json.loads(json.dumps(publish.plain(asyncio.run(api.lake_view_forecast(lake_id)))))

    class BrokenPool:  # a worker that dies after the first view (out of memory, say)
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def map(self, fn, items, chunksize=1):
            yield fn(next(iter(items)))
            raise BrokenProcessPool("a worker died")

    try:
        assert publish.lake_views(tmp_path, lake_ids + ["no-such-lake"], workers=2) == 3
        for lake_id in lake_ids:
            assert json.loads((tmp_path / "lakes" / lake_id / "view").read_text()) == expected[lake_id]
        # When the worker processes fail, the views left are built one after another.
        monkeypatch.setattr(publish, "ProcessPoolExecutor", BrokenPool)
        broken = tmp_path / "broken"
        assert publish.lake_views(broken, lake_ids, workers=2) == 3
        for lake_id in lake_ids:
            assert json.loads((broken / "lakes" / lake_id / "view").read_text()) == expected[lake_id]
    finally:
        for lake_id in lake_ids:
            api.prepared.lake_weather.pop(lake_id, None)
            api.run.lake_views.pop(lake_id, None)


def _recorder(tmp_path):
    """A PUBLISH_UPLOAD command that appends each list of files it gets to a log."""
    log = tmp_path / "uploads.log"
    script = tmp_path / "upload.py"
    script.write_text(
        "import sys\n"
        f"open({str(log)!r}, 'a').write(open(sys.argv[1]).read() + '--\\n')\n"
    )
    return f"{sys.executable} {script} {{files}}", log


def test_written_files_go_online_while_the_run_goes_on(tmp_path, monkeypatch, capsys):
    # Per-club publishing, Nov 2026: a changed file is handed to PUBLISH_UPLOAD seconds after it's written.
    command, log = _recorder(tmp_path)
    out = tmp_path / "v1"
    monkeypatch.setattr(publish.this_run, "uploader", publish.Uploader(out, command, every=0.05))
    publish.write(out / "clubs" / "a" / "forecast", {"x": 1})
    import time

    deadline = time.monotonic() + 5
    while not (log.is_file() and "clubs/a/forecast" in log.read_text()) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert log.read_text() == "clubs/a/forecast\n--\n"
    # Unchanged files are not sent again; a second change goes in the next batch.
    # The timer is stopped first: if it ticked between the two writes of lakes/b/view
    # (a slow CI runner, 21 Nov 2026), they went in two batches and the test failed.
    publish.this_run.uploader.stop.set()
    publish.this_run.uploader.thread.join()
    publish.write(out / "clubs" / "a" / "forecast", {"x": 1})
    publish.write(out / "lakes" / "b" / "view", {"y": 2})
    publish.write(out / "lakes" / "b" / "view", {"y": 3})
    publish.this_run.uploader.close()
    assert log.read_text() == "clubs/a/forecast\n--\nlakes/b/view\n--\n"
    assert "Uploaded 2 files while the run went on, in 2 batches" in capsys.readouterr().out


def test_new_weather_maps_go_to_the_uploader(tmp_path, monkeypatch):
    # The maps are written by icon_d2_maps, not by write(); a new map run hands its files to PUBLISH_UPLOAD,
    # and sends them before the index that names their folder (stale copies audit #6, 12 Dec 2026).
    # A stand-in for icon_d2_maps, which needs numpy and eccodes (the satellite extra).
    import types

    import rowfrog.sources

    icon_d2_maps = types.SimpleNamespace(requests_made=0, run_folder=lambda run: run.strftime("%Y%m%d%H"))
    monkeypatch.setitem(sys.modules, "rowfrog.sources.icon_d2_maps", icon_d2_maps)
    monkeypatch.setattr(rowfrog.sources, "icon_d2_maps", icon_d2_maps, raising=False)
    out = tmp_path / "v1"
    run = datetime(2026, 11, 29, 15, tzinfo=UTC)

    def build(folder, points, now, last):
        for name in ("2026112912/t1/wind", "2026112915/t1/wind"):  # the run before stays a run longer
            (folder / "maps" / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / "maps" / name).write_bytes(b"x")
        (folder / "maps" / "index").write_text("{}")
        return run

    class Recorder:
        def __init__(self):
            self.added = []

        def add(self, path):
            self.added.append(path.relative_to(out).as_posix())

        def send(self):
            self.added.append("(sent)")

    recorder = Recorder()
    icon_d2_maps.build = build
    monkeypatch.setattr(publish.this_run, "uploader", recorder)
    monkeypatch.setattr(publish.this_run, "map_cells", tmp_path / "map_cells")
    state = publish.State(None)
    publish.weather_maps(state, out, [], run)
    assert recorder.added == ["maps/2026112915/t1/wind", "(sent)", "maps/index"]
    assert state.maps_run == run
    assert tmp_path / "map_cells" == icon_d2_maps.CELLS_DIR, "the kept tile cells next to --state (decision 0124)"
    # No newer run: nothing is sent again.
    icon_d2_maps.build = lambda *a: None
    publish.weather_maps(state, out, [], run)
    assert recorder.added == ["maps/2026112915/t1/wind", "(sent)", "maps/index"]


def test_a_failed_upload_is_left_to_the_copy_after_the_run(tmp_path, capsys):
    up = publish.Uploader(tmp_path, f"{sys.executable} -c 'raise SystemExit(2)' {{files}}", every=60)
    up.add(tmp_path / "clubs" / "a" / "forecast")
    up.close()
    out = capsys.readouterr().out
    assert "upload of 1 files failed (exit 2): clubs/a/forecast; the copy after the run sends them" in out
    assert "Uploaded 0 files while the run went on, in 0 batches; 1 failed, left to the copy after the run" in out
    assert up.sent == 0 and up.failed == ["clubs/a/forecast"]


def test_no_upload_without_the_setting_or_without_a_place_for_the_list(monkeypatch, tmp_path, capsys):
    monkeypatch.delenv("PUBLISH_UPLOAD", raising=False)
    assert publish.start_uploader(tmp_path) is None
    monkeypatch.setenv("PUBLISH_UPLOAD", "rclone copy a b")
    assert publish.start_uploader(tmp_path) is None
    assert "needs {files}" in capsys.readouterr().out


def _club(club_id, lake_id):
    from rowfrog import locations

    return locations.Club(club_id, club_id, club_id, lake_id, "", None, locations.Point(48.0, 11.3), True)


def test_clubs_and_lakes_people_use_are_built_first_in_an_all_clubs_run():
    clubs = [_club("a", "see1"), _club("b", "see2"), _club("c", "see1"), _club("d", "see3")]
    lakes = ["see1", "see2", "see3", "see4"]
    state = publish.State(None)
    now = utc(23, 15)
    parts = publish.parts(clubs, lakes, publish.Used({"c"}, {"see4"}), state, now)
    assert [([c.id for c in p], ls) for p, ls in parts] == [
        (["c"], ["see1", "see4"]),
        (["a", "b", "d"], ["see1", "see2", "see3", "see4"]),
    ]
    # A run of only the used clubs, or one while nobody uses anything, stays one part.
    assert len(publish.parts(clubs[2:3], lakes, publish.Used({"c"}, set()), state, now)) == 1
    assert [len(p) for p, _ in publish.parts(clubs, lakes, publish.Used(set(), set()), state, now)] == [4]


def test_weather_lines_say_what_was_due_fresh_failed_kept_and_missing(monkeypatch, capsys):
    from types import SimpleNamespace

    from rowfrog import api

    clubs = [SimpleNamespace(id=i, launch_point=SimpleNamespace(lat=47.9 + n / 10, lon=11.3)) for n, i in enumerate("abcd")]
    state = publish.State(None)
    now = utc(23, 14, 0)  # the 09 UTC run has been there since 11:30
    state.clubs = {"b": (utc(23, 2), []), "c": (utc(22, 23), []), "d": (utc(23, 13), [])}

    async def half(points, hourly):  # only the first point comes
        return [[]] + [None] * (len(points) - 1), ["batch 1 attempt 1: timeout"]

    monkeypatch.setattr(publish, "_batched", half)
    monkeypatch.setattr(publish.this_run, "counts", publish.RunCounts())
    # a (never loaded), b and c (before 11:30) are due; a comes, b and c fail and keep theirs, d is not due.
    publish.club_weather(state, clubs, used={"a", "b", "c", "d"}, with_usage=True, now=now)
    out = capsys.readouterr().out
    assert "club weather: 3 due, 1 loaded fresh (3 points), 2 failed, 3 kept from earlier (oldest 22 Oct 23:00 UTC), 0 with none" in out
    for i in "abcd":
        api.prepared.weather.pop(i, None)


def test_clubs_at_one_launch_point_share_one_forecast(monkeypatch, capsys):
    from types import SimpleNamespace

    from rowfrog import api

    def club(i, lat):
        return SimpleNamespace(id=i, launch_point=SimpleNamespace(lat=lat, lon=11.3))

    # a and b share a point; c (not due) shares it too and comes along; d has a point of its own.
    clubs = [club("a", 47.9), club("b", 47.9), club("c", 47.9), club("d", 48.0)]
    state = publish.State(None)
    now = utc(23, 14, 0)
    state.clubs = {"c": (utc(23, 13), [])}
    asked = []

    async def fetch(points, hourly):
        asked.append(list(points))
        return [[("forecast", p)] for p in points], []

    monkeypatch.setattr(publish, "_batched", fetch)
    monkeypatch.setattr(publish.this_run, "counts", publish.RunCounts())
    # Only d is used, so its point goes in the used batch, the shared point in the other one.
    publish.club_weather(state, clubs, used={"d"}, with_usage=True, now=now)
    out = capsys.readouterr().out
    assert asked == [[(48.0, 11.3)], [(47.9, 11.3)]]
    assert state.clubs["a"][1] == state.clubs["b"][1] == state.clubs["c"][1] == [("forecast", (47.9, 11.3))]
    assert state.clubs["c"][0] == now
    assert "4 due, 4 loaded fresh (2 points)" in out
    assert "1 not yet due came along" in out
    for i in "abcd":
        api.prepared.weather.pop(i, None)


def test_a_view_without_wind_or_waves_counts_as_empty():
    full = {"hours": [{"wavesMm": [30, 40], "wind": [{"speedMs": 2.1}]}]}
    assert not publish.view_is_empty(full)
    assert publish.view_is_empty({"hours": []})
    assert publish.view_is_empty({"hours": [{"wavesMm": [], "wind": [{"speedMs": 2.1}]}]})
    assert publish.view_is_empty({"hours": [{"wavesMm": [30], "wind": [{"speedMs": None}]}]})


def test_club_forecasts_count_missing_and_old_water(monkeypatch):
    from rowfrog import locations

    monkeypatch.setattr(publish.this_run, "counts", publish.RunCounts())
    now = utc(23, 14, 0)
    club = locations.load().clubs["mrc-1880"]
    publish.count_club_water(club, {"waterTemperature": {"measuredAt": "2026-10-23T13:30:00+00:00"}}, now)
    publish.count_club_water(club, {"waterTemperature": {"measuredAt": "2026-10-23T06:00:00+00:00"}}, now)
    publish.count_club_water(club, {"waterTemperature": None}, now)
    assert publish.this_run.counts.forecasts == 3 and publish.this_run.counts.old_water == 1
    assert publish.this_run.counts.no_water == {"no station": 0, "station without reading": 1}, "MRC 1880 reads the Starnberg station"


def test_the_run_ends_with_one_summary_line(monkeypatch):
    from rowfrog import api

    run = publish.RunCounts()
    run.clubs = {"a": "fresh", "b": "kept", "c": "none"}
    run.lakes = {"x": "kept"}
    run.views, run.empty_views, run.old_views = ["x"], [], ["x"]
    run.forecasts, run.no_water = 2, {"no station": 1, "station without reading": 0}
    monkeypatch.setattr(publish.this_run, "counts", run)
    api.run.reset_water_counts()
    api.run.water_counts["gkd"].asked = {"gkd:1", "gkd:2"}
    api.run.water_counts["gkd"].readings = {"gkd:1": utc(23, 13)}
    line = publish.run_summary(utc(23, 14, 0), utc(23, 14, 16))
    assert line == (
        "run summary (23 Oct 14:00 UTC, 16.0 min): clubs 1 fresh/1 kept/1 none · lakes 0 fresh/1 kept/0 none"
        " · water with a value/asked GKD 1/2, PEGELONLINE 0/0, BAFU 0/0 · forecasts 2, 1 without water"
        " · lake views 1, 0 empty, 1 older than 13 h"
    )
    api.run.reset_water_counts()


def test_gap_share_goes_into_the_satellite_file_and_stays(tmp_path, monkeypatch):
    monkeypatch.setattr(sentinel2, "picture", lambda client, bbox, w, h, day: (b"jpg", 0.09))
    ring = [(11.0, 48.0), (11.01, 48.0), (11.01, 48.005), (11.0, 48.005)]
    edge = sentinel2.Pass(date(2026, 11, 17), 1.0)
    clear = sentinel2.Pass(date(2026, 11, 14), 0.0)
    body = publish._picture_meta(tmp_path, ring, {}, publish.Found(edge, None))
    assert body["latest"]["gap"] == 0.09
    # Kept when the same pass is looked at again, and copied when the clearest is the same pass.
    monkeypatch.setattr(sentinel2, "picture", lambda client, bbox, w, h, day: (b"jpg", 0.0))
    again = publish._picture_meta(tmp_path, ring, body, publish.Found(edge, clear))
    assert again["latest"]["gap"] == 0.09 and "gap" not in again["clearest"]
    same = publish._picture_meta(tmp_path / "b", ring, {}, publish.Found(clear, clear))
    assert "gap" not in same["latest"] and "gap" not in same["clearest"]


def test_picture_version_changes_when_the_same_day_is_drawn_again(tmp_path, monkeypatch):
    # 7 Dec 2026: the iPad kept Außenalster's first 4 Dec picture (with a grey strip) under
    # the same address after the published one was drawn again without it.
    monkeypatch.setattr(sentinel2, "picture", lambda client, bbox, w, h, day: (b"first", 0.15))
    ring = [(11.0, 48.0), (11.01, 48.0), (11.01, 48.005), (11.0, 48.005)]
    day = sentinel2.Pass(date(2026, 12, 4), 1.0)
    first = publish._picture_meta(tmp_path, ring, {}, publish.Found(day, None))
    assert len(first["latest"]["v"]) == 8
    # Looked at again: the same file keeps its mark.
    kept = publish._picture_meta(tmp_path, ring, first, publish.Found(day, None))
    assert kept["latest"]["v"] == first["latest"]["v"]
    # Drawn again for the same day (no earlier entry): a new mark, so the apps load it.
    monkeypatch.setattr(sentinel2, "picture", lambda client, bbox, w, h, day: (b"second", 0.0))
    again = publish._picture_meta(tmp_path, ring, {}, publish.Found(day, None))
    assert again["latest"]["date"] == first["latest"]["date"] and again["latest"]["v"] != first["latest"]["v"]
    assert "gap" not in again["latest"]


def test_tiles_follow_a_picture_drawn_again(tmp_path, monkeypatch):
    # 7 Dec 2026: when a day's picture is drawn again, its 10 m tiles are drawn again
    # too, so the full view never shows another drawing than the card.
    rendered = []
    content = {"now": b"first"}
    fake_render(monkeypatch, lambda client, bbox, w, h, day: rendered.append((w, h)) or content["now"])
    monkeypatch.setattr(publish.this_run, "sharp_tiles_left", 1000)
    ring = [(11.0, 48.0), (11.4, 48.0), (11.4, 48.17), (11.0, 48.17)]
    day = sentinel2.Pass(date(2026, 12, 4), 1.0)
    body = publish._picture_meta(tmp_path, ring, {}, publish.Found(day, None))
    tiles = body["sharp"]["rows"] * body["sharp"]["columns"]
    assert len(rendered) == 1 + tiles
    # Looked at again with the picture in place: nothing drawn.
    body = publish._picture_meta(tmp_path, ring, body, publish.Found(day, None))
    assert len(rendered) == 1 + tiles
    # The picture file went missing: drawn again, and its tiles with it.
    (tmp_path / "satellite-latest.jpg").unlink()
    content["now"] = b"second"
    again = publish._picture_meta(tmp_path, ring, body, publish.Found(day, None))
    assert len(rendered) == 2 * (1 + tiles)
    assert again["latest"]["v"] != body["latest"]["v"]
    assert (tmp_path / "satellite-latest-tiles" / "0-0.jpg").read_bytes() == b"second"


def test_same_drawing_keeps_only_files_of_that_drawing():
    entry = {"date": "2026-12-04", "v": "bbbbbbbb"}
    assert publish._same_drawing({"date": "2026-12-04", "v": "bbbbbbbb"}, entry)
    assert publish._same_drawing({"date": "2026-12-04", "v": "aaaaaaaa"}, entry) is None
    assert publish._same_drawing({"date": "2026-12-03", "v": "bbbbbbbb"}, entry) is None
    assert publish._same_drawing({"date": "2026-12-04"}, entry), "an entry from before the mark: same day, same drawing"
    assert publish._same_drawing(None, entry) is None


def test_club_cloud_is_measured_again_for_a_new_drawing(monkeypatch):
    asked = []
    monkeypatch.setattr(sentinel2, "cloud_on", lambda client, ring, day: asked.append(day) or 0.5)
    areas = {"club": [(11.0, 48.0), (11.01, 48.0), (11.01, 48.01)]}
    old = {"date": "2026-12-04", "v": "aaaaaaaa", "clubCloud": {"club": 1.0}}
    same = {"date": "2026-12-04", "v": "aaaaaaaa"}
    publish._club_cloud(None, same, areas, old)
    assert same["clubCloud"] == {"club": 1.0} and asked == []
    new = {"date": "2026-12-04", "v": "bbbbbbbb"}
    publish._club_cloud(None, new, areas, old)
    assert new["clubCloud"] == {"club": 0.5} and len(asked) == 1


def test_ice_map_carries_a_content_mark(tmp_path, monkeypatch):
    from types import SimpleNamespace

    today = date(2026, 12, 7)
    found = SimpleNamespace(day=today, seen_share=1.0, ice_share=0.3, bbox=(11.0, 48.0, 11.1, 48.1))
    monkeypatch.setitem(publish.api.prepared.satellite_ice, "see", [found])
    monkeypatch.setattr(publish.lake_ice_satellite, "png", lambda p: b"ice-one")
    publish.publish_ice_map(tmp_path, ["see"], today)
    meta = publish._read_json(tmp_path / "lakes" / "see" / "satellite")
    assert meta["ice"]["image"] == "ice.png" and len(meta["ice"]["v"]) == 8


class _OrderRecorder:
    """A stand-in uploader that notes each file handed to it and each send, in order."""

    def __init__(self, out):
        self.out, self.steps = out, []

    def add(self, path):
        self.steps.append(path.relative_to(self.out).as_posix())

    def send(self):
        self.steps.append("SEND")


def test_pictures_go_online_before_the_satellite_file_that_names_them(tmp_path, monkeypatch):
    # 7 Dec 2026: pictures reached R2 only with the Pi's daily full copy while the satellite
    # file went up at once, so phones kept an older picture under the new day's address.
    out = tmp_path / "v1"
    recorder = _OrderRecorder(out)
    monkeypatch.setattr(publish.this_run, "uploader", recorder)
    monkeypatch.setattr(publish.this_run, "deferred_pictures", None)
    fake_render(monkeypatch, lambda client, bbox, w, h, day: b"jpg")
    monkeypatch.setattr(sentinel2, "client", lambda: types.SimpleNamespace(close=lambda: None))
    day = sentinel2.Pass(date(2026, 12, 4), 1.0)
    clear = sentinel2.Pass(date(2026, 11, 24), 0.0)
    monkeypatch.setattr(sentinel2, "cloud_by_day", lambda client, ring, start, end: [])
    monkeypatch.setattr(sentinel2, "choose", lambda passes: (day, None, clear))
    ring = [(11.0, 48.0), (11.01, 48.0), (11.01, 48.005), (11.0, 48.005)]
    publish.publish_pictures(out, ["see"], set(), datetime(2026, 12, 7, 0, 30, tzinfo=UTC), publish.PictureAreas(places={"see": [ring]}))
    steps = recorder.steps
    assert "lakes/see/satellite-latest.jpg" in steps and "lakes/see/satellite-clearest.jpg" in steps
    send = steps.index("SEND")
    assert steps.index("lakes/see/satellite-latest.jpg") < send < steps.index("lakes/see/satellite")


def test_ice_map_goes_online_before_the_satellite_file(tmp_path, monkeypatch):
    out = tmp_path / "v1"
    recorder = _OrderRecorder(out)
    monkeypatch.setattr(publish.this_run, "uploader", recorder)
    today = date(2026, 12, 7)
    found = types.SimpleNamespace(day=today, seen_share=1.0, ice_share=0.3, bbox=(11.0, 48.0, 11.1, 48.1))
    monkeypatch.setitem(publish.api.prepared.satellite_ice, "see", [found])
    monkeypatch.setattr(publish.lake_ice_satellite, "png", lambda p: b"ice")
    publish.publish_ice_map(out, ["see"], today)
    assert recorder.steps == ["lakes/see/ice.png", "SEND", "lakes/see/satellite"]


def test_club_forecasts_built_on_several_cores_match_the_api(monkeypatch):
    # Pi speed-up, Nov 2026: club forecasts are built in worker processes, a lake's clubs together,
    # while the next lake's inputs load; the bodies must be the API's own answer.
    import json

    import httpx

    from rowfrog import api

    now = datetime(2026, 11, 10, 9, tzinfo=UTC)
    monkeypatch.setattr(api, "_now", lambda: now)

    async def no_water(client, station, now):
        return None, []

    async def no_warnings(client, club, now):
        return {"status": "ok", "lakeArea": None, "items": []}, []

    monkeypatch.setattr(api, "_water", no_water)
    monkeypatch.setattr(api, "_warnings", no_warnings)

    async def no_air_days(client, lake, today):
        return None

    monkeypatch.setattr(api, "_air_days", no_air_days)
    real_client = httpx.AsyncClient  # nothing else may reach a service either

    def offline_client(*args, **kwargs):
        return real_client(transport=httpx.MockTransport(lambda request: httpx.Response(404)))

    monkeypatch.setattr(api.httpx, "AsyncClient", offline_client)
    monkeypatch.setattr(publish, "CLUB_POOL_FROM", 2)
    monkeypatch.setattr(publish.helper_plan, "HISTORY", {"items": {}, "start": {}})
    clubs = [api._locations.clubs[i] for i in ("mrc-1880", "tutzinger-rv", "ammersee-ruderer", "mrsv-bayern")]
    assert len({c.lake_id for c in clubs}) > 1

    def prepare() -> None:  # building a forecast takes its prepared weather
        for k, club in enumerate(clubs):
            api.prepared.weather[club.id] = weather(k)

    def weather(k: int) -> list:
        return [
            open_meteo.ForecastHour(now + timedelta(hours=h), 8.0, 2.0 + k + h % 7, 5.0 + h % 9, (25.0 * h + k) % 360,
                                    50.0, 10.0, 300.0 if h == 3 else 20_000.0, 0.0, 0.0, True)
            for h in range(12)
        ]

    no_weather = api._locations.clubs["rudergesellschaft-muenchen-1972"]

    def as_json(body):
        return json.loads(json.dumps(body))

    try:
        prepare()
        expected = {c.id: as_json(publish.built(api.club_forecast(c.id))[0]) for c in clubs}
        prepare()
        part = clubs + [no_weather]
        got = publish.club_forecasts(part, workers=2)
        assert [c.id for c, _, _ in got] == [c.id for c in part], "in the order asked"
        for club, body, problem in got[:-1]:
            assert problem is None and as_json(body) == expected[club.id]
        assert got[-1][1:] == (None, "no forecast loaded")
        # The helpers measured one club's CPU and their own start (decision 0101).
        kept = publish.helper_plan.HISTORY
        assert kept["items"][publish.helper_plan.kind("club builds")][-1] > 0
        assert kept["start"]["club builds"][-1] > 0

        class BrokenPool:  # the worker processes cannot start (out of memory, say)
            def __init__(self, *args, **kwargs):
                raise OSError("no workers")

        monkeypatch.setattr(publish, "ProcessPoolExecutor", BrokenPool)
        prepare()
        for club, body, problem in publish.club_forecasts(clubs, workers=2):
            assert problem is None and as_json(body) == expected[club.id]
    finally:
        for club in clubs:
            api.prepared.weather.pop(club.id, None)


def test_club_inputs_side_by_side_give_the_same_forecasts(monkeypatch):
    # Pi speed-up, 29 Nov 2026 (decision 0080): CLUB_INPUTS_AT_ONCE clubs' inputs load side by
    # side; the forecasts must be the same as one club after another, in the order asked.
    import json

    import httpx

    from rowfrog import api

    now = datetime(2026, 11, 10, 9, tzinfo=UTC)
    monkeypatch.setattr(api, "_now", lambda: now)

    async def no_water(client, station, now):
        await asyncio.sleep(0.01)  # an answer takes a moment, so the clubs really overlap
        return None, []

    async def no_warnings(client, club, now):
        return {"status": "ok", "lakeArea": None, "items": []}, []

    async def no_air_days(client, lake, today):
        return None

    monkeypatch.setattr(api, "_water", no_water)
    monkeypatch.setattr(api, "_warnings", no_warnings)
    monkeypatch.setattr(api, "_air_days", no_air_days)
    real_client = httpx.AsyncClient

    def offline_client(*args, **kwargs):
        return real_client(transport=httpx.MockTransport(lambda request: httpx.Response(404)))

    monkeypatch.setattr(api.httpx, "AsyncClient", offline_client)
    clubs = [api._locations.clubs[i] for i in ("mrc-1880", "tutzinger-rv", "ammersee-ruderer", "mrsv-bayern")]
    no_weather = api._locations.clubs["rudergesellschaft-muenchen-1972"]
    part = clubs + [no_weather]

    def run(at_once: str) -> list:
        for k, club in enumerate(clubs):
            api.prepared.weather[club.id] = [
                open_meteo.ForecastHour(now + timedelta(hours=h), 8.0, 2.0 + k + h % 7, 5.0 + h % 9, (25.0 * h + k) % 360,
                                        50.0, 10.0, 20_000.0, 0.0, 0.0, True)
                for h in range(12)
            ]
        monkeypatch.setenv("CLUB_INPUTS_AT_ONCE", at_once)
        return [(c.id, json.loads(json.dumps(body)), problem) for c, body, problem in publish.club_forecasts(part, workers=1)]

    try:
        one_by_one = run("1")
        assert [row[0] for row in one_by_one] == [c.id for c in part]
        assert one_by_one[-1][1:] == (None, "no forecast loaded")
        assert all(problem is None for _, _, problem in one_by_one[:-1])
        assert run("4") == one_by_one
        assert run("8") == one_by_one
        monkeypatch.delenv("CLUB_INPUTS_AT_ONCE")
        assert publish.club_inputs_at_once() == 8  # the default since the Pi trial (decision 0132)
    finally:
        for club in clubs:
            api.prepared.weather.pop(club.id, None)


def test_shared_loaders_ask_once_and_gkd_gets_at_most_two_requests_at_a_time():
    # Clubs loading side by side share stations: a shared loader runs one call per key at a time,
    # so the second club finds the first one's answer; GKD never sees more than gkd.AT_ONCE (2, decision 0111).
    import httpx

    from rowfrog import api
    from rowfrog.sources import gkd

    running, most, calls = 0, 0, []

    @api._one_at_a_time(lambda key: key)
    async def load(key):
        nonlocal running, most
        running += 1
        most = max(most, running)
        calls.append(key)
        await asyncio.sleep(0.01)
        running -= 1

    async def side_by_side():
        await asyncio.gather(load("a"), load("a"), load("a"))
        await asyncio.gather(load("a"), load("b"), load("c"))

    asyncio.run(side_by_side())
    assert calls == ["a"] * 4 + ["b", "c"]
    assert most == 3, "different keys still load side by side"

    at_gkd, gkd_most = 0, 0

    async def answer(request):
        nonlocal at_gkd, gkd_most
        at_gkd += 1
        gkd_most = max(gkd_most, at_gkd)
        await asyncio.sleep(0.01)
        at_gkd -= 1
        return httpx.Response(200, text="<table></table>")

    async def pages():
        async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
            await asyncio.gather(*(gkd._page(client, str(n)) for n in range(4)))

    asyncio.run(pages())
    assert gkd_most == gkd.AT_ONCE == 2


def test_the_radar_loads_beside_the_weather(monkeypatch):
    # Pi speed-up #5, Nov 2026: the radar is loaded in a thread while the weather loads.
    import threading

    started, release = threading.Event(), threading.Event()

    async def nowcasts(points):
        started.set()
        assert release.wait(5), "the publishing process went on meanwhile"
        return {club_id: {"steps": []} for club_id in points}

    monkeypatch.setattr(publish.dwd_radar, "nowcasts", nowcasts)
    job = publish.radar_started({"mrc-1880": (47.9, 11.3)})
    assert started.wait(5) and not job.done()
    release.set()  # the "weather" is loaded; now the radar is picked up
    assert job.result(5) == {"mrc-1880": {"steps": []}}
    assert publish.radar_started({}) is None


def _small_state(path):
    state = publish.State(path)
    hour = open_meteo.ForecastHour(
        time=utc(16, 12), temperature_c=5, wind_speed_ms=2, wind_gust_ms=4, wind_from_deg=0, cloud_cover_pct=90,
        cloud_cover_low_pct=None, visibility_m=20000, precipitation_mm=0.0, cape_jkg=0, is_day=True, weather_code=3,
    )
    state.clubs["a"] = (utc(16, 11), [hour])
    state.lakes["see"] = (utc(16, 11), 1, [[hour]])
    return state


def test_the_state_is_two_packed_files_and_unchanged_weather_is_not_written_again(tmp_path, monkeypatch):
    monkeypatch.setattr(publish.this_run, "state_writes", [])
    path = tmp_path / "publish.pickle"
    state = _small_state(path)
    state.save()
    assert [name for name, _ in publish.this_run.state_writes] == ["weather", "rest"]
    assert path.read_bytes()[:2] == b"\x1f\x8b" and (tmp_path / "publish_weather.pickle").exists()
    state.save()  # nothing changed: nothing written
    assert len(publish.this_run.state_writes) == 2
    again = publish.State(path)
    assert again.clubs["a"][1][0].temperature_c == 5 and again.lakes["see"][2][0][0].weather_code == 3
    again.warn_cells["a"] = (utc(16, 12), 7)  # only the small rest changed
    again.save()
    assert [name for name, _ in publish.this_run.state_writes[2:]] == ["rest"]
    again.clubs["b"] = again.clubs["a"]
    again.save()
    assert [name for name, _ in publish.this_run.state_writes[3:]] == ["weather", "rest"]
    assert "b" in publish.State(path).clubs


def test_a_state_of_another_format_starts_afresh(tmp_path, capsys):
    import pickle

    path = tmp_path / "publish.pickle"
    old = _small_state(None)
    path.write_bytes(pickle.dumps({
        "clubs": old.clubs, "lakes": old.lakes, "ice_map": (None, {}), "ice_temps": {}, "outlooks": {},
        "warn_cells": {"a": (utc(16, 11), 7)},
    }))
    state = publish.State(path)
    assert state.clubs == {} and state.warn_cells == {}
    assert "state not readable, starting afresh" in capsys.readouterr().out


def test_a_save_cut_off_halfway_leaves_the_last_whole_file(tmp_path, monkeypatch):
    import pytest

    path = tmp_path / "publish.pickle"
    state = _small_state(path)
    state.save()
    before = path.read_bytes()
    state.warn_cells["a"] = (utc(16, 12), 7)

    def power_cut(fd):
        raise OSError("power cut")

    monkeypatch.setattr(publish.os, "fsync", power_cut)
    with pytest.raises(OSError):
        state.save()
    assert path.read_bytes() == before  # the half-written copy is only the temporary file
    monkeypatch.undo()
    assert "a" in publish.State(path).clubs


def test_pictures_copernicus_refused_twice_go_to_the_end_then_first_in_the_next_run(tmp_path, monkeypatch, capsys):
    ring = [(11.0, 48.0), (11.01, 48.0), (11.01, 48.005), (11.0, 48.005)]
    places = {i: [ring] for i in ("a-see", "b-see", "c-see")}
    refusals = {"a-see": 2, "b-see": 1}
    order = []

    class Client:
        def close(self):
            pass

    def cloud(client, ring, start, end):
        order.append(lake[0])
        if refusals.get(lake[0], 0):
            refusals[lake[0]] -= 1
            raise sentinel2.Deferred("429 twice")
        return []

    lake = [None]
    real_part = publish.call_log.set_part
    monkeypatch.setattr(publish.sentinel2, "client", lambda: Client())
    monkeypatch.setattr(publish.sentinel2, "cloud_by_day", cloud)
    monkeypatch.setattr(publish, "_picture_meta", lambda *a, **k: {})
    monkeypatch.setattr(publish.outlines, "load", lambda i: [ring])
    monkeypatch.setattr(publish.this_run, "deferred_pictures", tmp_path / "copernicus_deferred.json")
    # Which lake is being looked at: the loop sets the call log's part just before.
    monkeypatch.setattr(publish, "_read_json", lambda path: (lake.__setitem__(0, path.parent.name) or {}) if path.name == "satellite" else publish_read(path))
    publish_read = _real_read
    # One at a time: `lake` above tracks the one lake being looked at (the side-by-side case is
    # test_pictures_side_by_side_look_at_every_lake_once_and_retry_refused_ones).
    monkeypatch.setenv("PICTURES_AT_ONCE", "1")
    now = datetime(2026, 11, 29, 12, tzinfo=UTC)
    publish.publish_pictures(tmp_path, ["a-see", "b-see", "c-see"], set(), now, publish.PictureAreas(places))
    assert order == ["a-see", "b-see", "c-see", "a-see", "b-see"]
    assert publish._read_json(tmp_path / "copernicus_deferred.json") == {"lakes": ["a-see"]}
    order.clear()
    publish.publish_pictures(tmp_path, ["b-see", "c-see", "a-see"], set(), now + timedelta(days=6), publish.PictureAreas(places))
    assert order[0] == "a-see"  # first in the next run
    assert not (tmp_path / "copernicus_deferred.json").exists()
    assert real_part is publish.call_log.set_part


_real_read = publish._read_json


def test_radar_is_kept_while_its_steps_still_reach_ahead(tmp_path):
    now = datetime(2026, 11, 24, 7, 30, tzinfo=UTC)
    for club, minutes in (("fresh", 30), ("old", 125)):
        folder = tmp_path / "clubs" / club
        folder.mkdir(parents=True)
        radar = {"reference": (now - timedelta(minutes=minutes)).isoformat(), "steps": []}
        (folder / "forecast").write_text(__import__("json").dumps({"radar": radar}))
    kept = publish.kept_radar(tmp_path, ["fresh", "old", "missing"], now)
    assert list(kept) == ["fresh"]


def test_files_gone_since_the_last_run_are_listed_for_the_last_copy(tmp_path):
    site, state = tmp_path / "v1", tmp_path / "state"
    state.mkdir()
    for name in ("clubs/a/forecast", "clubs/b/forecast", "lakes/x/satellite-latest-tiles/0-0.jpg"):
        (site / name).parent.mkdir(parents=True, exist_ok=True)
        (site / name).write_text("{}")
    # First run: no list from a last run, so no deleted_files.txt (the Pi then syncs in full).
    assert publish.record_deleted_files(site, state) is None
    assert not (state / publish.DELETED_FILES).exists()
    # Nothing gone: an empty list.
    assert publish.record_deleted_files(site, state) == 0
    assert (state / publish.DELETED_FILES).read_text() == ""
    # A club and a lake's old tiles gone, a new file added: only the gone ones are listed.
    (site / "clubs/b/forecast").unlink()
    publish.shutil.rmtree(site / "lakes/x/satellite-latest-tiles")
    (site / "clubs/c").mkdir()
    (site / "clubs/c/forecast").write_text("{}")
    assert publish.record_deleted_files(site, state) == 2
    assert (state / publish.DELETED_FILES).read_text().splitlines() == [
        "clubs/b/forecast", "lakes/x/satellite-latest-tiles/0-0.jpg"]
    # The next run lists only what went since then.
    assert publish.record_deleted_files(site, state) == 0


def test_no_deleted_files_list_without_a_state_folder(tmp_path):
    assert publish.record_deleted_files(tmp_path, None) is None


def test_uploads_to_r2_land_on_call_lines_by_kind(tmp_path, monkeypatch):
    # Decision 0098: each file put online is one R2 write; the call lines say which kind of file.
    from rowfrog import call_log

    rclone = tmp_path / "bin" / "rclone"  # a stand-in that only says it worked
    rclone.parent.mkdir()
    rclone.write_text(f"#!{sys.executable}\nimport sys\nsys.exit(0)\n")
    rclone.chmod(0o755)
    monkeypatch.setattr(call_log, "LOG", call_log.Log())
    out = tmp_path / "v1"
    uploader = publish.Uploader(out, f"{rclone} copy {{files}} r2:x/v1/", every=60)
    monkeypatch.setattr(publish.this_run, "uploader", uploader)
    publish.write(out / "clubs" / "a" / "forecast", {"x": 1})
    publish.write(out / "lakes" / "b" / "view", {"y": 2})
    uploader.close()
    lines = {(l["service"], l["category"]): l for l in call_log.current_rows()}
    assert lines[("r2", "club-forecast")]["requests"] == 1
    assert lines[("r2", "lake-view")]["bytes_out"] == (out / "lakes" / "b" / "view").stat().st_size


def test_the_helper_history_is_kept_in_the_state(tmp_path, monkeypatch):
    # Decision 0101: the per-item and start CPU of the last runs survive to the next run.
    monkeypatch.setattr(publish.helper_plan, "HISTORY", {"items": {"club builds · all clubs · ladder on": [0.3]},
                                                         "start": {"club builds": [2.5]}})
    publish.State(tmp_path / "state.pickle").save()
    monkeypatch.setattr(publish.helper_plan, "HISTORY", {"items": {}, "start": {}})
    publish.State(tmp_path / "state.pickle")
    assert publish.helper_plan.HISTORY == {"items": {"club builds · all clubs · ladder on": [0.3]},
                                           "start": {"club builds": [2.5]}}


def test_lake_view_inputs_load_side_by_side_in_order(monkeypatch):
    # Pi speed-up, 9 Dec 2026 (decision 0104): LAKE_INPUTS_AT_ONCE lakes' view inputs load side by
    # side; the result keeps the order asked, a failing lake is left out, and 1 is one after another.
    from rowfrog import api
    from rowfrog.errors import Unavailable

    running = {"now": 0, "most": 0}

    async def fake_inputs(lake_id):
        running["now"] += 1
        running["most"] = max(running["most"], running["now"])
        try:
            await asyncio.sleep(0.01 if lake_id != "b" else 0.03)  # "b" answers last
            if lake_id == "bad":
                raise Unavailable(status_code=404, detail="no outline for this lake")
            if lake_id == "boom":
                raise RuntimeError("SSL record layer failure")
            return (lake_id, "inputs")
        finally:
            running["now"] -= 1

    monkeypatch.setattr(api, "lake_view_inputs", fake_inputs)
    lakes = ["a", "b", "bad", "c", "boom", "d", "e", "f"]
    want = [(x, "inputs") for x in ("a", "b", "c", "d", "e", "f")]

    assert publish.lake_inputs_at_once() == 4
    assert publish.lake_view_inputs(lakes) == want
    assert running["most"] == 4

    running["most"] = 0
    monkeypatch.setenv("LAKE_INPUTS_AT_ONCE", "1")
    assert publish.lake_view_inputs(lakes) == want
    assert running["most"] == 1

    monkeypatch.setenv("LAKE_INPUTS_AT_ONCE", "many")
    assert publish.lake_inputs_at_once() == 4
    assert publish.lake_view_inputs([]) == []


def test_pictures_side_by_side_look_at_every_lake_once_and_retry_refused_ones(tmp_path, monkeypatch):
    # Since 17 Dec 2026 two by default (0105): PICTURES_AT_ONCE lakes are looked for side by side; every lake due is
    # looked at once, at most that many at a time, lakes refused twice once more at the end, one
    # after another; the per-run limit still holds.
    import threading
    import time as _time

    from rowfrog.sources import sentinel2

    names = [f"see-{i}" for i in range(6)]
    rings = {n: [[(11.0 + i / 100, 48.0), (11.01 + i / 100, 48.0), (11.01 + i / 100, 48.005)]] for i, n in enumerate(names)}
    by_ring = {id(r[0]): n for n, r in rings.items()}
    refusals = {"see-1": 2, "see-4": 4}
    order, running = [], {"now": 0, "most": 0}
    lock = threading.Lock()

    class Client:
        def close(self):
            pass

    def cloud(client, ring, start, end):
        lake = by_ring[id(ring)]
        with lock:
            order.append(lake)
            running["now"] += 1
            running["most"] = max(running["most"], running["now"])
        try:
            _time.sleep(0.02)
            with lock:
                if refusals.get(lake, 0):
                    refusals[lake] -= 2
                    raise sentinel2.Deferred("429 twice")
            return []
        finally:
            with lock:
                running["now"] -= 1

    monkeypatch.setattr(publish.sentinel2, "client", lambda: Client())
    monkeypatch.setattr(publish.sentinel2, "cloud_by_day", cloud)
    monkeypatch.setattr(publish, "_picture_meta", lambda *a, **k: {})
    monkeypatch.setattr(publish.this_run, "deferred_pictures", tmp_path / "copernicus_deferred.json")
    monkeypatch.setenv("PICTURES_AT_ONCE", "2")
    now = datetime(2026, 12, 10, 12, tzinfo=UTC)
    publish.publish_pictures(tmp_path, names, set(), now, publish.PictureAreas(places=rings))
    assert running["most"] == 2
    assert sorted(order[:6]) == names and order[6:] == ["see-1", "see-4"]
    assert publish._read_json(tmp_path / "copernicus_deferred.json") == {"lakes": ["see-4"]}
    assert all((tmp_path / "lakes" / n / "satellite").exists() for n in names if n != "see-4")

    order.clear()
    monkeypatch.setattr(publish, "PICTURES_PER_RUN", 2)
    more = {n: [[(12.0 + i / 100, 48.0), (12.01 + i / 100, 48.0), (12.01 + i / 100, 48.005)]] for i, n in enumerate(("new-a", "new-b"))}
    by_ring.update({id(r[0]): n for n, r in more.items()})
    publish.publish_pictures(tmp_path, ["new-a", "new-b", "see-4"], set(), now, publish.PictureAreas(places=more | {"see-4": rings["see-4"]}))
    # see-4 (held over) comes first, then one more within the limit of 2
    assert sorted(order) == ["new-a", "see-4"]
    assert not (tmp_path / "copernicus_deferred.json").exists()
    assert publish.pictures_at_once() == 2
    monkeypatch.setenv("PICTURES_AT_ONCE", "x")
    assert publish.pictures_at_once() == 2
    monkeypatch.setenv("PICTURES_AT_ONCE", "1")
    assert publish.pictures_at_once() == 1
    monkeypatch.delenv("PICTURES_AT_ONCE")
    assert publish.pictures_at_once() == publish.PICTURES_AT_ONCE == 2  # default since 17 Dec 2026 (0105)


def test_a_look_that_fails_after_a_new_picture_keeps_the_old_one(tmp_path, monkeypatch):
    # Stale copies audit #14 (12 Dec 2026): the new latest picture was in place while the
    # clearest failed, so the old satellite file named the new picture with the old day.
    small = [(11.0, 48.0), (11.01, 48.0), (11.01, 48.005), (11.0, 48.005)]
    old_day, new_day, clear_day = (sentinel2.Pass(date(2026, 12, d), c) for d, c in ((4, 0.5), (10, 0.6), (9, 0.05)))
    fake_render(monkeypatch, lambda client, bbox, w, h, day: f"pass {day}".encode())
    first = publish._picture_meta(tmp_path, small, {}, publish.Found(old_day, old_day))
    assert (tmp_path / "satellite-latest.jpg").read_bytes() == b"pass 2026-12-04"

    def render(client, bbox, w, h, day):
        if day == clear_day.day:
            raise publish.httpx.ConnectError("Copernicus went away")
        return f"pass {day}".encode()

    fake_render(monkeypatch, render)
    staged: list = []
    try:
        publish._picture_meta(tmp_path, small, first, publish.Found(new_day, clear_day), publish.Render(staged=staged))
    except publish.httpx.HTTPError:
        publish._discard_staged(staged)
    assert (tmp_path / "satellite-latest.jpg").read_bytes() == b"pass 2026-12-04", "the old picture beside the old file"
    assert not list(tmp_path.glob("*.new")), "nothing left half-written"
    # The next look that works puts the new pictures in place together.
    fake_render(monkeypatch, lambda client, bbox, w, h, day: f"pass {day}".encode())
    staged = []
    body = publish._picture_meta(tmp_path, small, first, publish.Found(new_day, clear_day), publish.Render(staged=staged))
    assert (tmp_path / "satellite-latest.jpg").read_bytes() == b"pass 2026-12-04", "still waiting for the satellite file"
    publish._commit_staged(staged)
    assert (tmp_path / "satellite-latest.jpg").read_bytes() == b"pass 2026-12-10"
    assert body["latest"]["v"] == publish._picture_version(tmp_path / "satellite-latest.jpg")


def test_a_failed_look_leaves_the_satellite_file_and_pictures_as_they_were(tmp_path, monkeypatch):
    # The whole look in publish_pictures: the club cloud fails after the pictures were made.
    calls = []
    monkeypatch.setattr(publish, "_club_cloud", lambda *a: (_ for _ in ()).throw(ValueError("cloud")))
    monkeypatch.setattr(publish.sentinel2, "client", lambda: types.SimpleNamespace(close=lambda: None))
    monkeypatch.setattr(publish.sentinel2, "cloud_by_day", lambda *a: [sentinel2.Pass(date(2026, 12, 10), 0.6)])
    monkeypatch.setattr(publish.this_run, "uploader", None)
    monkeypatch.setattr(publish.this_run, "deferred_pictures", None)
    fake_render(monkeypatch, lambda client, bbox, w, h, day: calls.append(day) or b"new")
    folder = tmp_path / "lakes" / "test-see"
    folder.mkdir(parents=True)
    (folder / "satellite-latest.jpg").write_bytes(b"old")
    ring = [(11.0, 48.0), (11.01, 48.0), (11.01, 48.005), (11.0, 48.005)]
    now = datetime(2026, 12, 12, 12, tzinfo=UTC)
    publish.publish_pictures(tmp_path, ["test-see"], {"test-see"}, now, publish.PictureAreas({"test-see": [ring]}, {}))
    assert calls, "the new picture was drawn"
    assert (folder / "satellite-latest.jpg").read_bytes() == b"old"
    assert not (folder / "satellite").exists() and not list(folder.glob("*.new"))


def test_tiles_drawn_in_a_later_run_bring_the_picture_drawn_again(tmp_path, monkeypatch):
    # Stale copies audit #15 (12 Dec 2026): tiles that waited for a later run came from that
    # run's data, but kept the picture's "v": the full view and the card showed two drawings.
    content = {"now": b"first"}
    fake_render(monkeypatch, lambda client, bbox, w, h, day: content["now"])
    monkeypatch.setattr(publish.this_run, "sharp_tiles_left", 3)
    ring = [(11.0, 48.0), (11.4, 48.0), (11.4, 48.17), (11.0, 48.17)]
    day = sentinel2.Pass(date(2026, 10, 8), 0.05)
    body = publish._picture_meta(tmp_path, ring, {}, publish.Found(day, None))
    assert "tiles" not in body["latest"]
    content["now"] = b"filled in"
    monkeypatch.setattr(publish.this_run, "sharp_tiles_left", 100)
    again = publish._picture_meta(tmp_path, ring, body, publish.Found(day, None))
    assert again["latest"]["tiles"] and again["latest"]["v"] != body["latest"]["v"]
    assert (tmp_path / "satellite-latest.jpg").read_bytes() == b"filled in"
    assert (tmp_path / "satellite-latest-tiles" / "0-0.jpg").read_bytes() == b"filled in"
    # No room for the tiles in this run: the picture stays as it is.
    monkeypatch.setattr(publish.this_run, "sharp_tiles_left", 3)
    kept = publish._picture_meta(tmp_path / "b", ring, {}, publish.Found(day, None))
    assert publish._picture_meta(tmp_path / "b", ring, kept, publish.Found(day, None))["latest"]["v"] == kept["latest"]["v"]


def test_folders_of_clubs_and_lakes_gone_from_the_catalogue_are_removed(tmp_path):
    # Stale copies audit #13 (12 Dec 2026): their files stayed, frozen at the last build.
    import dataclasses

    from rowfrog import locations

    every = list(locations.load().clubs.values())
    clubs = [c for c in every if c.lake_id == "starnberger-see"][:2]
    river = dataclasses.replace(clubs[0], id="river-club", lake_id="river-without-a-section")
    keep = [f"clubs/{c.id}/forecast" for c in clubs] + ["lakes/starnberger-see/view", "lakes/club-river-club/satellite", "lakes/index"]
    gone = ["clubs/gone-club/forecast", "clubs/gone-club/models/icon/forecast", "lakes/gone-see/view"]
    for name in keep + gone:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("{}")
    assert publish.remove_gone_places(tmp_path, clubs + [river]) == (1, 1)
    assert all((tmp_path / n).exists() for n in keep)
    assert not (tmp_path / "clubs/gone-club").exists() and not (tmp_path / "lakes/gone-see").exists()
    # Nothing left to remove.
    assert publish.remove_gone_places(tmp_path, clubs + [river]) == (0, 0)
    # An empty catalogue removes nothing.
    assert publish.remove_gone_places(tmp_path, []) is None


def test_a_catalogue_that_did_not_load_whole_removes_nothing(tmp_path):
    from rowfrog import locations

    clubs = list(locations.load().clubs.values())[:40]
    for c in clubs:
        (tmp_path / "clubs" / c.id).mkdir(parents=True)
    # Only 5 of the 40 in the catalogue: 35 would go, more than 25 and a tenth.
    assert publish.remove_gone_places(tmp_path, clubs[:5]) is None
    assert len(list((tmp_path / "clubs").iterdir())) == 40


def _status_error(code):
    request = httpx.Request("GET", "https://api.open-meteo.com/v1/forecast")
    return httpx.HTTPStatusError("x", request=request, response=httpx.Response(code, request=request))


def test_a_busy_batch_is_tried_again_after_seconds_and_a_rate_limited_one_past_the_minute():
    assert publish.batch_retry_wait(_status_error(503), 0) == 10
    assert publish.batch_retry_wait(_status_error(503), 1) == 30
    assert publish.batch_retry_wait(httpx.ReadTimeout("slow"), 0) == 10
    assert publish.batch_retry_wait(_status_error(429), 0) == 65
    assert publish.batch_retry_wait(_status_error(429), 1) == 120
    assert publish.batch_retry_wait(_status_error(503), 2) is None  # three attempts in all


def test_a_batch_held_back_by_the_hourly_limit_is_not_tried_again():
    assert publish.batch_retry_wait(open_meteo.HourLimit("hour used up"), 0) is None


def test_the_run_starts_with_the_open_meteo_calls_of_the_last_hour(tmp_path, monkeypatch):
    import json

    day = tmp_path / "2026-12-20.jsonl"
    runs = [("20:00:05", "20:11:00", 1300), ("20:30:05", "20:41:00", 2500)]
    day.write_text("".join(json.dumps({"time": f"2026-12-20T{end}Z", "day": "2026-12-20", "info": {"start": f"2026-12-20T{start}Z"},
                                       "lines": [{"service": "open-meteo", "calls": calls}]}) + "\n" for start, end, calls in runs))
    monkeypatch.setattr(publish.call_log, "folder", lambda: tmp_path)
    assert publish.open_meteo_last_hour(datetime(2026, 12, 20, 21, 30, tzinfo=UTC)) == 2500


def test_a_batch_is_not_tried_again_while_open_meteo_counts_as_down(monkeypatch):
    assert publish.batch_retry_wait(publish.outage.SourceDown("openmeteo down; not sent"), 0) is None
    monkeypatch.setattr(open_meteo, "_down_until", float("inf"))
    assert publish.batch_retry_wait(_status_error(503), 0) is None


def test_batches_wait_only_as_long_as_the_failure_needs(monkeypatch):
    answers = [_status_error(503), "ok", publish.outage.SourceDown("openmeteo down; not sent")]
    waits = []

    async def fetch_many(client, batch, hours, hourly):
        answer = answers.pop(0)
        if answer != "ok":
            raise answer
        return [[] for _ in batch]

    async def wait(seconds):
        waits.append(seconds)

    async def no_fog(points, forecasts):
        return forecasts

    monkeypatch.setattr(open_meteo, "fetch_many", fetch_many)
    monkeypatch.setattr(publish.asyncio, "sleep", wait)
    monkeypatch.setattr(publish, "_fog_async", no_fog)
    points = [(47.9, 11.3)] * (publish.BATCH + 1)  # two batches
    out, problems = asyncio.run(publish._batched(points, ["temperature_2m"]))
    # Batch 1: a 503, then 10 s, then it comes. Batch 2: Open-Meteo counts as down, so no waiting.
    assert waits == [10]
    assert out[: publish.BATCH] == [[]] * publish.BATCH and out[publish.BATCH:] == [None]
    assert len(problems) == 2


def _lake_weather_setup(monkeypatch):
    """lake_weather with made-up grids (2 points a lake, "broken" has no outline) and a fake
    Open-Meteo that records each batch; returns (asked, notes)."""
    from types import SimpleNamespace

    from rowfrog import api

    def grid(lake_id, outline):
        if lake_id == "broken":
            raise ValueError("no outline")
        k = sum(map(ord, lake_id)) % 50 / 100
        return SimpleNamespace(samples=[(11.3 + k, 47.9), (11.31 + k, 47.91)])

    asked, notes = [], []

    async def fetch(points, hourly):
        asked.append(list(points))
        assert hourly == open_meteo.LAKE_HOURLY
        # The second batch (lakes nobody uses) loses its last point.
        last_fails = len(asked) == 2
        return [None if last_fails and n == len(points) - 1 else [("hour", p)] for n, p in enumerate(points)], (
            ["batch 1 attempt 1: timeout"] if last_fails else [])

    monkeypatch.setattr(api, "lake_grid", grid)
    monkeypatch.setattr(publish.outlines, "load", lambda lake_id: None)
    monkeypatch.setattr(publish, "_batched", fetch)
    monkeypatch.setattr(publish.place_log, "note", lambda *a: notes.append(a))
    monkeypatch.setattr(publish.this_run, "counts", publish.RunCounts())
    monkeypatch.setattr(api.prepared, "lake_weather", {})
    monkeypatch.setattr(api.prepared, "lake_samples", {})
    return asked, notes


def test_lake_weather_loads_due_lakes_used_first_and_keeps_old_weather_on_failure(monkeypatch, capsys):
    from rowfrog import api

    asked, notes = _lake_weather_setup(monkeypatch)
    now = utc(23, 14, 0)
    state = publish.State(None)
    state.lakes = {
        "quiet": (utc(23, 13), 2, ["kept quiet"]),  # nobody uses it, loaded this morning: not due (12 h)
        "old": (utc(20, 0), 2, ["kept old"]),  # nobody uses it, days old: due, its last point fails
        "regrid": (utc(23, 13), 3, ["kept regrid"]),  # its grid has 2 points now, not 3: due again
    }
    lakes = ["regrid", "old", "used", "quiet", "broken"]
    ready = publish.lake_weather(state, lakes, {"used"}, now)
    out = capsys.readouterr().out

    # The used lake in a batch of its own, first; then the others in the order they were listed.
    pts = {i: [(lat, lon) for lon, lat in api.lake_grid(i, None).samples] for i in ("used", "regrid", "old")}
    assert asked == [pts["used"], pts["regrid"] + pts["old"]]
    assert state.lakes["used"] == (now, 2, [[("hour", p)] for p in pts["used"]])
    assert state.lakes["regrid"] == (now, 2, [[("hour", p)] for p in pts["regrid"]])
    assert state.lakes["old"] == (utc(20, 0), 2, ["kept old"])
    assert state.lakes["quiet"] == (utc(23, 13), 2, ["kept quiet"])
    assert "  lake grid broken: ValueError('no outline')" in out
    assert "  lake weather batch 1 attempt 1: timeout" in out
    assert ("  lake weather: 3 due, 2 loaded fresh (6 points), 1 failed, 2 kept from earlier"
            " (oldest 20 Oct 00:00 UTC), 1 with none") in out
    assert publish.this_run.counts.lakes == {"regrid": "fresh", "old": "kept", "used": "fresh", "quiet": "kept",
                                             "broken": "none"}
    assert notes == [("lake", "used", True, 2), ("lake", "regrid", False, 2)]
    # Every lake with weather is handed to the lake views; the used one gets more sample points.
    assert ready == ["regrid", "old", "used", "quiet"]
    assert api.prepared.lake_weather["old"] == ["kept old"]
    assert api.prepared.lake_samples == {"used": publish.lake_view.USED_SAMPLES}


def test_lake_weather_asks_nothing_when_no_lake_is_due(monkeypatch, capsys):
    asked, _ = _lake_weather_setup(monkeypatch)
    now = utc(23, 14, 0)
    state = publish.State(None)
    state.lakes = {"quiet": (utc(23, 13), 2, ["kept"])}
    assert publish.lake_weather(state, ["quiet"], set(), now) == ["quiet"]
    assert asked == []
    assert "  lake weather: 0 due, 0 loaded fresh (0 points), 0 failed, 1 kept from earlier" in capsys.readouterr().out


def test_pictures_do_nothing_without_a_copernicus_sign_in(tmp_path, monkeypatch):
    monkeypatch.setattr(publish.sentinel2, "client", lambda: None)
    monkeypatch.setattr(publish.sentinel2, "cloud_by_day", lambda *a: pytest.fail("asked without a sign-in"))
    publish.publish_pictures(tmp_path, ["see"], set(), datetime(2026, 12, 14, 12, tzinfo=UTC), publish.PictureAreas(places={"see": [[(11.3, 47.9)]]}))
    assert not (tmp_path / "lakes").exists()


@pytest.mark.parametrize("renewed", [True, False])
def test_a_401_renews_the_sign_in_once_or_stops_the_pictures(tmp_path, monkeypatch, capsys, renewed):
    """A refused sign-in (401) gets one new sign-in; when that fails too, the remaining lakes wait for the next run."""
    ring = [(11.3, 47.9), (11.31, 47.9), (11.31, 47.91)]
    places = {i: [ring] for i in ("a-see", "b-see", "c-see")}
    made, closed, asked = [], [], []

    class Client:
        def __init__(self):
            made.append(self)

        def close(self):
            closed.append(self)

    def new_client():
        return Client() if renewed or not made else None

    def cloud(client, ring_, start, end):
        asked.append(made.index(client))
        if client is made[0]:
            request = httpx.Request("GET", "https://sh.dataspace.copernicus.eu/x")
            raise httpx.HTTPStatusError("401", request=request, response=httpx.Response(401, text="expired", request=request))
        return []

    monkeypatch.setattr(publish.sentinel2, "client", new_client)
    monkeypatch.setattr(publish.sentinel2, "cloud_by_day", cloud)
    monkeypatch.setattr(publish, "_picture_meta", lambda *a, **k: {})
    monkeypatch.setattr(publish.this_run, "deferred_pictures", None)
    monkeypatch.setenv("PICTURES_AT_ONCE", "1")
    publish.publish_pictures(tmp_path, ["a-see", "b-see", "c-see"], set(), datetime(2026, 12, 14, 12, tzinfo=UTC), publish.PictureAreas(places))
    assert "  picture a-see: HTTP 401 expired" in capsys.readouterr().out
    if renewed:
        # The first lake fails with the old sign-in; the others use the new one; both clients are closed.
        assert asked == [0, 1, 1] and len(made) == 2 and sorted(map(id, closed)) == sorted(map(id, made))
        assert (tmp_path / "lakes" / "c-see" / "satellite").exists()
    else:
        assert asked == [0] and len(made) == 1 and closed == made
        assert not (tmp_path / "lakes" / "b-see").exists()


def test_deferred_pictures_that_cannot_be_kept_are_reported(tmp_path, monkeypatch, capsys):
    ring = [(11.3, 47.9), (11.31, 47.9), (11.31, 47.91)]

    class Client:
        def close(self):
            pass

    def cloud(*a):
        raise sentinel2.Deferred("429 twice")

    monkeypatch.setattr(publish.sentinel2, "client", lambda: Client())
    monkeypatch.setattr(publish.sentinel2, "cloud_by_day", cloud)
    monkeypatch.setattr(publish.this_run, "deferred_pictures", tmp_path / "no-folder" / "copernicus_deferred.json")
    publish.publish_pictures(tmp_path, ["see"], set(), datetime(2026, 12, 14, 12, tzinfo=UTC), publish.PictureAreas(places={"see": [ring]}))
    assert "  deferred pictures not kept: FileNotFoundError" in capsys.readouterr().out


@pytest.mark.parametrize("at_once", ["1", "4", "not a number"])
def test_club_inputs_that_fail_give_a_problem_for_that_club_only(monkeypatch, at_once):
    """One after another (1), side by side (4, or the default when the setting is not a number):
    a club without weather, one whose inputs are unavailable and one whose inputs break each get
    their reason; the others are built."""
    from types import SimpleNamespace

    from rowfrog import api
    from rowfrog.errors import Unavailable

    def club(i, lake):
        return SimpleNamespace(id=i, lake_id=lake, launch_point=SimpleNamespace(lat=47.9, lon=11.3))

    part = [club("ok-1", "see-a"), club("dry", "see-a"), club("gone", "see-b"), club("broken", "see-b"), club("ok-2", "see-b")]

    async def inputs(c):
        if c.id == "gone":
            raise Unavailable(404, "no such club " + "x" * 200)
        if c.id == "broken":
            raise RuntimeError("bad data")
        return {"club": c.id}, None

    def build(task):
        return [(club_id, {"built": inp["club"]}, None, 0.0, 0.0) for club_id, inp, _ in task]

    monkeypatch.setenv("CLUB_INPUTS_AT_ONCE", at_once)
    monkeypatch.setattr(api, "club_inputs", inputs)
    monkeypatch.setattr(api, "club_forecasts_json", build)
    monkeypatch.setattr(api.prepared, "weather", {c.id: [] for c in part if c.id != "dry"})
    got = {c.id: (body, problem) for c, body, problem in publish.club_forecasts(part, workers=1)}
    assert got == {
        "ok-1": ({"built": "ok-1"}, None),
        "dry": (None, "no forecast loaded"),
        "gone": (None, "HTTP 404 " + ("no such club " + "x" * 200)[:120]),  # the reason is cut at 120 characters
        "broken": (None, "RuntimeError: bad data"),
        "ok-2": ({"built": "ok-2"}, None),
    }
