"""The DWD store kept between publish runs (per model run, cut to our cells)."""

from datetime import UTC, datetime, timedelta

import httpx
import pytest

np = pytest.importorskip("numpy")

from rowfrog.sources import dwd_store as ds  # noqa: E402
from rowfrog.sources import icon_native  # noqa: E402

T0 = datetime(2026, 12, 5, 9, tzinfo=UTC)
N = 40  # 40 x 40 lattice of cell centres stands in for the native grid
LATS, LONS = np.meshgrid(47.0 + 0.02 * np.arange(N), 11.0 + 0.02 * np.arange(N), indexing="ij")


def value_of(var: str, run: datetime, step: int) -> np.ndarray:
    """What the fake DWD serves: a different value for every cell, step, run and variable."""
    base = {"T_2M": 1000.0, "PMSL": 2000.0}.get(var, 3000.0)
    return (base + run.hour * 100 + step + np.arange(N * N) / 10000).astype(np.float32)


class FakeDWD:
    def __init__(self, newest: datetime, fail: set | None = None, broken: bool = False, n: int = N, odd: set | None = None):
        self.newest = newest
        self.stamps: dict = {}  # (var, step) -> the Last-Modified header DWD sends with that file
        self.fail = fail or set()
        self.broken = broken
        self.n = n  # cells per side of the grid DWD serves (another n: DWD changed the grid)
        self.odd = odd or set()  # (var, step) files with one value too many
        self.gets: list[tuple[str, int]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        var = path.split("/p/")[1].split("/")[0]
        run = datetime.strptime(path.split("/r/")[1][:13], "%Y-%m-%dT%H").replace(tzinfo=UTC)
        step = int(path.split("/s/PT")[1][:3])
        if self.broken or run > self.newest:
            return httpx.Response(404)
        if request.method == "HEAD":
            return httpx.Response(200)
        if (var, step) in self.fail:
            return httpx.Response(503)
        self.gets.append((var, step))
        lats, lons = (LATS, LONS) if self.n == N else np.meshgrid(47.0 + 0.02 * np.arange(self.n), 11.0 + 0.02 * np.arange(self.n), indexing="ij")
        if var == "CLAT":
            return httpx.Response(200, content=lats.ravel().astype(np.float32).tobytes())
        if var == "CLON":
            return httpx.Response(200, content=lons.ravel().astype(np.float32).tobytes())
        values = value_of(var, run, step) if self.n == N else np.arange(self.n * self.n, dtype=np.float32)
        if (var, step) in self.odd:
            values = np.append(values, np.float32(0))
        headers = {"last-modified": self.stamps[(var, step)]} if (var, step) in self.stamps else {}
        return httpx.Response(200, content=values.tobytes(), headers=headers)


class FrozenClock(datetime):
    @classmethod
    def now(cls, tz=None):
        return (T0 + timedelta(hours=1)).astimezone(tz) if tz else (T0 + timedelta(hours=1)).replace(tzinfo=None)


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("RW_DWD_STORE_DIR", str(tmp_path))
    monkeypatch.delenv("RW_DWD_STORE", raising=False)
    monkeypatch.setattr(icon_native, "values", lambda data: np.frombuffer(data, dtype=np.float32).copy())
    # The store's clock stands an hour after T0: without it the runs the fake serves fall out of
    # MAX_AGE a day after T0 and the tests fail by the calendar alone (6 Dec 2026).
    monkeypatch.setattr(ds, "datetime", FrozenClock)
    ds._grids.clear()
    ds._sizes.clear()
    ds.totals = ds.Stats()
    return tmp_path


def client(fake):
    return httpx.Client(transport=httpx.MockTransport(fake))


POINTS = [(47.10, 11.20), (47.30, 11.50), (47.31, 11.51)]  # last two share no cell; all inside


def register(c, model="icon-d2"):
    ids = ds.cells(model, [p[0] for p in POINTS], [p[1] for p in POINTS], client=c)
    ds.want(model, ids)
    return ids


def test_cells_are_the_nearest_and_the_grid_is_kept(store):
    fake = FakeDWD(T0)
    with client(fake) as c:
        ids = register(c)
    assert (LATS.ravel()[ids[0]], LONS.ravel()[ids[0]]) == pytest.approx((47.10, 11.20))
    assert (store / "icon-d2" / "grid.npz").exists()
    ds._grids.clear()
    ds._sizes.clear()
    with client(FakeDWD(T0, broken=True)) as c:
        assert (ds.cells("icon-d2", [47.10], [11.20], client=c) == ids[:1]).all(), "grid read back, DWD not asked"
    assert ds.cells("icon-d2", [40.0], [11.2]).tolist() == [-1], "outside the model"


def test_fill_keeps_only_our_cells_and_get_reads_them(store):
    fake = FakeDWD(T0)
    with client(fake) as c:
        ids = register(c)
        stats = ds.fill(ds.Files("icon-d2", T0, ["T_2M", "PMSL"], range(3)), client=c)
    assert (stats.requests, stats.failed, stats.missing, stats.kept) == (6, 0, 0, 6)
    assert stats.by_model["icon-d2"]["bytes"] == 6 * N * N * 4
    kept = np.load(store / "icon-d2" / T0.strftime(ds.RUN_FORMAT) / "T_2M" / "002.npy")
    assert kept.size == 3, "cut to the registered cells, never the whole grid"
    with client(FakeDWD(T0, broken=True)) as c:
        got = ds.get(ds.File("icon-d2", T0, "T_2M", 2), ids, client=c)
    assert got == pytest.approx(value_of("T_2M", T0, 2)[ids])
    assert ds.newest_complete("icon-d2", ["T_2M", "PMSL"], range(3)) == T0
    with client(fake) as c:
        again = ds.fill(ds.Files("icon-d2", T0, ["T_2M", "PMSL"], range(3)), client=c)
    assert (again.requests, again.kept) == (0, 6), "the next publish run downloads nothing"


def test_the_run_keeps_when_dwd_published_its_newest_file(store):
    # Decision 0135: the info sheet's "ready" time is when DWD finished the run (Last-Modified of its newest file).
    fake = FakeDWD(T0, fail={("T_2M", 2)})
    fake.stamps = {("T_2M", 0): "Sat, 05 Dec 2026 10:31:00 GMT", ("T_2M", 1): "Sat, 05 Dec 2026 10:40:05 GMT"}
    with client(fake) as c:
        register(c)
        ds.fill(ds.Files("icon-d2", T0, ["T_2M"], range(3)), client=c)
    assert ds.published("icon-d2", T0) == datetime(2026, 12, 5, 10, 40, 5, tzinfo=UTC)
    fake = FakeDWD(T0)
    fake.stamps = {("T_2M", 2): "Sat, 05 Dec 2026 10:46:59 GMT"}
    with client(fake) as c:
        ds.fill(ds.Files("icon-d2", T0, ["T_2M"], range(3)), client=c)
    assert ds.published("icon-d2", T0) == datetime(2026, 12, 5, 10, 46, 59, tzinfo=UTC), "the newest file of all fills"
    assert ds.published("icon-d2", T0 - timedelta(hours=3)) is None, "unknown for a run without the note"
    assert not list(store.rglob(".*.tmp*")), "no temporary file left"


def test_a_last_modified_header_reads_as_utc_or_none():
    assert icon_native.last_modified("Mon, 21 Dec 2026 12:32:35 GMT") == datetime(2026, 12, 21, 12, 32, 35, tzinfo=UTC)
    assert icon_native.last_modified(None) is None
    assert icon_native.last_modified("yesterday") is None


def test_a_failed_file_is_fetched_next_run_and_the_old_run_is_served_meanwhile(store):
    old = T0 - timedelta(hours=3)
    with client(FakeDWD(old)) as c:
        register(c)
        ds.fill(ds.Files("icon-d2", old, ["T_2M"], range(3)), client=c)
    with client(FakeDWD(T0, fail={("T_2M", 1)})) as c:
        stats = ds.fill(ds.Files("icon-d2", T0, ["T_2M"], range(3)), client=c)
    assert (stats.failed, stats.missing) == (1, 1)
    assert ds.newest_complete("icon-d2", ["T_2M"], range(3)) == old, "the last good run stays until the new one is whole"
    fake = FakeDWD(T0)
    with client(fake) as c:
        stats = ds.fill(ds.Files("icon-d2", T0, ["T_2M"], range(3)), client=c)
    assert fake.gets == [("T_2M", 1)], "only the missing file"
    assert ds.newest_complete("icon-d2", ["T_2M"], range(3)) == T0
    assert ds.runs("icon-d2") == [T0], "the older run is deleted once the new one is complete"


def test_the_budget_stops_new_downloads(store, monkeypatch):
    clock = iter([0.0] + [100.0] * 50)
    monkeypatch.setattr(ds.time, "monotonic", lambda: next(clock))
    with client(FakeDWD(T0)) as c:
        register(c)
        stats = ds.fill(ds.Files("icon-d2", T0, ["T_2M"], range(4)), client=c, budget_s=10)
    assert (stats.requests, stats.missing) == (0, 4)
    assert ds.newest_complete("icon-d2", ["T_2M"], range(4)) is None


def test_new_cells_refetch_kept_runs_once(store):
    with client(FakeDWD(T0)) as c:
        register(c)
        ds.fill(ds.Files("icon-d2", T0, ["T_2M"], range(2)), client=c)
        extra = ds.cells("icon-d2", [47.6], [11.6], client=c)
        ds.want("icon-d2", extra)
        assert ds.missing("icon-d2", T0, ["T_2M"], range(2)) == [("T_2M", 0), ("T_2M", 1)]
        assert ds.newest_complete("icon-d2", ["T_2M"], range(2)) is None
        stats = ds.fill(ds.Files("icon-d2", T0, ["T_2M"], range(2)), client=c)
        assert stats.requests == 2
        got = ds.get(ds.File("icon-d2", T0, "T_2M", 1), extra, client=httpx.Client(transport=httpx.MockTransport(FakeDWD(T0, broken=True))))
    assert got == pytest.approx(value_of("T_2M", T0, 1)[extra])


def test_get_downloads_and_keeps_a_file_not_yet_kept(store):
    fake = FakeDWD(T0)
    with client(fake) as c:
        ids = register(c)
        got = ds.get(ds.File("icon-d2", T0, "PMSL", 5), ids, client=c)
        assert got == pytest.approx(value_of("PMSL", T0, 5)[ids])
        n = len(fake.gets)
        ds.get(ds.File("icon-d2", T0, "PMSL", 5), ids, client=c)
        assert len(fake.gets) == n
    with client(FakeDWD(T0, fail={("PMSL", 6)})) as c:
        assert ds.get(ds.File("icon-d2", T0, "PMSL", 6), ids, client=c) is None


def test_old_incomplete_runs_are_deleted(store):
    stale = T0 - ds.MAX_AGE - timedelta(hours=1)
    with client(FakeDWD(T0, fail={("T_2M", 1)})) as c:
        register(c)
        ds.fill(ds.Files("icon-d2", stale, ["T_2M"], range(2)), client=c)
    assert ds.runs("icon-d2") == [stale]
    assert ds.prune("icon-d2", ["T_2M"], range(2), now=T0) == [stale]


def test_newest_available_checks_the_last_file_and_run_hours():
    with client(FakeDWD(T0)) as c:
        assert ds.newest_available(c, ds.LastFile("icon-d2-ruc", "VIS", 27), now=T0 + timedelta(minutes=50)) == T0
        assert ds.newest_available(c, ds.LastFile("icon-eu", "T_2M", 120, every_h=6), now=T0) == T0 - timedelta(hours=3)
        assert ds.newest_available(c, ds.LastFile("icon", "T_2M", 180, run_hours=[0, 12]), now=T0) == T0 - timedelta(hours=9)
    with client(FakeDWD(T0, broken=True)) as c:
        assert ds.newest_available(c, ds.LastFile("icon", "T_2M", 180), now=T0) is None


def test_switched_off_keeps_nothing(store, monkeypatch):
    monkeypatch.setenv("RW_DWD_STORE", "off")
    with client(FakeDWD(T0)) as c:
        ids = ds.cells("icon-d2", [47.1], [11.2], client=c)
        assert ds.fill(ds.Files("icon-d2", T0, ["T_2M"], range(2)), client=c).requests == 0
        assert ds.get(ds.File("icon-d2", T0, "T_2M", 1), ids, client=c) == pytest.approx(value_of("T_2M", T0, 1)[ids])
    assert not (store / "icon-d2").exists()


def test_the_log_line_splits_by_model(store):
    with client(FakeDWD(T0, fail={("T_2M", 1)})) as c:
        register(c)
        register(c, "icon-eu")
        ds.fill(ds.Files("icon-d2", T0, ["T_2M"], range(2)), client=c)
        ds.fill(ds.Files("icon-eu", T0, ["T_2M"], range(1)), client=c)
    line = ds.totals.line()
    assert "icon-d2 4 req" in line and "1 failed" in line and "icon-eu" in line


def test_cells_are_kept_per_point_list_so_no_grid_is_built_again(store, monkeypatch):
    with client(FakeDWD(T0)) as c:
        ids = register(c)
    assert not ds._grids, "the Grid is dropped once the cells are found"
    ds._sizes.clear()
    monkeypatch.setattr(ds, "Grid", lambda *a: pytest.fail("built a Grid"))
    with client(FakeDWD(T0)) as c:
        assert (ds.cells("icon-d2", [p[0] for p in POINTS], [p[1] for p in POINTS], client=c) == ids).all()
        assert ds.fill(ds.Files("icon-d2", T0, ["T_2M"], range(2)), client=c).missing == 0


def test_a_file_dwd_never_publishes_does_not_hold_the_run_back(store, monkeypatch):
    monkeypatch.setattr(ds, "NOT_PUBLISHED", {("icon-d2", "PMSL", 0)})
    fake = FakeDWD(T0)
    with client(fake) as c:
        register(c)
        stats = ds.fill(ds.Files("icon-d2", T0, ["T_2M", "PMSL"], range(3)), client=c)
    assert ("PMSL", 0) not in fake.gets and stats.missing == 0
    assert ds.newest_complete("icon-d2", ["T_2M", "PMSL"], range(3)) == T0


def test_decoding_runs_on_several_threads_at_once(store, monkeypatch):
    """Files are decoded on up to DECODE_THREADS threads at once, never more."""
    import threading
    import time as t

    monkeypatch.setattr(ds, "_decode_lock", threading.BoundedSemaphore(2))
    plain = icon_native.values
    busy, most = [0], [0]
    guard = threading.Lock()

    def slow(data):
        with guard:
            busy[0] += 1
            most[0] = max(most[0], busy[0])
        t.sleep(0.02)
        with guard:
            busy[0] -= 1
        return plain(data)

    with client(FakeDWD(T0)) as c:
        register(c)
        monkeypatch.setattr(icon_native, "values", slow)
        stats = ds.fill(ds.Files("icon-d2", T0, ["T_2M", "PMSL"], range(4)), client=c)
    assert stats.missing == 0
    assert most[0] == 2


def disk_full_after(n: int, monkeypatch):
    """np.save writes n files, then fails like a full disk (after writing a few bytes)."""
    import errno

    real = np.save
    left = [n]

    def save(f, array):
        if left[0] <= 0:
            f.write(b"half")
            raise OSError(errno.ENOSPC, "No space left on device")
        left[0] -= 1
        real(f, array)

    monkeypatch.setattr(ds.np, "save", save)
    return left


def tmp_files(root):
    return [p for p in root.rglob(".*.tmp*")]


def test_a_full_disk_stops_the_fill_keeps_the_served_run_and_leaves_no_temporary_files(store, monkeypatch):
    old = T0 - timedelta(hours=3)
    with client(FakeDWD(old)) as c:
        register(c)
        ds.fill(ds.Files("icon-d2", old, ["T_2M"], range(3)), client=c)
    monkeypatch.setattr(ds, "PARALLEL", 1)  # one download at a time, so the count below is exact
    disk_full_after(2, monkeypatch)  # cells.npy of the new run, then one file
    fake = FakeDWD(T0)
    with client(fake) as c:
        stats = ds.fill(ds.Files("icon-d2", T0, ["T_2M"], range(3)), client=c)
    assert stats.full and ds.totals.full
    assert (stats.kept, stats.missing, stats.failed) == (1, 2, 1)
    assert len(fake.gets) == 2, "no download starts after the file that did not fit"
    assert "dwd store full" in stats.line()
    assert tmp_files(store) == [], "the half-written file is deleted"
    assert ds.newest_complete("icon-d2", ["T_2M"], range(3)) == old, "the last good run is still served"


def test_after_a_full_disk_the_next_run_fetches_the_rest(store, monkeypatch):
    with client(FakeDWD(T0)) as c:
        register(c)
        monkeypatch.setattr(ds, "PARALLEL", 1)
        left = disk_full_after(2, monkeypatch)
        first = ds.fill(ds.Files("icon-d2", T0, ["T_2M"], range(3)), client=c)
        left[0] = 99  # space again
        ds.totals = ds.Stats()
        second = ds.fill(ds.Files("icon-d2", T0, ["T_2M"], range(3)), client=c)
    assert first.full and not second.full
    assert (second.requests, second.missing) == (2, 0)
    assert ds.newest_complete("icon-d2", ["T_2M"], range(3)) == T0


def test_a_full_disk_removes_old_temporary_files_of_killed_processes(store, monkeypatch):
    import os
    import time

    with client(FakeDWD(T0)) as c:
        register(c)
        folder = store / "icon-d2"
        stray, fresh = folder / ".want.npy.111.tmp", folder / ".want.npy.222.tmp"
        stray.write_bytes(b"x")
        fresh.write_bytes(b"x")
        hours_ago = time.time() - 2 * 3600
        os.utime(stray, (hours_ago, hours_ago))
        disk_full_after(1, monkeypatch)
        stats = ds.fill(ds.Files("icon-d2", T0, ["T_2M"], range(3)), client=c)
    assert stats.full
    assert not stray.exists(), "left by a killed process: deleted"
    assert fresh.exists(), "younger than an hour: another process may still be writing it"


def full_until_reserve_is_gone(monkeypatch):
    """np.save fails like a full disk while the reserve file is there; deleting it frees the space."""
    import errno

    real = np.save

    def save(f, array):
        if ds._reserve_path().exists():
            raise OSError(errno.ENOSPC, "No space left on device")
        real(f, array)

    monkeypatch.setattr(ds.np, "save", save)


def test_a_full_disk_uses_the_reserve_and_keeps_every_file(store, monkeypatch):
    monkeypatch.setenv("RW_DWD_STORE_RESERVE_MB", "0.01")
    with client(FakeDWD(T0)) as c:
        register(c)
        ds.fill(ds.Files("icon-d2", T0 - timedelta(hours=3), ["T_2M"], range(3)), client=c)
        assert (store / ".reserve").stat().st_size == 10_000, "the first fill puts the reserve in place"
        full_until_reserve_is_gone(monkeypatch)
        stats = ds.fill(ds.Files("icon-d2", T0, ["T_2M"], range(3)), client=c)
    assert not (store / ".reserve").exists()
    assert stats.reserve_used and not stats.full
    assert (stats.missing, stats.failed) == (0, 0)
    assert ds.newest_complete("icon-d2", ["T_2M"], range(3)) == T0, "the new run still comes in"
    assert "dwd store reserve used" in stats.line() and "dwd store full" not in stats.line()


def test_when_the_reserve_is_not_enough_the_store_is_full(store, monkeypatch):
    monkeypatch.setenv("RW_DWD_STORE_RESERVE_MB", "0.01")
    with client(FakeDWD(T0)) as c:
        register(c)
        ds._ensure_reserve()
        disk_full_after(0, monkeypatch)
        stats = ds.fill(ds.Files("icon-d2", T0, ["T_2M"], range(3)), client=c)
    assert stats.reserve_used and stats.full
    assert tmp_files(store) == []


def test_the_reserve_comes_back_only_with_twice_its_size_free(store, monkeypatch):
    import collections

    monkeypatch.setenv("RW_DWD_STORE_RESERVE_MB", "0.01")
    usage = collections.namedtuple("usage", "total used free")
    monkeypatch.setattr(ds.shutil, "disk_usage", lambda path: usage(10**9, 10**9 - 19_999, 19_999))
    ds._ensure_reserve()
    assert not (store / ".reserve").exists(), "it would fill the disk again at once"
    monkeypatch.setattr(ds.shutil, "disk_usage", lambda path: usage(10**9, 0, 20_000))
    ds._ensure_reserve()
    assert (store / ".reserve").stat().st_size == 10_000


def test_the_reserve_is_written_where_fallocate_is_not_supported(store, monkeypatch):
    import errno

    def no_fallocate(fd, offset, size):
        raise OSError(errno.EOPNOTSUPP, "Operation not supported")

    monkeypatch.setenv("RW_DWD_STORE_RESERVE_MB", "3")
    monkeypatch.setattr(ds.os, "posix_fallocate", no_fallocate)
    ds._ensure_reserve()
    assert (store / ".reserve").stat().st_size == 3_000_000


def test_get_still_answers_when_the_file_does_not_fit(store, monkeypatch):
    with client(FakeDWD(T0)) as c:
        ids = register(c)
        disk_full_after(0, monkeypatch)
        got = ds.get(ds.File("icon-d2", T0, "PMSL", 5), ids, client=c)
    assert got == pytest.approx(value_of("PMSL", T0, 5)[ids])
    assert ds.totals.full
    assert tmp_files(store) == []


def test_other_write_errors_still_stop_the_run(store, monkeypatch):
    import errno

    def save(f, array):
        raise OSError(errno.EACCES, "Permission denied")

    with client(FakeDWD(T0)) as c:
        register(c)
        monkeypatch.setattr(ds.np, "save", save)
        with pytest.raises(OSError):
            ds.fill(ds.Files("icon-d2", T0, ["T_2M"], range(1)), client=c)
    assert tmp_files(store) == []


def test_a_changed_grid_drops_the_model_and_the_next_run_builds_it_again(store):
    old, new = T0 - timedelta(hours=3), T0
    with client(FakeDWD(old)) as c:
        register(c)
        ds.fill(ds.Files("icon-d2", old, ["T_2M", "PMSL"], range(3)), client=c)
    assert ds.newest_complete("icon-d2", ["T_2M", "PMSL"], range(3)) == old
    changed = FakeDWD(new, n=N + 1)  # DWD's new grid has more cells
    with client(changed) as c:
        stats = ds.fill(ds.Files("icon-d2", new, ["T_2M", "PMSL"], range(3)), client=c)
    assert stats.grid_changed and ds.totals.grid_changed
    assert stats.failed >= 1 and ds.totals.failed >= 1, "the files that did not fit count as failed in the job's line"
    assert "dwd grid changed" in stats.line()
    assert [p.name for p in (store / "icon-d2").iterdir()] == [".lock"], "grid, registered cells and runs are gone"
    assert ("CLAT", 0) in changed.gets
    with client(changed) as c:  # the next process registers its points on the new grid and fills again
        ids = register(c)
        stats = ds.fill(ds.Files("icon-d2", new, ["T_2M", "PMSL"], range(3)), client=c)
        got = ds.get(ds.File("icon-d2", new, "T_2M", 1), ids, client=c)
    assert (stats.failed, stats.missing, stats.grid_changed) == (0, 0, False)
    assert ds.newest_complete("icon-d2", ["T_2M", "PMSL"], range(3)) == new
    lats = np.meshgrid(47.0 + 0.02 * np.arange(N + 1), 11.0 + 0.02 * np.arange(N + 1), indexing="ij")[0].ravel()
    assert lats[ids[0]] == pytest.approx(47.10), "cells found on the new grid"
    assert got == pytest.approx(np.arange((N + 1) ** 2, dtype=np.float32)[ids])


def test_one_odd_file_is_only_a_failed_file(store):
    old = T0 - timedelta(hours=3)
    with client(FakeDWD(old)) as c:
        register(c)
        ds.fill(ds.Files("icon-d2", old, ["T_2M"], range(3)), client=c)
    with client(FakeDWD(T0, odd={("T_2M", 1)})) as c:  # CLAT still has the kept grid's size
        stats = ds.fill(ds.Files("icon-d2", T0, ["T_2M"], range(3)), client=c)
    assert stats.failed == 1 and not stats.grid_changed
    assert (store / "icon-d2" / "grid.npz").exists()
    assert ds.newest_complete("icon-d2", ["T_2M"], range(3)) == old, "the kept run is still served"
    with client(FakeDWD(T0)) as c:
        stats = ds.fill(ds.Files("icon-d2", T0, ["T_2M"], range(3)), client=c)
    assert ds.newest_complete("icon-d2", ["T_2M"], range(3)) == T0
