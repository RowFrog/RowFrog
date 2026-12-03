"""Visibility from DWD's ICON-D2 and ICON-EU files (owner's pick A, 2 Dec 2026)."""

from datetime import datetime, timedelta, timezone

import httpx
import pytest

np = pytest.importorskip("numpy")

from rowfrog.sources import dwd_visibility as dv  # noqa: E402
from rowfrog.sources.open_meteo import ForecastHour  # noqa: E402

T0 = datetime(2026, 12, 3, 6, tzinfo=timezone.utc)


def run(model, start, value, hours, lat0=47.0, lon0=10.0, size=(50, 50)):
    return dv.Run(model, start, lat0, lon0, 0.02, 0.02,
                  {start + timedelta(hours=h): np.full(size, value, dtype=np.uint16) for h in hours})


def hour(when, vis=12345.0):
    return ForecastHour(when, 3.0, 2.0, 4.0, 45.0, 100.0, 100.0, vis, 0.0, 0.0, True)


def test_the_nearest_grid_point_and_no_value_outside():
    r = run("ICON-D2", T0, 300, range(3))
    r.steps[T0][10, 20] = 900
    assert r.at(47.0 + 10 * 0.02, 10.0 + 20 * 0.02 + 0.009, T0) == 900
    assert r.at(47.5, 10.5, T0 + timedelta(hours=1)) == 300
    assert r.at(47.5, 10.5, T0 + timedelta(hours=5)) is None, "an hour the run does not have"
    assert r.at(46.0, 10.5, T0) is None, "south of the grid"
    r.steps[T0][0, 0] = 0
    assert r.at(47.0, 10.0, T0) is None, "0 is the grid's own no value"


def test_icon_d2_first_then_icon_eu():
    d2 = run("ICON-D2", T0, 300, range(49), size=(200, 200))
    eu = run("ICON-EU", T0, 5000, range(79), lat0=43.0, lon0=2.0, size=(700, 900))
    vis = dv.Visibility([d2, eu])
    assert vis.at(47.9, 11.3, T0 + timedelta(hours=10)) == 300
    assert vis.at(47.9, 11.3, T0 + timedelta(hours=60)) == 5000, "after ICON-D2's last hour"
    assert vis.at(55.0, 16.0, T0 + timedelta(hours=10)) == 5000, "outside ICON-D2's area"
    assert vis.at(47.9, 11.3, T0 + timedelta(hours=100)) is None


def test_fill_replaces_open_meteos_visibility_and_keeps_failed_points():
    vis = dv.Visibility([run("ICON-D2", T0, 250, range(2))])
    forecasts = [[hour(T0), hour(T0 + timedelta(hours=1)), hour(T0 + timedelta(hours=2))], None]
    out = dv.fill([(47.5, 10.5), (47.5, 10.5)], forecasts, vis)
    assert [h.visibility_m for h in out[0]] == [250, 250, None], "no stale Open-Meteo value for the third hour"
    assert out[1] is None
    assert [h.visibility_m for h in dv.fill([(47.5, 10.5)], forecasts[:1], None)[0]] == [None] * 3


def test_switched_off_asks_nobody(monkeypatch):
    monkeypatch.setattr(dv, "load", lambda *a, **k: pytest.fail("asked DWD"))
    assert dv.get(T0, 66) is None


def test_metres_are_capped_and_missing_is_zero():
    assert dv._to_metres(np.array([0.3, 80.0, 1e6, np.nan])).tolist() == [1, 80, dv.CAP_M, 0]


def test_newest_complete_runs_and_only_the_hours_needed(monkeypatch):
    asked = []
    complete = {"ICON-D2": T0 - timedelta(hours=3), "ICON-EU": T0 - timedelta(hours=6)}

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        model = "ICON-D2" if "icon-d2" in url else "ICON-EU"
        stamp = url.split("_single-level_")[1][:10]
        run_time = datetime.strptime(stamp, "%Y%m%d%H").replace(tzinfo=timezone.utc)
        if request.method == "HEAD":
            return httpx.Response(200 if run_time <= complete[model] else 404)
        asked.append((model, int(url.split("_single-level_")[1][11:14])))
        return httpx.Response(200, content=model.encode())

    def decode(data):
        size = (10, 10)
        return dv.icon_d2_maps.Grid(47.0, 10.0, 0.02, 0.02, np.full(size, 400.0 if data == b"ICON-D2" else 6000.0))

    monkeypatch.setattr(dv.icon_d2_maps, "_decode", decode)
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        vis = dv.load(T0 + timedelta(minutes=40), 66, client)
    assert [r.run for r in vis.runs] == [complete["ICON-D2"], complete["ICON-EU"]]
    d2_steps = sorted(s for m, s in asked if m == "ICON-D2")
    eu_steps = sorted(s for m, s in asked if m == "ICON-EU")
    assert d2_steps == list(range(49))
    # ICON-EU from the hour after ICON-D2's last (03 UTC + 48 h = 51 h after the 00 UTC run) to its last hourly
    # step (kept for the next runs, whose hours reach further).
    assert eu_steps[0] == 52 and eu_steps[-1] == dv.EU_HOURS
    assert vis.at(47.05, 10.05, T0) == 400
    assert vis.at(47.05, 10.05, T0 + timedelta(hours=60)) == 6000


# ---- kept between runs (3 Dec 2026) ------------------------------------------------------------------


def _dwd(complete, asked):
    """A DWD that has the runs in `complete`; every file's grid holds its step number + 100 (+ 1000 for ICON-EU)."""

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        model = "ICON-D2" if "icon-d2" in url else "ICON-EU"
        stamp = url.split("_single-level_")[1][:10]
        run_time = datetime.strptime(stamp, "%Y%m%d%H").replace(tzinfo=timezone.utc)
        if request.method == "HEAD":
            return httpx.Response(200 if run_time <= complete[model] else 404)
        step = int(url.split("_single-level_")[1][11:14])
        asked.append((model, step))
        return httpx.Response(200, content=f"{model} {run_time:%H} {step}".encode())

    return httpx.MockTransport(handler)


def _decode(data):
    model, run_hour, step = data.decode().split()
    value = 100 + int(step) + int(run_hour) + (1000 if model == "ICON-EU" else 0)
    return dv.icon_d2_maps.Grid(47.0, 10.0, 0.02, 0.02, np.full((200, 200), float(value)))


def _values(vis, points, times):
    return [vis.at(lat, lon, t) for lat, lon in points for t in times]


def test_kept_runs_give_the_same_values_without_downloads(monkeypatch, tmp_path):
    monkeypatch.setattr(dv.icon_d2_maps, "_decode", _decode)
    complete = {"ICON-D2": T0 - timedelta(hours=3), "ICON-EU": T0 - timedelta(hours=6)}
    points = [(47.5, 10.5), (48.0, 11.2)]
    times = [T0 + timedelta(hours=h) for h in (0, 10, 47, 55, 70)]
    now = T0 + timedelta(minutes=40)
    asked = []
    with httpx.Client(transport=_dwd(complete, asked)) as client:
        fresh = dv.load(now, 66, client)
        expected = _values(fresh, points, times)
        assert all(v is not None for v in expected)
        dv.write_kept(tmp_path / "vis.pkl.gz", fresh.to_keep())
        asked.clear()
        kept = dv.load(now + timedelta(minutes=30), 66, client, dv.read_kept(tmp_path / "vis.pkl.gz"))
    assert asked == [], "nothing downloaded while no newer run is out"
    assert all(isinstance(r, dv.Kept) for r in kept.runs)
    assert _values(kept, points, times) == expected
    assert kept.to_keep() is None, "nothing new to write"


def test_a_newer_run_is_loaded_and_the_kept_points_stay_kept(monkeypatch, tmp_path):
    monkeypatch.setattr(dv.icon_d2_maps, "_decode", _decode)
    complete = {"ICON-D2": T0 - timedelta(hours=3), "ICON-EU": T0 - timedelta(hours=6)}
    asked = []
    path = tmp_path / "vis.pkl.gz"
    with httpx.Client(transport=_dwd(complete, asked)) as client:
        first = dv.load(T0 + timedelta(minutes=40), 66, client)
        first.at(47.5, 10.5, T0)  # an all-clubs run read this point
        dv.write_kept(path, first.to_keep())
        complete["ICON-D2"] = T0  # three hours later: a newer ICON-D2 run, the same ICON-EU run
        asked.clear()
        later = dv.load(T0 + timedelta(hours=3, minutes=40), 66, client, dv.read_kept(path))
        assert sorted({m for m, _ in asked}) == ["ICON-D2"], "ICON-EU still has every hour needed"
        later.at(48.0, 11.2, T0 + timedelta(hours=5))  # a small run reads another point only
        dv.write_kept(path, later.to_keep())
        asked.clear()
        again = dv.load(T0 + timedelta(hours=4, minutes=10), 66, client, dv.read_kept(path))
    assert asked == []
    d2 = next(r for r in again.runs if r.model == "ICON-D2")
    assert d2.run == T0
    assert set(d2.cells) == {d2_cell(d2, 47.5, 10.5), d2_cell(d2, 48.0, 11.2)}, "earlier points kept on"
    assert again.at(47.5, 10.5, T0 + timedelta(hours=5)) == 100 + 5 + 6, "the 06 UTC run's value (step 5)"


def d2_cell(run, lat, lon):
    return round((lat - run.lat0) / run.dlat), round((lon - run.lon0) / run.dlon)


def test_a_point_not_kept_loads_the_run_again(monkeypatch, tmp_path):
    monkeypatch.setattr(dv.icon_d2_maps, "_decode", _decode)
    complete = {"ICON-D2": T0 - timedelta(hours=3), "ICON-EU": T0 - timedelta(hours=6)}
    asked = []
    path = tmp_path / "vis.pkl.gz"
    with httpx.Client(transport=_dwd(complete, asked)) as client:
        first = dv.load(T0 + timedelta(minutes=40), 66, client)
        first.at(47.5, 10.5, T0)
        dv.write_kept(path, first.to_keep())
        asked.clear()
        kept = dv.load(T0 + timedelta(minutes=70), 66, client, dv.read_kept(path))
    assert asked == []

    def reload_on_mock(model):
        run, steps, url, crop = plans[model]
        with httpx.Client(transport=_dwd(complete, asked)) as again:
            return dv._load(again, model, run, steps, url, crop)

    plans = {"ICON-D2": (T0 - timedelta(hours=3), list(range(49)), dv._d2_url, None)}
    kept.reload = reload_on_mock
    assert kept.at(48.3, 11.9, T0 + timedelta(hours=2)) == 100 + 5 + 3, "a new club's point: the 03 UTC run's step 5"
    assert sorted({m for m, _ in asked}) == ["ICON-D2"]
    runs = kept.to_keep()
    d2 = next(r for r in runs if r.model == "ICON-D2")
    assert d2_cell(d2, 47.5, 10.5) in d2.cells and d2_cell(d2, 48.3, 11.9) in d2.cells


def test_an_unreadable_kept_file_means_a_fresh_load(tmp_path):
    bad = tmp_path / "vis.pkl.gz"
    bad.write_bytes(b"not gzip")
    assert dv.read_kept(bad) == {}
    assert dv.read_kept(tmp_path / "missing.pkl.gz") == {}
    assert dv.read_kept(None) == {}


def test_helpers_decode_the_same_as_one_process(monkeypatch):
    eccodes = pytest.importorskip("eccodes")
    import bz2

    files = []
    for k in range(3):
        gid = eccodes.codes_grib_new_from_samples("regular_ll_sfc_grib2")
        try:
            eccodes.codes_set(gid, "Ni", 20)
            eccodes.codes_set(gid, "Nj", 10)
            eccodes.codes_set(gid, "latitudeOfFirstGridPointInDegrees", 49.0)
            eccodes.codes_set(gid, "latitudeOfLastGridPointInDegrees", 47.2)
            eccodes.codes_set(gid, "longitudeOfFirstGridPointInDegrees", 9.0)
            eccodes.codes_set(gid, "longitudeOfLastGridPointInDegrees", 12.8)
            eccodes.codes_set(gid, "iDirectionIncrementInDegrees", 0.2)
            eccodes.codes_set(gid, "jDirectionIncrementInDegrees", 0.2)
            eccodes.codes_set_values(gid, np.arange(200, dtype=float) * 37.5 + k * 1000)
            files.append(bz2.compress(eccodes.codes_get_message(gid)))
        finally:
            eccodes.codes_release(gid)
    jobs = [(f, None) for f in files] + [(files[0], (47.5, 48.5, 9.5, 11.0))]
    monkeypatch.setenv("VIS_WORKERS", "1")
    here = dv._decode_all(jobs)
    monkeypatch.setenv("VIS_WORKERS", "2")
    helpers = dv._decode_all(jobs)
    assert len(here) == len(helpers) == 4
    for a, b in zip(here, helpers):
        assert a[:4] == b[:4]
        assert np.array_equal(a[4], b[4])
    assert here[3][4].shape != here[0][4].shape, "the crop cut"
