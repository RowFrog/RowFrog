"""The DWD ladder (decision 0096): hourly club forecasts from ICON-D2-RUC, ICON-D2, ICON-EU and ICON global."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import httpx
import pytest

np = pytest.importorskip("numpy")

from rowfrog.sources import dwd_ladder as dl  # noqa: E402
from rowfrog.sources import dwd_store  # noqa: E402
from rowfrog.sources.open_meteo import ForecastHour  # noqa: E402

NOW = datetime(2026, 12, 5, 10, 20, tzinfo=UTC)


def flat(model: dl.Model, n: int, **over):
    """Values for every kept step: 10 °C, wind from the west 3 m/s, rain 0.5 mm an hour."""
    out = {}
    for var in model.variables:
        out[var] = {}
        for s in dl.steps(model):
            base = {
                "T_2M": 283.15,
                "U_10M": 3.0,
                "V_10M": 0.0,
                "VMAX_10M": 6.0,
                "CLCT": 80.0,
                "CLCL": 50.0,
                "CLCM": 20.0,
                "CLCH": 10.0,
                "TOT_PREC": 0.5 * s,
                "WW": 61.0,
                "RELHUM_2M": 90.0,
                "PMSL": 101300.0,
                "CAPE_ML": 0.0,
                "TD_2M": 281.65,
                # Averages since the run began: 100 W/m² direct and 50 diffuse in every hour.
                "ASWDIR_S": 100.0,
                "ASWDIFD_S": 50.0,
                "VIS": 800.0,
                "RAIN_GSP": 0.5 * s,
                "SNOW_GSP": 0.0,
                "RAIN_CON": 0.0,
                "SNOW_CON": 0.0,
            }[var]
            value = over.get(var, base)
            out[var][s] = np.full(n, value(s) if callable(value) else value, dtype=np.float64)
    return out


class FakeStore:
    def __init__(self, runs: dict[str, datetime], n: int = 2, outside: set[str] = frozenset(), **over):
        self.runs, self.n, self.outside, self.over = runs, n, outside, over
        self.wanted, self.filled = {}, []

    def cells(self, model, lats, lons):
        return np.full(len(lats), -1 if model in self.outside else 0)

    def want(self, model, cells):
        self.wanted[model] = cells

    def newest_complete(self, model, vars, steps):
        return self.runs.get(model)

    def published(self, model, run):
        return None

    def get(self, file, cells):
        return flat(dl.BY_NAME[file.model], len(cells), **self.over.get(file.model, {}))[file.var][file.step]

    def fill(self, files, client, budget_s=None):
        self.filled.append((files.model, files.run))
        self.runs[files.model] = files.run
        return {"requests": len(files.vars) * len(files.steps)}


RUNS = {
    "icon-d2-ruc": datetime(2026, 12, 5, 9, tzinfo=UTC),
    "icon-d2": datetime(2026, 12, 5, 6, tzinfo=UTC),
    "icon-eu": datetime(2026, 12, 5, 0, tzinfo=UTC),
    "icon": datetime(2026, 12, 5, 0, tzinfo=UTC),
}


def test_steps_hourly_then_every_three_hours():
    eu = dl.BY_NAME["icon-eu"]
    assert dl.steps(eu)[:2] == [47, 48] and dl.steps(eu)[-3:] == [114, 117, 120]
    assert 79 not in dl.steps(eu) and 81 in dl.steps(eu)
    assert dl.steps(dl.BY_NAME["icon"])[:2] == [117, 120]
    assert dl.steps(dl.BY_NAME["icon-d2-ruc"]) == list(range(28))


def test_rows_in_open_meteos_meaning():
    model = dl.BY_NAME["icon-d2-ruc"]
    run = RUNS["icon-d2-ruc"]
    part = dl.model_hours(model, run, flat(model, 1))
    row = part.rows[run + timedelta(hours=3)]
    assert row["temperature_2m"][0] == pytest.approx(10.0)
    assert row["wind_speed_10m"][0] == pytest.approx(3.0)
    assert row["wind_direction_10m"][0] == pytest.approx(270.0), "u > 0 blows from the west"
    assert row["precipitation"][0] == pytest.approx(0.5), "the hour before the time stamp"
    assert row["pressure_msl"][0] == pytest.approx(1013.0)
    assert "visibility" not in row, "DWD stopped publishing VIS for ICON-D2-RUC (8 Dec 2026)"
    start = part.rows[run]
    assert start["temperature_2m"][0] == pytest.approx(10.0), "the run's own hour has a row"
    assert "precipitation" not in start, "no rain of the hour before the run"


def test_dew_point_and_sunshine_come_from_dwd():
    """Decision 0129: TD_2M is the model's own dew point; ASWDIR_S + ASWDIFD_S are averages since the run
    began, so the hour between steps k-1 and k gets k x A(k) - (k-1) x A(k-1)."""
    model = dl.BY_NAME["icon-d2-ruc"]
    run = RUNS["icon-d2-ruc"]
    # Averages since the run began for an hourly sunshine of 0, 300, 600, 0 W/m² (direct, diffuse split 2:1).
    hourly = {1: 0.0, 2: 300.0, 3: 600.0, 4: 0.0}
    def average(share):
        def at(s):
            done = sum(hourly.get(h, 0.0) for h in range(1, s + 1))
            return share * done / s if s else 0.0
        return at
    part = dl.model_hours(model, run, flat(model, 1, ASWDIR_S=average(2 / 3), ASWDIFD_S=average(1 / 3)))
    for h, want in hourly.items():
        assert part.rows[run + timedelta(hours=h)]["shortwave_radiation"][0] == pytest.approx(want)
    assert part.rows[run + timedelta(hours=2)]["dew_point_2m"][0] == pytest.approx(8.5)
    assert part.rows[run]["dew_point_2m"][0] == pytest.approx(8.5), "the run's own hour too"
    assert "shortwave_radiation" not in part.rows[run], "no sunshine of the hour before the run"


def test_three_hourly_sunshine_is_the_stretchs_mean():
    model = dl.BY_NAME["icon-eu"]
    run = RUNS["icon-eu"]
    # 240 W/m² on average since the run began at step 78, 260 at step 81: the 3 hours had (260 x 81 - 240 x 78) / 3.
    over = {"ASWDIR_S": lambda s: 240.0 if s <= 78 else 260.0, "ASWDIFD_S": 0.0}
    part = dl.model_hours(model, run, flat(model, 1, **over))
    want = (260.0 * 81 - 240.0 * 78) / 3
    for h in (79, 80, 81):
        assert part.rows[run + timedelta(hours=h)]["shortwave_radiation"][0] == pytest.approx(want)


def test_the_ladder_forecast_uses_dwd_dew_point_and_sun_for_feels_like():
    from rowfrog.sources import open_meteo

    ladder = dl.Ladder([dl.model_hours(dl.BY_NAME["icon-d2-ruc"], RUNS["icon-d2-ruc"], flat(dl.BY_NAME["icon-d2-ruc"], 1))])
    hours, _ = dl.forecasts(ladder, 1, RUNS["icon-d2-ruc"] + timedelta(hours=1), 3)[0]
    h = hours[0]
    assert h.dew_point_c == 8.5, "DWD's TD_2M, not worked out from humidity"
    assert h.shortwave_wm2 == 150.0
    assert h.apparent_temperature_c == open_meteo.apparent_temperature(10.0, 90.0, 3.0, 150.0)


def test_the_current_hour_once_the_new_ruc_run_is_there():
    """From about :40 the newest RUC run is the current hour's; that hour must still have a row,
    without the WW file DWD does not publish at step 0 (5 Dec 2026)."""
    runs = dict(RUNS)
    runs["icon-d2-ruc"] = NOW.replace(minute=0)
    store = FakeStore(runs, **{"icon-d2-ruc": {"VMAX_10M": lambda s: 0.0 if s == 0 else 6.0}})
    store.NOT_PUBLISHED = {("icon-d2-ruc", "WW", 0)}
    real_get = store.get
    store.get = lambda f, c: (
        pytest.fail("asked for WW at step 0") if (f.model, f.var, f.step) == ("icon-d2-ruc", "WW", 0) else real_get(f, c)
    )
    ladder, _ = dl.build(store, [(47.8, 11.3)])
    [(hours, sources)] = dl.forecasts(ladder, 1, NOW.replace(minute=0), 30)
    assert sources[0] == "ICON-D2-RUC" and "" not in sources
    assert hours[0].temperature_c == pytest.approx(10.0)
    assert hours[0].wind_gust_ms == pytest.approx(6.0), "not VMAX_10M's 0 at step 0"
    assert hours[0].precipitation_mm == pytest.approx(0.5), "the hour's rain from the next row (parse)"
    assert hours[0].weather_code == 61, "the falling code of the next row"


def test_three_hourly_steps_are_filled_in():
    model = dl.BY_NAME["icon-eu"]
    run = RUNS["icon-eu"]
    values = flat(model, 1, T_2M=lambda s: 273.15 + s, TOT_PREC=lambda s: 0.0 if s <= 78 else 3.0 * (s - 78) / 3)
    part = dl.model_hours(model, run, values)
    for k in (79, 80, 81):
        row = part.rows[run + timedelta(hours=k)]
        assert row["temperature_2m"][0] == pytest.approx(k), "linear between the steps"
        assert row["precipitation"][0] == pytest.approx(1.0), "the 3 hours' rain spread evenly"
        assert "visibility" not in row


def test_each_hour_from_the_finest_model_that_has_it():
    store = FakeStore(dict(RUNS))
    ladder, _ = dl.build(store, [(47.8, 11.3), (47.9, 11.2)])
    start = NOW.replace(minute=0)
    by_hour = {t: p.model.name if p else None for t, p in ladder.hours(start, 168)}
    assert by_hour[start] == "icon-d2-ruc"
    assert by_hour[RUNS["icon-d2-ruc"] + timedelta(hours=27)] == "icon-d2-ruc"
    assert by_hour[RUNS["icon-d2-ruc"] + timedelta(hours=28)] == "icon-d2"
    assert by_hour[RUNS["icon-d2"] + timedelta(hours=49)] == "icon-eu"
    assert by_hour[RUNS["icon-eu"] + timedelta(hours=121)] == "icon"
    assert all(by_hour.values()), "no gap from now to 168 h"


def test_a_missing_model_leaves_its_hours_empty():
    runs = dict(RUNS)
    del runs["icon-d2-ruc"]
    ladder, _ = dl.build(FakeStore(runs), [(47.8, 11.3)])
    start = NOW.replace(minute=0)
    slots = ladder.hours(start, 30)
    assert slots[0][1] is None, "ICON-D2 starts only at step 27; Open-Meteo fills these (later phase)"
    assert slots[29][1].model.name == "icon-d2"


def test_forecasts_parse_like_open_meteo_and_name_their_model():
    store = FakeStore(dict(RUNS))
    ladder, _ = dl.build(store, [(47.8, 11.3)])
    start = NOW.replace(minute=0)
    [(hours, sources)] = dl.forecasts(ladder, 1, start, 168)
    assert len(hours) == len(sources) == 168
    first = hours[0]
    assert first.time == start and first.temperature_c == pytest.approx(10.0)
    assert first.precipitation_mm == pytest.approx(0.5), "rain under the hour it falls (parse)"
    assert first.dew_point_c is not None and first.apparent_temperature_c is not None
    assert first.visibility_m is None, "no VIS from DWD since 8 Dec 2026"
    assert hours[-1].precipitation_mm is not None, "the last hour keeps its rain"
    assert sources[0] == "ICON-D2-RUC" and sources[-1] == "ICON global"
    assert hours[40].visibility_m is None


def test_points_outside_a_model_get_none():
    store = FakeStore(dict(RUNS), outside={"icon-d2-ruc"})
    ladder, _ = dl.build(store, [(55.0, 30.0)])
    [(hours, _)] = dl.forecasts(ladder, 1, NOW.replace(minute=0), 3)
    assert hours[0].temperature_c is None


def hour(t, temp=10.0, rain=0.0, vis=None):
    return ForecastHour(t, temp, 3.0, 6.0, 270.0, 80.0, 50.0, vis, rain, 0.0, None)


def test_compare_by_lead_band():
    start = NOW.replace(minute=0)
    mine = [[hour(start + timedelta(hours=i), 10.0, 0.5) for i in range(100)]]
    theirs = [[hour(start + timedelta(hours=i), 11.0, 0.0) for i in range(100)]]
    out = dl.compare(mine, theirs, NOW)
    assert out["0-27"]["temperature"] == pytest.approx(1.0)
    assert out["0-27"]["rains_same"] == 0.0
    assert out["78-120"]["hours"] == 21
    assert "120-168" not in out
    assert dl.compare(mine, [None], NOW) == {}


def test_refresh_fills_only_what_is_new():
    store = FakeStore({"icon-d2-ruc": RUNS["icon-d2-ruc"] - timedelta(hours=1)})

    def dwd(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200)

    with httpx.Client(transport=httpx.MockTransport(dwd)) as client:
        lines = dl.refresh(store, client, NOW)
    assert ("icon-d2-ruc", NOW.replace(minute=0)) in store.filled
    assert {m for m, _ in store.filled} == {"icon-d2-ruc", "icon-d2", "icon-eu", "icon"}
    eu_run = next(r for m, r in store.filled if m == "icon-eu")
    assert eu_run.hour in (0, 6, 12, 18)
    assert len(lines) == 4
    store.filled.clear()
    with httpx.Client(transport=httpx.MockTransport(dwd)) as client:
        dl.refresh(store, client, NOW)
    assert store.filled == [], "a kept run is not downloaded again"


def test_nothing_published_says_so():
    store = FakeStore({})
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(404))) as client:
        lines = dl.refresh(store, client, NOW)
    assert store.filled == [] and all("no run within" in line for line in lines)


def test_the_time_budget_stops_further_models():
    store = FakeStore({})
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200))) as client:
        lines = dl.refresh(store, client, NOW, budget_s=0)
    assert store.filled == [] and all("time budget" in line for line in lines)


class StartedRuns:
    """A store where the download job has started some runs: complete[model] is served, begun[model] lists
    the runs with a folder (newest first); fill completes a run unless its model is in `failing`."""

    def __init__(self, complete, begun, failing=()):
        self.complete, self.begun, self.failing = dict(complete), {m: list(r) for m, r in begun.items()}, set(failing)
        self.filled = []

    def newest_complete(self, model, vars, steps):
        return self.complete.get(model)

    def runs(self, model):
        return self.begun.get(model, [])

    def fill(self, files, client, budget_s=None):
        self.filled.append((files.model, files.run, budget_s))
        if files.model not in self.failing:
            self.complete[files.model] = files.run
        return dwd_store.Stats(requests=3)


def test_top_up_fetches_only_what_a_started_run_misses_and_never_a_newer_run():
    ruc, d2 = RUNS["icon-d2-ruc"], RUNS["icon-d2"]
    store = StartedRuns(
        complete={"icon-d2-ruc": ruc - timedelta(hours=1), "icon-d2": d2, "icon-eu": RUNS["icon-eu"]},
        begun={"icon-d2-ruc": [ruc, ruc - timedelta(hours=1)], "icon-d2": [d2], "icon-eu": [RUNS["icon-eu"]]},
        failing={"icon-d2-ruc"},
    )
    with httpx.Client(transport=httpx.MockTransport(lambda r: pytest.fail(f"asked DWD: {r.url}"))) as client:
        lines = dl.top_up(store, client, budget_s=60)
    assert [(m, r) for m, r, _ in store.filled] == [("icon-d2-ruc", ruc)], "only the run the job began"
    assert lines[0].startswith(f"ICON-D2-RUC: {ruc:%d %H} UTC topped up, not complete yet; dwd store:")
    assert lines[1] == f"ICON-D2: {d2:%d %H} UTC kept"
    assert lines[3] == "ICON global: no run kept", "nothing begun, nothing asked"


def test_top_up_keeps_to_its_time_budget():
    ruc = RUNS["icon-d2-ruc"]
    store = StartedRuns(complete={}, begun={"icon-d2-ruc": [ruc]})
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(404))) as client:
        lines = dl.top_up(store, client, budget_s=0)
    assert store.filled == [] and lines[0] == f"ICON-D2-RUC: {ruc:%d %H} UTC not topped up (time budget used)"


def test_publish_tops_up_by_default_and_downloads_in_full_when_set(monkeypatch):
    import sys
    from types import SimpleNamespace

    publish = _publish()
    store = FakeStore(dict(RUNS))
    monkeypatch.setitem(sys.modules, "rowfrog.sources.dwd_store", store)
    import rowfrog.sources as sources

    monkeypatch.setattr(sources, "dwd_store", store, raising=False)
    monkeypatch.setenv("RW_DWD_LADDER", "on")
    called = []
    monkeypatch.setattr(dl, "top_up", lambda store, client: called.append("top-up") or [])
    monkeypatch.setattr(dl, "refresh", lambda store, client, now: called.append("full") or [])
    club = SimpleNamespace(id="mrc", launch_point=SimpleNamespace(lat=47.9, lon=11.3))
    publish.build_ladder([club], NOW)
    monkeypatch.setenv("RW_DWD_PUBLISH_DOWNLOADS", "full")
    publish.build_ladder([club], NOW)
    assert called == ["top-up", "full"]


def _publish():
    import importlib.util
    import sys
    from pathlib import Path

    spec = importlib.util.spec_from_file_location(
        "publish_static_ladder", Path(__file__).resolve().parents[2] / "scripts" / "publish_static.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules["publish_static_ladder"] = module
    spec.loader.exec_module(module)
    return module


def test_the_shadow_step_compares_and_keeps_a_line(monkeypatch, tmp_path, capsys):
    import json
    import sys
    from types import SimpleNamespace

    publish = _publish()
    store = FakeStore(dict(RUNS))
    monkeypatch.setitem(sys.modules, "rowfrog.sources.dwd_store", store)
    import rowfrog.sources as sources

    monkeypatch.setattr(sources, "dwd_store", store, raising=False)
    monkeypatch.setenv("RW_DWD_LADDER", "shadow")
    # Offline and clock-free: asking DWD for its newest runs would make the runs depend on the real time.
    monkeypatch.setattr(dl, "top_up", lambda store, client: ["top-up skipped (test)"])
    club = SimpleNamespace(id="mrc", launch_point=SimpleNamespace(lat=47.9, lon=11.3))
    state = publish.State(None)
    start = NOW.replace(minute=0)
    state.clubs["mrc"] = (NOW, [hour(start + timedelta(hours=i), 9.0, 0.5) for i in range(78)])
    state.outlooks["mrc"] = (NOW, [hour(start + timedelta(hours=i), 9.0, 0.5) for i in range(168)])
    publish.dwd_ladder_shadow(state, tmp_path, [club], {"mrc"}, NOW)
    out = capsys.readouterr().out
    assert "dwd ladder: ICON-D2-RUC" in out and "1 clubs 0-78 h" in out
    row = json.loads((tmp_path / "compare_2026-12.jsonl").read_text())
    assert row["vs open-meteo"]["0-27"]["temperature"] == pytest.approx(1.0)
    assert row["vs outlook"]["120-168"]["hours"] > 0
    assert "none" not in row["coverage"]
    assert state.clubs["mrc"][1][0].temperature_c == 9.0, "the app's forecast is not touched"


def test_switched_off_does_nothing(monkeypatch, tmp_path):
    publish = _publish()
    monkeypatch.setenv("RW_DWD_LADDER", "off")
    publish.dwd_ladder_shadow(publish.State(None), tmp_path, [], set(), NOW)
    assert not list(tmp_path.iterdir())


def test_no_falling_code_in_a_dry_hour():
    model = dl.BY_NAME["icon-d2"]
    run = RUNS["icon-d2"]
    part = dl.model_hours(model, run, flat(model, 1, TOT_PREC=0.0, CLCT=60.0))
    assert part.rows[run + timedelta(hours=30)]["weather_code"][0] == 2, "61 without rain becomes partly cloudy"
    wet = dl.model_hours(model, run, flat(model, 1))
    assert wet.rows[run + timedelta(hours=30)]["weather_code"][0] == 61


def _ladder_weather(publish, point, hours=168, gap_at=None):
    start = NOW.replace(minute=0)
    built = [hour(start + timedelta(hours=i), 7.0, 0.2) for i in range(hours)]
    sources = ["ICON-D2-RUC"] * hours
    if gap_at is not None:
        sources[gap_at] = ""
    return publish.LadderWeather({point: (built, sources)}, RUNS["icon-d2-ruc"], [], "", {}, 1.0)


def test_switched_on_the_clubs_take_the_ladder_and_ask_open_meteo_nothing(monkeypatch):
    from types import SimpleNamespace

    publish = _publish()
    club = SimpleNamespace(id="mrc", launch_point=SimpleNamespace(lat=47.9, lon=11.3))
    monkeypatch.setattr(publish.this_run, "ladder", _ladder_weather(publish, (47.9, 11.3)))
    monkeypatch.setattr(publish, "_batched", lambda *a, **k: pytest.fail("asked Open-Meteo"))
    state = publish.State(None)
    publish.club_weather(state, [club], {"mrc"}, True, NOW)
    loaded, hours = state.clubs["mrc"]
    assert loaded == NOW and len(hours) == publish.FETCH_HOURS and hours[0].temperature_c == 7.0
    assert state.club_runs["mrc"]["model"] == "ICON-D2-RUC"
    assert state.club_runs["mrc"]["started"] == RUNS["icon-d2-ruc"].isoformat()
    assert publish.api.prepared.weather_from_dwd == {"mrc"}, "the credits name DWD itself"


def test_unchanged_ladder_hours_keep_their_time_so_the_weather_state_is_not_rewritten(monkeypatch):
    # 21 Dec 2026: since the ladder went live the weather state file (~6 MB) was written in every run,
    # because every run stamped each club with its own time even when nothing had changed.
    from types import SimpleNamespace

    publish = _publish()
    club = SimpleNamespace(id="mrc", launch_point=SimpleNamespace(lat=47.9, lon=11.3))
    monkeypatch.setattr(publish.this_run, "ladder", _ladder_weather(publish, (47.9, 11.3)))
    monkeypatch.setattr(publish, "_batched", lambda *a, **k: pytest.fail("asked Open-Meteo"))
    state = publish.State(None)
    publish.club_weather(state, [club], {"mrc"}, True, NOW)
    first = (state.clubs["mrc"], dict(state.club_runs["mrc"]))
    later = NOW + timedelta(minutes=30)  # the :30 run: same DWD run, same hours
    publish.club_weather(state, [club], {"mrc"}, True, later)
    assert (state.clubs["mrc"], state.club_runs["mrc"]) == first, "nothing changed, so nothing to write"
    assert publish.this_run.counts.clubs["mrc"] == "fresh", "still served from the ladder"
    ladder = _ladder_weather(publish, (47.9, 11.3))
    ladder = ladder._replace(run=RUNS["icon-d2-ruc"] + timedelta(hours=1))  # the next RUC run, with other values
    ladder.at[(47.9, 11.3)][0][0] = hour(NOW.replace(minute=0), 8.0, 0.2)
    monkeypatch.setattr(publish.this_run, "ladder", ladder)
    publish.club_weather(state, [club], {"mrc"}, True, later)
    assert state.clubs["mrc"][0] == later and state.clubs["mrc"][1][0].temperature_c == 8.0
    assert state.club_runs["mrc"] == {"started": ladder.run.isoformat(), "available": later.isoformat(), "model": "ICON-D2-RUC"}, (
        "a run kept without DWD's time: the build time stands in (transition)")


def test_the_club_run_is_ready_when_dwd_published_it_and_lists_every_model(monkeypatch):
    # Decision 0135: "Data from" is the first model's run start, "ready" when DWD published the run,
    # and the info sheet lists each model's run with the hours it gives.
    from types import SimpleNamespace

    publish = _publish()
    point = (47.9, 11.3)
    club = SimpleNamespace(id="mrc", launch_point=SimpleNamespace(lat=47.9, lon=11.3))
    ladder = _ladder_weather(publish, point)
    sources = ladder.at[point][1]
    sources[27:48] = ["ICON-D2"] * 21
    sources[48:] = ["ICON-EU"] * (len(sources) - 48)
    published = RUNS["icon-d2-ruc"] + timedelta(minutes=47)
    ladder = ladder._replace(runs={"ICON-D2-RUC": (RUNS["icon-d2-ruc"], published), "ICON-D2": (RUNS["icon-d2"], None),
                                   "ICON-EU": (RUNS["icon-eu"], RUNS["icon-eu"] + timedelta(hours=3, minutes=10))})
    monkeypatch.setattr(publish.this_run, "ladder", ladder)
    monkeypatch.setattr(publish, "_batched", lambda *a, **k: pytest.fail("asked Open-Meteo"))
    state = publish.State(None)
    publish.club_weather(state, [club], {"mrc"}, True, NOW)
    assert state.club_runs["mrc"] == {"started": RUNS["icon-d2-ruc"].isoformat(), "available": published.isoformat(), "model": "ICON-D2-RUC"}
    assert publish.ladder_runs(point) == [
        {"model": "ICON-D2-RUC", "started": RUNS["icon-d2-ruc"].isoformat(), "fromHour": 0, "toHour": 27, "available": published.isoformat()},
        {"model": "ICON-D2", "started": RUNS["icon-d2"].isoformat(), "fromHour": 27, "toHour": 48},
        {"model": "ICON-EU", "started": RUNS["icon-eu"].isoformat(), "fromHour": 48, "toHour": 168,
         "available": (RUNS["icon-eu"] + timedelta(hours=3, minutes=10)).isoformat()},
    ], "D2 without a known time has none"
    assert publish.ladder_runs((1.0, 2.0)) == [], "a point without the ladder"


def test_a_gap_in_the_ladder_sends_the_club_to_open_meteo(monkeypatch):
    from types import SimpleNamespace

    publish = _publish()
    club = SimpleNamespace(id="mrc", launch_point=SimpleNamespace(lat=47.9, lon=11.3))
    monkeypatch.setattr(publish.this_run, "ladder", _ladder_weather(publish, (47.9, 11.3), gap_at=5))
    asked = []

    async def batched(points, hourly):
        asked.append(points)
        return [[hour(NOW.replace(minute=0), 3.0)] for _ in points], []

    monkeypatch.setattr(publish, "_batched", batched)
    monkeypatch.setattr(publish.sleet, "in_cold_band", lambda *a: False)
    state = publish.State(None)
    publish.club_weather(state, [club], {"mrc"}, True, NOW)
    assert asked == [[(47.9, 11.3)]]
    assert state.clubs["mrc"][1][0].temperature_c == 3.0
    assert publish.api.prepared.weather_from_dwd == set(), "the credits name Open-Meteo"


def test_switched_on_the_outlook_is_the_ladder_with_uv_and_yesterday_kept(monkeypatch):
    from types import SimpleNamespace

    publish = _publish()
    club = SimpleNamespace(id="mrc", launch_point=SimpleNamespace(lat=47.9, lon=11.3))
    monkeypatch.setattr(publish.this_run, "ladder", _ladder_weather(publish, (47.9, 11.3)))
    start = NOW.replace(minute=0)

    async def uv(client, lat, lon):
        return {start: 1.5}

    monkeypatch.setattr(publish.open_meteo, "fetch_uv", uv)
    monkeypatch.setattr(publish.open_meteo, "fetch_outlook", lambda *a, **k: pytest.fail("full outlook asked"))
    state = publish.State(None)
    yesterday = [hour(start - timedelta(hours=i), 2.0) for i in range(30, 0, -1)]
    state.outlooks["mrc"] = (NOW - timedelta(hours=4), yesterday)
    publish.club_outlooks(state, [club], {"mrc"}, NOW)
    _, hours = state.outlooks["mrc"]
    assert len(hours) == 24 + 168, "the 24 hours before now kept from the last outlook"
    assert hours[24].time == start and hours[24].temperature_c == 7.0 and hours[24].uv_index == 1.5


def test_switched_on_a_short_global_run_ends_the_outlook_early(monkeypatch):
    from types import SimpleNamespace

    publish = _publish()
    club = SimpleNamespace(id="mrc", launch_point=SimpleNamespace(lat=47.9, lon=11.3))
    monkeypatch.setattr(publish.this_run, "ladder", _ladder_weather(publish, (47.9, 11.3), gap_at=166))

    async def uv(client, lat, lon):
        return {}

    monkeypatch.setattr(publish.open_meteo, "fetch_uv", uv)
    monkeypatch.setattr(publish.open_meteo, "fetch_outlook", lambda *a, **k: pytest.fail("Open-Meteo backup asked"))
    state = publish.State(None)
    publish.club_outlooks(state, [club], {"mrc"}, NOW)
    assert len(state.outlooks["mrc"][1]) == 166, "the outlook ends where the ladder ends"


def test_the_ladder_outlook_needs_all_but_the_last_few_hours():
    publish = _publish()
    point = (47.9, 11.3)
    assert len(_ladder_weather(publish, point).outlook(point)) == 168
    assert len(_ladder_weather(publish, point, gap_at=165).outlook(point)) == 165
    assert _ladder_weather(publish, point, gap_at=164).outlook(point) is None
    assert _ladder_weather(publish, point, gap_at=10).outlook(point) is None
    assert _ladder_weather(publish, (1.0, 2.0)).outlook(point) is None


def test_a_short_ladder_outlook_drops_its_last_hour_without_rain():
    """Its last hour's rain would come from the missing hour after it; the symbol would be null."""
    publish = _publish()
    point = (47.9, 11.3)
    weather = _ladder_weather(publish, point, gap_at=166)
    built, sources = weather.at[point]
    built[165] = replace(built[165], precipitation_mm=None, weather_code=None)
    assert len(weather.outlook(point)) == 165
