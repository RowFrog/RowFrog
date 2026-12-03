"""DWD's native-grid files: the nearest cell to a point (icon_native)."""

import pytest

np = pytest.importorskip("numpy")

from rowfrog.sources import icon_native  # noqa: E402


def test_nearest_many_matches_a_search_of_every_cell():
    rng = np.random.default_rng(3)
    lat = rng.uniform(46.0, 49.0, 20000)
    lon = rng.uniform(9.0, 13.0, 20000)
    grid = icon_native.Grid(lat, lon)
    qlat = rng.uniform(46.2, 48.8, 300)
    qlon = rng.uniform(9.2, 12.8, 300)
    found = grid.nearest_many(qlat, qlon)
    for a, b, cell in zip(qlat, qlon, found):
        d = (lat - a) ** 2 + ((lon - b) * np.cos(np.radians(a))) ** 2
        assert cell == int(np.argmin(d))


def test_far_from_every_cell_is_outside():
    grid = icon_native.Grid(np.array([47.0, 47.02]), np.array([11.0, 11.0]))
    assert grid.nearest_many(np.array([[47.01, 40.0]]), np.array([[11.0, 11.0]])).tolist() == [[0, -1]]
    assert grid.nearest(47.019, 11.0) == 1 and grid.nearest(52.0, 11.0) is None


def test_the_new_folder_layout():
    from datetime import datetime, timezone

    run = datetime(2026, 12, 3, 15, tzinfo=timezone.utc)
    assert icon_native.url("icon-d2", "T_2M", run, 48) == (
        "https://opendata.dwd.de/weather/nwp/v1/m/icon-d2/p/T_2M/r/2026-12-03T15:00/s/PT048H00M.grib2"
    )
