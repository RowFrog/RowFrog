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
    # ICON-EU from the hour after ICON-D2's last (03 UTC + 48 h = 51 h after the 00 UTC run) to 66 h from now.
    assert eu_steps[0] == 52 and eu_steps[-1] == 73
    assert vis.at(47.05, 10.05, T0) == 400
    assert vis.at(47.05, 10.05, T0 + timedelta(hours=60)) == 6000
