"""The weather maps end to end: DWD's ICON-D2 files (saved replies made with
eccodes, served by a fake DWD in DWD's new folder layout) read, cut into tiles
and written as the app reads them. The fake model's cells lie on a lattice; the
code only reads their values and the CLAT/CLON centres, as on the native grid."""

import json
import zlib
from datetime import UTC, datetime

import httpx
import pytest

np = pytest.importorskip("numpy")
eccodes = pytest.importorskip("eccodes")

from rowfrog.sources import icon_d2_maps as maps  # noqa: E402

CLUB = (47.9, 11.3)  # Starnberger See
# Cells every 0.05° from 8 to 15 °E and 45 to 55 °N, north row first.
NI, NJ = 141, 201
MISSING = 9999.0


def grib(value, missing_corner: bool = False) -> bytes:
    gid = eccodes.codes_grib_new_from_samples("regular_ll_sfc_grib2")
    try:
        for key, v in [("Ni", NI), ("Nj", NJ), ("latitudeOfFirstGridPointInDegrees", 55.0),
                       ("latitudeOfLastGridPointInDegrees", 45.0), ("longitudeOfFirstGridPointInDegrees", 8.0),
                       ("longitudeOfLastGridPointInDegrees", 15.0), ("iDirectionIncrementInDegrees", 0.05),
                       ("jDirectionIncrementInDegrees", 0.05)]:
            eccodes.codes_set(gid, key, v)
        eccodes.codes_set(gid, "bitmapPresent", 1)
        eccodes.codes_set(gid, "missingValue", MISSING)
        values = np.full(NI * NJ, value) if np.isscalar(value) else value
        if missing_corner:
            values[0] = MISSING  # the north-west corner
        eccodes.codes_set_values(gid, values)
        return eccodes.codes_get_message(gid)
    finally:
        eccodes.codes_release(gid)


LATS, LONS = np.meshgrid(55.0 - 0.05 * np.arange(NJ), 8.0 + 0.05 * np.arange(NI), indexing="ij")

# Each variable's value: 16 °C, wind from the north-east at 5 m/s, gusts 8 m/s,
# 80 % humidity, 1013 hPa, 30 km visibility and 0.5 mm of rain an hour.
VALUES = {"T_2M": 289.15, "U_10M": -3.0, "V_10M": -4.0, "VMAX_10M": 8.0, "RELHUM_2M": 80.0,
          "PMSL": 101_300.0, "VIS": 30_000.0}


# The steps the tests build: hourly steps, the switch to 3-hourly steps and a 3-hourly one. All of
# STEPS (41) made each build take about a second; test_the_newest_complete_run_is_read_and_written_per_tile
# still builds them all.
ALL_STEPS = maps.STEPS
FEW_STEPS = [0, 1, 2, 24, 27, 30]


@pytest.fixture
def dwd(monkeypatch):
    """A fake opendata.dwd.de: the 12 UTC run is not complete yet, the 09 UTC run is. Maps are built for
    FEW_STEPS only."""
    monkeypatch.setattr(maps, "STEPS", FEW_STEPS)
    cache: dict[tuple[str, int], bytes] = {}
    asked = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append((request.method, request.url.path))
        path = request.url.path
        model, var = path.split("/m/")[1].split("/")[0], path.split("/p/")[1].split("/")[0]
        stamp, step = path.split("/r/")[1][:13], int(path.split("/s/PT")[1][:3])
        if stamp.endswith("T12"):
            return httpx.Response(404)
        if (var == "VIS") != (model == "icon-d2-ruc"):
            return httpx.Response(404)  # ICON-D2 has no visibility in the new folders
        if request.method == "HEAD":
            return httpx.Response(200)
        if (var, step) not in cache:
            if var in ("CLAT", "CLON"):
                value = (LATS if var == "CLAT" else LONS).ravel().copy()
            else:
                value = step * 0.5 if var == "TOT_PREC" else VALUES[var]
            cache[(var, step)] = grib(value, missing_corner=var == "T_2M")
        return httpx.Response(200, content=cache[(var, step)])

    real = httpx.Client
    monkeypatch.setattr(maps.httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(answer), **kw))
    return asked


def layers(path, name):
    raw = zlib.decompress(path.read_bytes(), -15)
    return np.frombuffer(raw, dtype=np.uint8).reshape(len(maps.STEPS), maps.ROWS, maps.COLS) if name != "windDirection" else raw


def test_the_newest_complete_run_is_read_and_written_per_tile(tmp_path, dwd, monkeypatch):
    monkeypatch.setattr(maps, "STEPS", ALL_STEPS)
    now = datetime(2026, 11, 3, 13, 5, tzinfo=UTC)
    run = maps.build(tmp_path, [CLUB], now)
    assert run == datetime(2026, 11, 3, 9, tzinfo=UTC)
    # The 12 UTC run was asked for and passed over; every value of every step came from the 09 UTC run.
    assert any("2026-11-03T12" in path for _, path in dwd)
    gets = [path for method, path in dwd if method == "GET"]
    assert len(gets) == len(maps.SOURCES) * len(maps.STEPS) + 2, "values, CLAT/CLON"
    assert all("2026-11-03T09" in path for path in gets)
    assert not [path for path in gets if "/VIS/" in path or "/icon-d2-ruc/" in path], "DWD has no visibility since 30 Nov 2026"

    index = json.loads((tmp_path / "maps" / "index").read_text())
    assert index["run"] == "2026-11-03T09:00:00Z"
    assert index["hours"][0] == "2026-11-03T09:00:00Z" and index["hours"][-1] == "2026-11-05T09:00:00Z"
    assert len(index["hours"]) == len(maps.STEPS)
    assert {t["id"] for t in index["tiles"]} == {t.id for t in maps.tiles_around([CLUB])}
    assert index["values"]["temperature"] == {"offset": -40, "scale": 0.4, "unit": "°C"}
    # Each run's files in a folder of their own, named in the index (stale copies audit #6).
    assert index["folder"] == "2026110309"
    assert {p.name for p in (tmp_path / "maps" / "2026110309").iterdir()} == {t["id"] for t in index["tiles"]}


def test_map_files_unpack_to_the_same_bytes_as_at_level_9(tmp_path, dwd):
    """Level 6 (PACK_LEVEL) only changes how hard zlib tries; the app reads the same values."""
    assert maps.PACK_LEVEL == 6
    maps.build(tmp_path, [CLUB], datetime(2026, 11, 3, 13, 5, tzinfo=UTC))
    files = sorted((tmp_path / "maps").glob("*/*/*"))
    assert files
    for path in files:
        raw = zlib.decompress(path.read_bytes(), -15)
        packer = zlib.compressobj(9, zlib.DEFLATED, -15)
        assert zlib.decompress(packer.compress(raw) + packer.flush(), -15) == raw
        packer = zlib.compressobj(maps.PACK_LEVEL, zlib.DEFLATED, -15)
        assert path.read_bytes() == packer.compress(raw) + packer.flush()


def test_the_values_at_the_club_decode_to_the_models_numbers(tmp_path, dwd):
    maps.build(tmp_path, [CLUB], datetime(2026, 11, 3, 13, 5, tzinfo=UTC))
    tile = maps.tile_for(*CLUB)
    folder = tmp_path / "maps" / "2026110309" / tile.id
    row, col = maps.ROWS // 2, maps.COLS // 2  # the tile's middle, inside the fake grid
    expected = {"temperature": 140, "wind": 25, "gust": 40, "humidity": 160, "pressure": 146, "visibility": 254, "rain": 5}
    for name, byte in expected.items():
        data = layers(folder / name, name)
        assert data[1, row, col] == byte, name
    # The first hour has no gusts of its own (they are the past hour's) and no rain yet.
    assert layers(folder / "gust", "gust")[0, row, col] == 25
    assert layers(folder / "rain", "rain")[0, row, col] == 0
    # Every 3 hours later on: 1.5 mm in 3 hours is still 0.5 mm an hour.
    assert layers(folder / "rain", "rain")[-1, row, col] == 5
    # Feels like from the same formula as the forecasts.
    feels = maps.feels_like(np.array(16.0), np.array(80.0), np.array(5.0))
    assert layers(folder / "feelsLike", "feelsLike")[1, row, col] == round((float(feels) + 40) / 0.4)


def test_wind_direction_is_kept_only_where_the_app_draws_an_arrow(tmp_path, dwd):
    maps.build(tmp_path, [CLUB], datetime(2026, 11, 3, 13, 5, tzinfo=UTC))
    raw = layers(tmp_path / "maps" / "2026110309" / maps.tile_for(*CLUB).id / "windDirection", "windDirection")
    per_step = len(range(maps.ARROW_STEP // 2, maps.ROWS, maps.ARROW_STEP)) * len(range(maps.ARROW_STEP // 2, maps.COLS, maps.ARROW_STEP))
    assert len(raw) == per_step * len(maps.STEPS)
    # From the north-east: 36.9° clockwise from north, in steps of 1.5°.
    assert raw[per_step // 2] == 25


def test_outside_the_model_stays_missing(tmp_path, dwd):
    maps.build(tmp_path, [CLUB], datetime(2026, 11, 3, 13, 5, tzinfo=UTC))
    # The tile to the west reaches past 8 °E, where the fake grid ends.
    west = maps.tile_for(CLUB[0], CLUB[1] - maps.STEP_LON)
    assert west.west < 8.0
    data = layers(tmp_path / "maps" / "2026110309" / west.id / "temperature", "temperature")
    assert data[0, maps.ROWS // 2, 0] == maps.MISSING
    assert data[0, maps.ROWS // 2, -1] == 140


def test_nothing_is_written_when_no_newer_run_is_there(tmp_path, dwd):
    now = datetime(2026, 11, 3, 13, 5, tzinfo=UTC)
    assert maps.build(tmp_path, [CLUB], now, last_run=datetime(2026, 11, 3, 9, tzinfo=UTC)) is None
    assert not (tmp_path / "maps").exists()
    assert not [path for method, path in dwd if method == "GET"]


def test_a_url_names_the_run_step_and_value():
    run = datetime(2026, 11, 3, 9, tzinfo=UTC)
    assert maps._url(run, "t_2m", 7) == "https://opendata.dwd.de/weather/nwp/v1/m/icon-d2/p/T_2M/r/2026-11-03T09:00/s/PT007H00M.grib2"


def test_visibility_is_estimated_from_humidity_for_all_hours(tmp_path, dwd, monkeypatch):
    monkeypatch.setitem(VALUES, "RELHUM_2M", 99.0)
    maps.build(tmp_path, [CLUB], datetime(2026, 11, 3, 13, 5, tzinfo=UTC))
    data = layers(tmp_path / "maps" / "2026110309" / maps.tile_for(*CLUB).id / "visibility", "visibility")
    row, col = maps.ROWS // 2, maps.COLS // 2
    assert list(data[:, row, col]) == [21] * len(maps.STEPS), "99 % humidity = 2.06 km (0.1 km steps), every hour"


def test_map_visibility_uses_the_club_formula():
    from rowfrog.sources import fog_blend

    for rh in (30.0, 80.0, 95.0, 99.0, 100.0):
        assert maps.visibility_from_humidity(np.array([rh]))[0] == pytest.approx(fog_blend.from_humidity(rh))
    assert np.isnan(maps.visibility_from_humidity(np.array([np.nan]))[0])


def test_a_download_is_tried_three_times():
    calls = []

    def flaky(request):
        calls.append(request.url)
        return httpx.Response(503) if len(calls) < 3 else httpx.Response(200, content=b"ok")

    with httpx.Client(transport=httpx.MockTransport(flaky)) as client:
        assert maps._fetch(client, "https://example.org/x") == b"ok"
    calls.clear()
    with (httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(503))) as client,
          pytest.raises(httpx.HTTPError)):
        maps._fetch(client, "https://example.org/x")


def test_steps_decoded_on_several_processes_write_the_same_files(tmp_path, dwd, monkeypatch):
    # Pi speed-up, Nov 2026: each step is decoded in a worker process; the files must not change.
    now = datetime(2026, 11, 3, 13, 5, tzinfo=UTC)

    def files(folder):
        return {p.relative_to(folder): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}

    monkeypatch.setattr(maps, "MAP_POOL_FROM", 2)  # the test run has fewer steps than the Pi's
    monkeypatch.setenv("MAP_WORKERS", "1")
    maps.build(tmp_path / "one", [CLUB], now)
    monkeypatch.setenv("MAP_WORKERS", "2")
    maps.build(tmp_path / "two", [CLUB], now)
    assert files(tmp_path / "one") and files(tmp_path / "one") == files(tmp_path / "two")

    class BrokenPool:  # the worker processes cannot start: decoded here, as before
        def __init__(self, *args, **kwargs):
            raise OSError("no workers")

    import concurrent.futures

    monkeypatch.setattr(concurrent.futures, "ProcessPoolExecutor", BrokenPool)
    maps.build(tmp_path / "broken", [CLUB], now)
    assert files(tmp_path / "broken") == files(tmp_path / "one")


def test_a_few_steps_are_decoded_without_helper_processes(monkeypatch):
    # Decision 0099: below MAP_POOL_FROM steps one process is faster than starting helpers.
    import concurrent.futures

    class NoPool:
        def __init__(self, *args, **kwargs):
            raise AssertionError("no helper processes for a few steps")

    monkeypatch.setattr(concurrent.futures, "ProcessPoolExecutor", NoPool)
    monkeypatch.setenv("MAP_WORKERS", "4")
    monkeypatch.setattr(maps, "_step_cuts", lambda job: {"step": job})
    assert maps._cuts_of_steps(list(range(maps.MAP_POOL_FROM - 1))) == [{"step": n} for n in range(maps.MAP_POOL_FROM - 1)]


def test_each_part_of_the_map_step_is_measured(tmp_path, dwd, capsys, monkeypatch):
    # Owner, 9 Dec 2026: the map step's parts are logged and go to the timing file before any of
    # them moves off the main thread.
    from rowfrog import timing

    monkeypatch.setattr(timing, "TIMING", None)
    values = {}
    monkeypatch.setattr(timing, "value", lambda name, number: values.__setitem__(name, number))
    maps.build(tmp_path, [CLUB], datetime(2026, 11, 3, 13, 5, tzinfo=UTC))
    line = [x for x in capsys.readouterr().out.splitlines() if x.startswith("  maps parts: ")]
    assert len(line) == 1
    assert [p.split(" ")[0] for p in line[0][len("  maps parts: "):].split(", ")] == [
        "download", "grid", "tile", "decode", "combine", "pack"]
    for part in maps.PARTS:
        col = part.replace(" ", "_")
        assert values[f"maps_{col}_s"] >= 0 and values[f"maps_{col}_cpu_s"] >= 0


def test_a_run_without_maps_still_has_the_parts_columns(monkeypatch):
    from rowfrog import timing

    monkeypatch.setattr(timing, "TIMING", timing.Timing.__new__(timing.Timing))
    timing.TIMING.values = {"maps_decode_s": 12.0}
    maps.to_timing()
    assert timing.TIMING.values["maps_decode_s"] == 12.0
    assert {f"maps_{p.replace(' ', '_')}_{k}" for p in maps.PARTS for k in ("s", "cpu_s")} <= set(timing.TIMING.values)


def test_the_run_before_stays_and_older_runs_and_the_old_layout_go(tmp_path):
    # Stale copies audit #6 (12 Dec 2026): a phone holding the last index reads the last run's
    # folder for a while, so it stays one run longer; older ones and the tile folders of the
    # layout before run folders go (the publisher's deleted_files.txt names their files).
    root = tmp_path / "maps"
    for name in ("2026121203/t1/wind", "2026121206/t1/wind", "2026121209/t1/wind", "t1/wind"):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(b"x")
    (root / "index").write_text("{}")
    assert maps.drop_old_runs(root) == ["2026121203", "t1"]
    assert sorted(p.name for p in root.iterdir()) == ["2026121206", "2026121209", "index"]
    assert maps.run_folder(datetime(2026, 12, 12, 9, tzinfo=UTC)) == "2026121209"


def test_map_files_packed_side_by_side_are_the_same_as_one_after_another(tmp_path, dwd, monkeypatch):
    """Decision 0123: the files are packed on one thread per core; the bytes do not depend on it."""
    when = datetime(2026, 11, 3, 13, 5, tzinfo=UTC)
    monkeypatch.setattr(maps, "pack_threads", lambda: 1)
    maps.build(tmp_path / "one", [CLUB], when)
    monkeypatch.setattr(maps, "pack_threads", lambda: 4)
    maps.build(tmp_path / "four", [CLUB], when)
    one = sorted(p.relative_to(tmp_path / "one") for p in (tmp_path / "one" / "maps").rglob("*") if p.is_file())
    four = sorted(p.relative_to(tmp_path / "four") for p in (tmp_path / "four" / "maps").rglob("*") if p.is_file())
    assert one == four and len(one) > len(maps.VALUES)
    for rel in one:
        assert (tmp_path / "one" / rel).read_bytes() == (tmp_path / "four" / rel).read_bytes(), rel


def test_pack_threads_is_one_per_usable_core(monkeypatch):
    monkeypatch.setattr(maps.os, "process_cpu_count", lambda: 4)
    assert maps.pack_threads() == 4
    monkeypatch.setattr(maps.os, "process_cpu_count", lambda: None)
    assert maps.pack_threads() == 1


# Kept tile cells (decision 0124).


def lattice_grid(shift: float = 0.0):
    return maps.icon_native.Grid(LATS.ravel() + shift, LONS.ravel())


def test_tile_cells_are_kept_and_used_while_grid_tile_and_code_are_the_same(tmp_path, monkeypatch):
    monkeypatch.setattr(maps, "CELLS_DIR", tmp_path)
    grid, tiles = lattice_grid(), maps.tiles_around([CLUB])
    first, line = maps.cells_of_tiles(grid, tiles)
    assert line == f"  maps tile cells: 0 kept, {len(tiles)} worked out ({len(tiles)} new)"
    written = []
    monkeypatch.setattr(maps, "_keep_cells", lambda tile, key, cells: written.append(tile.id))
    again, line = maps.cells_of_tiles(lattice_grid(), tiles)
    assert line == f"  maps tile cells: {len(tiles)} kept, 0 worked out"
    assert not written, "nothing worked out or written again"
    for tile in tiles:
        assert np.array_equal(again[tile.id], first[tile.id])
        assert np.array_equal(again[tile.id], maps.tile_cells(grid, tile))


def test_a_change_in_the_code_that_finds_the_cells_works_them_out_again(tmp_path, monkeypatch):
    monkeypatch.setattr(maps, "CELLS_DIR", tmp_path)
    grid, tiles = lattice_grid(), [maps.tile_for(*CLUB)]
    maps.cells_of_tiles(grid, tiles)
    real = maps.tile_cells
    monkeypatch.setattr(maps, "tile_cells", lambda g, t: real(g, t))  # other source code
    assert maps.cells_of_tiles(grid, tiles)[1] == "  maps tile cells: 0 kept, 1 worked out (1 changed)"


def test_a_changed_grid_works_every_tile_out_again(tmp_path, monkeypatch):
    monkeypatch.setattr(maps, "CELLS_DIR", tmp_path)
    tiles = maps.tiles_around([CLUB])
    maps.cells_of_tiles(lattice_grid(), tiles)
    moved = lattice_grid(shift=0.01)
    cells, line = maps.cells_of_tiles(moved, tiles)
    assert line == f"  maps tile cells: 0 kept, {len(tiles)} worked out ({len(tiles)} changed)"
    for tile in tiles:
        assert np.array_equal(cells[tile.id], maps.tile_cells(moved, tile))


def test_a_new_tile_is_worked_out_and_the_others_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(maps, "CELLS_DIR", tmp_path)
    grid = lattice_grid()
    maps.cells_of_tiles(grid, [maps.tile_for(*CLUB)])
    _, line = maps.cells_of_tiles(grid, [maps.tile_for(*CLUB), maps.tile_for(52.5, 13.3)])
    assert line == "  maps tile cells: 1 kept, 1 worked out (1 new)"


def test_damaged_unreadable_or_wrong_kept_cells_are_noticed_and_worked_out_again(tmp_path, monkeypatch):
    monkeypatch.setattr(maps, "CELLS_DIR", tmp_path)
    grid, tile = lattice_grid(), maps.tile_for(*CLUB)
    right = maps.tile_cells(grid, tile)
    key = maps.tile_key(maps.cells_fingerprint(grid), tile)
    path = tmp_path / f"{tile.id}.npz"
    cases = {
        "unreadable": lambda: path.write_bytes(b"not a numpy file"),
        "damaged": lambda: np.savez(path, key=np.array(key), cells=right[:10]),
        "failed check": lambda: np.savez(path, key=np.array(key), cells=np.roll(right, 1, axis=1)),
    }
    for reason, spoil in cases.items():
        spoil()
        cells, line = maps.cells_of_tiles(grid, [tile])
        assert line == f"  maps tile cells: 0 kept, 1 worked out (1 {reason})", reason
        assert np.array_equal(cells[tile.id], right)
        # Worked out again, the file is right once more.
        assert maps.cells_of_tiles(grid, [tile])[1] == "  maps tile cells: 1 kept, 0 worked out"


def test_cells_out_of_the_grid_count_as_damaged(tmp_path, monkeypatch):
    monkeypatch.setattr(maps, "CELLS_DIR", tmp_path)
    grid, tile = lattice_grid(), maps.tile_for(*CLUB)
    cells = maps.tile_cells(grid, tile)
    cells[5, 5] = grid.size
    np.savez(tmp_path / f"{tile.id}.npz", key=np.array(maps.tile_key(maps.cells_fingerprint(grid), tile)), cells=cells)
    assert maps.cells_of_tiles(grid, [tile])[1] == "  maps tile cells: 0 kept, 1 worked out (1 damaged)"


def test_without_a_cells_folder_nothing_is_kept_or_logged(tmp_path, monkeypatch):
    monkeypatch.setattr(maps, "CELLS_DIR", None)
    grid, tile = lattice_grid(), maps.tile_for(*CLUB)
    cells, line = maps.cells_of_tiles(grid, [tile])
    assert line == "" and np.array_equal(cells[tile.id], maps.tile_cells(grid, tile))


def test_maps_with_kept_cells_are_the_same_files(tmp_path, dwd, monkeypatch):
    when = datetime(2026, 11, 3, 13, 5, tzinfo=UTC)
    monkeypatch.setattr(maps, "CELLS_DIR", None)
    maps.build(tmp_path / "plain", [CLUB], when)
    monkeypatch.setattr(maps, "CELLS_DIR", tmp_path / "cells")
    maps.build(tmp_path / "first", [CLUB], when)
    maps.build(tmp_path / "kept", [CLUB], when)
    files = sorted(p.relative_to(tmp_path / "plain") for p in (tmp_path / "plain" / "maps").rglob("*") if p.is_file())
    assert files
    for rel in files:
        plain = (tmp_path / "plain" / rel).read_bytes()
        assert (tmp_path / "first" / rel).read_bytes() == plain, rel
        assert (tmp_path / "kept" / rel).read_bytes() == plain, rel


def test_the_checked_pixels_move_on_so_every_pixel_is_checked_within_a_few_days():
    pixels = maps.ROWS * maps.COLS
    turns = -(-pixels // maps.CHECK_PIXELS)
    assert turns * 3 <= 72, "every pixel within 3 days of 3-hourly maps runs"
    seen = np.zeros(pixels, dtype=bool)
    for turn in range(turns):
        checked = maps.check_pixels(turn)
        assert len(checked) <= maps.CHECK_PIXELS + 5
        assert {0, maps.COLS - 1, pixels - 1} <= set(checked.tolist()), "corners every run"
        seen[checked] = True
    assert seen.all()
    assert np.array_equal(maps.check_pixels(turns), maps.check_pixels(0)), "then round again"


def test_a_wrong_pixel_is_found_on_the_turn_that_checks_it(tmp_path, monkeypatch):
    monkeypatch.setattr(maps, "CELLS_DIR", tmp_path)
    grid, tile = lattice_grid(), maps.tile_for(*CLUB)
    cells = maps.tile_cells(grid, tile)
    key = maps.tile_key(maps.cells_fingerprint(grid), tile)
    pixel = int(np.setdiff1d(maps.check_pixels(1), maps.check_pixels(0))[0])
    row, col = divmod(pixel, maps.COLS)
    cells[row, col] = (cells[row, col] + 1) % grid.size
    np.savez(tmp_path / f"{tile.id}.npz", key=np.array(key), cells=cells)
    assert maps.cells_of_tiles(grid, [tile], turn=0)[1] == "  maps tile cells: 1 kept, 0 worked out"
    found, line = maps.cells_of_tiles(grid, [tile], turn=1)
    assert line == "  maps tile cells: 0 kept, 1 worked out (1 failed check)"
    assert np.array_equal(found[tile.id], maps.tile_cells(grid, tile))


def test_a_worked_out_tile_replaces_its_old_file_and_unused_or_half_written_files_are_deleted(tmp_path, monkeypatch):
    monkeypatch.setattr(maps, "CELLS_DIR", tmp_path)
    grid, here, there = lattice_grid(), maps.tile_for(*CLUB), maps.tile_for(52.5, 13.3)
    maps.cells_of_tiles(grid, [here, there])
    (tmp_path / f"{there.id}.tmp.npz").write_bytes(b"cut short")
    _, line = maps.cells_of_tiles(lattice_grid(shift=0.01), [here])
    assert line == "  maps tile cells: 0 kept, 1 worked out (1 changed), 2 old deleted"
    assert sorted(p.name for p in tmp_path.iterdir()) == [f"{here.id}.npz"], "one file per tile, nothing else"
