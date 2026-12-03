"""Visibility from DWD's ICON-D2-RUC files (decision 0087; DWD's new folders since 3 Dec 2026)."""

from datetime import datetime, timedelta, timezone

import httpx
import pytest

np = pytest.importorskip("numpy")

from rowfrog.sources import dwd_visibility as dv  # noqa: E402
from rowfrog.sources.open_meteo import ForecastHour  # noqa: E402

T0 = datetime(2026, 12, 3, 16, tzinfo=timezone.utc)


def grid(lat0=47.0, lon0=10.0, n=60, step=0.02):
    """A small triangle-free stand-in for the native grid: cell centres on a regular lattice."""
    lats, lons = np.meshgrid(lat0 + step * np.arange(n), lon0 + step * np.arange(n), indexing="ij")
    return dv.Grid(lats.ravel(), lons.ravel())


def run(value, hours, g=None, start=T0):
    g = g or grid()
    return dv.Run(dv.MODEL, start, g, {start + timedelta(hours=h): np.full(g.lat.size, value, dtype=np.uint16) for h in hours})


def hour(when, vis=12345.0):
    return ForecastHour(when, 3.0, 2.0, 4.0, 45.0, 100.0, 100.0, vis, 0.0, 0.0, True)


def test_the_nearest_cell_and_no_value_outside():
    g = grid()
    r = run(300, range(3), g)
    cell = g.nearest(47.0 + 10 * 0.02, 10.0 + 20 * 0.02 + 0.009)
    assert (g.lat[cell], g.lon[cell]) == pytest.approx((47.2, 10.4))
    r.steps[T0][cell] = 900
    assert r.at(47.2, 10.409, T0) == 900
    assert r.at(47.5, 10.5, T0 + timedelta(hours=1)) == 300
    assert r.at(47.5, 10.5, T0 + timedelta(hours=5)) is None, "an hour the run does not have"
    assert r.at(46.0, 10.5, T0) is None, "south of every cell"
    r.steps[T0][g.nearest(47.0, 10.0)] = 0
    assert r.at(47.0, 10.0, T0) is None, "0 is the grid's own no value"


def test_nearest_looks_across_bucket_edges():
    g = dv.Grid(np.array([47.049, 47.0, 47.2]), np.array([11.0, 11.0, 11.0]))
    assert g.nearest(47.051, 11.0) == 0, "the nearest cell is in the bucket below"
    assert g.nearest(47.9, 11.0) is None


def test_fill_replaces_open_meteos_visibility_and_keeps_failed_points():
    vis = dv.Visibility([run(250, range(2))])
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


def test_the_new_folder_layout():
    assert dv.url("VIS", T0, 27) == ("https://opendata.dwd.de/weather/nwp/v1/m/icon-d2-ruc/p/VIS/r/2026-12-03T16:00/s/PT027H00M.grib2")


def _dwd(complete: datetime, asked: list):
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        var = path.split("/p/")[1].split("/")[0]
        run_time = datetime.strptime(path.split("/r/")[1][:13], "%Y-%m-%dT%H").replace(tzinfo=timezone.utc)
        step = int(path.split("/s/PT")[1][:3])
        if request.method == "HEAD":
            return httpx.Response(200 if run_time <= complete else 404)
        asked.append((var, run_time, step))
        return httpx.Response(200, content=var.encode())

    return handler


def _decode(monkeypatch, g):
    values = {b"CLAT": g.lat, b"CLON": g.lon, b"VIS": np.full(g.lat.size, 400.0)}
    monkeypatch.setattr(dv, "_values", lambda data: values[data].copy())


def test_newest_complete_run_and_only_the_hours_needed(monkeypatch):
    asked: list = []
    g = grid()
    _decode(monkeypatch, g)
    complete = T0 - timedelta(hours=1)  # the 16 UTC run is not finished at 16:20
    with httpx.Client(transport=httpx.MockTransport(_dwd(complete, asked))) as client:
        assert dv.newest_run(client, T0 + timedelta(minutes=20)) == complete
        vis = dv.load(T0 + timedelta(minutes=20), 66, client)
    assert [r.run for r in vis.runs] == [complete]
    vis_steps = sorted(s for v, _, s in asked if v == "VIS")
    assert vis_steps == list(range(1, dv.HOURS + 1)), "from this hour (16 UTC = step 1) to the run's last"
    assert {v for v, _, _ in asked} == {"VIS", "CLAT", "CLON"}
    assert vis.at(47.05, 10.05, T0) == 400
    assert vis.at(47.05, 10.05, complete + timedelta(hours=dv.HOURS + 1)) is None


def test_an_old_run_is_not_used(monkeypatch):
    asked: list = []
    _decode(monkeypatch, grid())
    frozen = T0 - dv.MAX_AGE - timedelta(hours=1)
    with httpx.Client(transport=httpx.MockTransport(_dwd(frozen, asked))) as client:
        vis = dv.load(T0, 66, client)
    assert vis.runs == [] and vis.describe() == "none"
    assert asked == [], "nothing downloaded"
