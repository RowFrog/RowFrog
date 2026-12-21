"""DWD model files kept between publish runs, cut to our points.

The publish job runs every 30 minutes, but ICON-D2 has a new run every 3 hours,
ICON-EU every 6 and ICON global every 12. Without this store each DWD file
would be downloaded again in every publish run. Here each file is downloaded
once per model run, cut to the cells we need straight after decoding (a whole
native grid is never kept), and written to disk:

    <root>/<model>/grid.npz                    cell centres (CLAT, CLON), once per model
    <root>/<model>/want.npy                    every cell any caller registered (sorted)
    <root>/<model>/<run>/cells.npy             the cells this run's files hold, in order
    <root>/<model>/<run>/<VAR>/<step>.npy      float32, one value per cell in cells.npy
    <root>/<model>/<run>/published.txt         when DWD published the newest file kept of the run

The run to serve is `newest_complete`: the newest run where every file asked
for is kept. It stays until a newer run is complete, so a slow or failing DWD
never empties the forecast. A file that failed is not written and is fetched
again in the next publish run. Runs older than the newest complete one are
deleted, and so are incomplete runs older than MAX_AGE.

Every write goes to a temporary file that is then renamed, so the helper
processes can read while another process writes.

A full disk (or a full folder in RAM) never stops a run: the file that does not fit is
not kept (its values are still used), its temporary file is deleted, the fill starts no
more downloads, old runs are pruned and stray temporary files from killed processes are
removed, and the store's log line says "dwd store full". The next run tries again.
Before that, the store gives up its reserve: a placeholder file of RW_DWD_STORE_RESERVE_MB
(default 200, 0 = none) at <root>/.reserve. When a file does not fit, the reserve is
deleted and the file saved again, so new runs keep coming while someone frees space;
the log line then says "dwd store reserve used". The reserve comes back by itself once
the disk has twice its size free again.

If DWD changes a model's grid (a model upgrade; rare and announced), its files no longer fit the kept
grid. When a downloaded file has another number of values than the kept grid has cells, and the run's
own CLAT has that number too, everything kept for the model is dropped (grid, registered cells, runs):
it was all cut to the old cells. The fill stops, the log line says "dwd grid changed", and the next
process registers its points on the new grid and fills the model again. A single bad file (CLAT still
the old size) only counts as failed.

RW_DWD_STORE_DIR sets the root (default ~/data/rowfrog/state/dwd).
RW_DWD_STORE=off keeps nothing: every `get` downloads (tests and benches).

Data: Deutscher Wetterdienst, CC BY 4.0 (credit "Deutscher Wetterdienst").
"""

from __future__ import annotations

import errno
import fcntl
import hashlib
import os
import shutil
import threading
import time
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import NamedTuple

import httpx
import numpy as np

from .. import cores
from . import icon_native
from .icon_native import Grid

# An incomplete run older than this is deleted; a newer run never replaces a complete one before it is complete.
MAX_AGE = timedelta(hours=30)
# Downloads at once, per fill.
PARALLEL = 8
RUN_FORMAT = "%Y%m%dT%H"


def root() -> Path:
    return Path(os.environ.get("RW_DWD_STORE_DIR") or Path.home() / "data/rowfrog/state/dwd")


def keeping() -> bool:
    return os.environ.get("RW_DWD_STORE") != "off"


def _model_dir(model: str) -> Path:
    return root() / model


def _run_dir(model: str, run: datetime) -> Path:
    return _model_dir(model) / run.strftime(RUN_FORMAT)


def _file(model: str, run: datetime, var: str, step: int) -> Path:
    return _run_dir(model, run) / var / f"{step:03d}.npy"


def _save(path: Path, array: np.ndarray) -> None:
    """Write via a temporary file and a rename, so a reader never sees half a file.
    A write that fails leaves no temporary file behind."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        with open(tmp, "wb") as f:
            np.save(f, array)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _is_full(e: BaseException) -> bool:
    """The disk or the folder's size limit is reached (no space left, quota)."""
    return isinstance(e, OSError) and e.errno in (errno.ENOSPC, errno.EDQUOT)


def reserve_bytes() -> int:
    return int(float(os.environ.get("RW_DWD_STORE_RESERVE_MB") or 200) * 1e6)


def _reserve_path() -> Path:
    return root() / ".reserve"


def _ensure_reserve() -> None:
    """Puts the reserve file back when it is missing and the disk has twice its size free."""
    size, path = reserve_bytes(), _reserve_path()
    if size <= 0 or path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(path.parent).free < 2 * size:
        return
    tmp = path.with_name(f".reserve.{os.getpid()}.tmp")
    try:
        with open(tmp, "wb") as f:
            _allocate(f, size)
        os.replace(tmp, path)
    except OSError as e:
        tmp.unlink(missing_ok=True)
        if not _is_full(e):
            raise


def _allocate(f, size: int) -> None:
    """Takes the space for real (a sparse file would hold none of it)."""
    try:
        os.posix_fallocate(f.fileno(), 0, size)
    except (AttributeError, OSError) as e:
        if isinstance(e, OSError) and e.errno not in (errno.EOPNOTSUPP, errno.EINVAL):
            raise  # a full disk too; only a file system without fallocate gets the zeros below
        block = b"\0" * (1 << 20)
        for start in range(0, size, len(block)):
            f.write(block[: size - start])


def _use_reserve() -> bool:
    """Deletes the reserve file; True if this process has used the reserve (now or before)."""
    try:
        _reserve_path().unlink()
        totals.reserve_used = True
    except FileNotFoundError:
        pass
    return totals.reserve_used


def _fit[T](write: Callable[[], T]) -> T | None:
    """write(), but a full disk first uses the reserve and tries once more, and then only marks
    the store full (None) instead of stopping the run."""
    for attempt in range(2):
        try:
            return write()
        except OSError as e:
            if not _is_full(e):
                raise
            if attempt or not _use_reserve():
                break
    totals.full = True
    return None


def _keep(path: Path, array: np.ndarray) -> bool:
    """_save unless the disk is full (False)."""
    return _fit(lambda: _save(path, array) or True) is not None


# Temporary files older than this belong to a process that was killed; younger ones may still be written.
STRAY_TMP_AGE_S = 3600


def _remove_stray_tmp(model: str) -> int:
    """Deletes the model's temporary files left by killed processes; returns how many."""
    cutoff = time.time() - STRAY_TMP_AGE_S
    gone = 0
    for p in _model_dir(model).rglob(".*.tmp*"):
        try:
            if p.is_file() and p.stat().st_mtime < cutoff:
                p.unlink()
                gone += 1
        except OSError:
            continue
    return gone


@contextmanager
def _locked(model: str):
    """One process at a time changes a model's want.npy or a run's cells.npy."""
    folder = _model_dir(model)
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / ".lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


# ---- statistics -------------------------------------------------------------


@dataclass
class Stats:
    """What one fill (or the gets of one process) cost, per model."""

    requests: int = 0
    bytes: int = 0
    failed: int = 0
    seconds: float = 0.0
    kept: int = 0  # files already in the store
    missing: int = 0  # files still missing when fill stopped (budget or failures)
    full: bool = False  # a file did not fit on the disk
    reserve_used: bool = False  # the reserve file was deleted to make room
    grid_changed: bool = False  # DWD changed a model's grid: its kept files were dropped
    other_sizes: list[int] = field(default_factory=list)  # values of files that did not fit the kept grid
    by_model: dict[str, dict[str, float]] = field(default_factory=dict)

    def add(self, model: str, requests: int = 0, nbytes: int = 0, failed: int = 0) -> None:
        self.requests += requests
        self.bytes += nbytes
        self.failed += failed
        m = self.by_model.setdefault(model, {"requests": 0, "bytes": 0, "failed": 0})
        m["requests"] += requests
        m["bytes"] += nbytes
        m["failed"] += failed

    def line(self) -> str:
        parts = [f"{m} {int(v['requests'])} req {v['bytes'] / 1e6:.1f} MB {int(v['failed'])} failed" for m, v in self.by_model.items()]
        return f"dwd store: {'; '.join(parts) or 'nothing fetched'}; kept {self.kept}, missing {self.missing}, {self.seconds:.1f} s{self.alarm()}"

    def alarm(self) -> str:
        """The warning the log lines end with when the disk ran full or a grid changed, or ""."""
        reserve = "; dwd store reserve used: disk nearly full, free space" if self.reserve_used else ""
        full = "; dwd store full: no space left, files not kept" if self.full else ""
        grid = "; dwd grid changed: the model's kept files were dropped, the next run fills it again" if self.grid_changed else ""
        return reserve + full + grid


# Everything this process fetched through the store (for the run's log line).
totals = Stats()


def _download(client: httpx.Client, model: str, address: str, stats: Stats,
              published: list[datetime] | None = None) -> bytes | None:
    """The file, or None when it failed; when DWD published it goes to `published`, when given."""
    try:
        data, when = icon_native.fetch_dated(client, address, tries=2)
    except httpx.HTTPError:
        stats.add(model, requests=1, failed=1)
        totals.add(model, requests=1, failed=1)
        return None
    if published is not None and when is not None:
        published.append(when)
    stats.add(model, requests=1, nbytes=len(data))
    totals.add(model, requests=1, nbytes=len(data))
    return data


# ---- grid and cells ---------------------------------------------------------

_grids: dict[str, Grid] = {}


def _candidate_runs(model: str, now: datetime, every_h: int, run_hours: Iterable[int] | None) -> list[datetime]:
    """Run starts from now back to MAX_AGE, newest first."""
    start = now.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    hours = set(run_hours) if run_hours is not None else None
    out = []
    for back in range(int(MAX_AGE.total_seconds() // 3600) + 1):
        run = start - timedelta(hours=back)
        if run.hour % every_h == 0 and (hours is None or run.hour in hours):
            out.append(run)
    return out


def grid(model: str, client: httpx.Client | None = None, now: datetime | None = None) -> Grid:
    """The model's cell centres: from memory, from the store, or from DWD (then kept).
    The centres never change between runs, so any recent run's CLAT and CLON will do."""
    if model in _grids:
        return _grids[model]
    path = _model_dir(model) / "grid.npz"
    if keeping() and path.exists():
        with np.load(path) as z:
            g = Grid(z["lat"], z["lon"])
    else:
        own = client is None
        client = client or httpx.Client(follow_redirects=True)
        try:
            g = None
            for run in _candidate_runs(model, now or datetime.now(UTC), 1, None):
                if not icon_native.head_ok(client, icon_native.url(model, "CLAT", run, 0)):
                    continue
                stats = Stats()
                lat = _download(client, model, icon_native.url(model, "CLAT", run, 0), stats)
                lon = _download(client, model, icon_native.url(model, "CLON", run, 0), stats)
                if lat is None or lon is None:
                    continue
                g = Grid(icon_native.values(lat), icon_native.values(lon))
                break
            if g is None:
                raise RuntimeError(f"{model}: no CLAT/CLON within {MAX_AGE}")
        finally:
            if own:
                client.close()
        if keeping():
            _keep_grid(path, g)
    _grids[model] = g
    return g


def _keep_grid(path: Path, g: Grid) -> None:
    """Writes grid.npz like _keep: on a full disk the grid stays in memory and the next process builds it again."""
    path.parent.mkdir(parents=True, exist_ok=True)
    _fit(lambda: _save_grid(path, g))


def _save_grid(path: Path, g: Grid) -> None:
    tmp = path.with_name(f".grid.{os.getpid()}.tmp.npz")
    try:
        np.savez(tmp, lat=g.lat.astype(np.float32), lon=g.lon.astype(np.float32))
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


_sizes: dict[str, int] = {}


def _size(model: str, client: httpx.Client | None = None) -> int:
    """Number of cells in the model's grid, without building the Grid if it is kept."""
    if model not in _sizes:
        path = _model_dir(model) / "grid.npz"
        if model not in _grids and keeping() and path.exists():
            with np.load(path) as z:
                _sizes[model] = int(z["lat"].size)
        else:
            _sizes[model] = grid(model, client).size
    return _sizes[model]


def cells(model: str, lats, lons, client: httpx.Client | None = None) -> np.ndarray:
    """Each point's nearest native cell (-1 outside the model's area).
    Kept per point list, so a later process needs no Grid at all (ICON global's
    Grid takes about 250 MB while it is built); the Grid is dropped afterwards."""
    lats = np.asarray(lats, dtype=np.float64)
    lons = np.asarray(lons, dtype=np.float64)
    key = hashlib.sha1(lats.tobytes() + b"|" + lons.tobytes()).hexdigest()[:16]
    # v2: cells found with the grid's own reach (icon_native.Grid.max_distance), not 0.05° for every model
    path = _model_dir(model) / f"cells-v2-{key}.npy"
    if keeping() and path.exists():
        return np.load(path)
    g = grid(model, client)
    _sizes[model] = g.size
    out = g.nearest_many(lats, lons)
    _grids.pop(model, None)
    if keeping():
        _keep(path, out)
    return out


def _read_cells(path: Path) -> np.ndarray:
    return np.load(path) if path.exists() else np.zeros(0, dtype=np.int64)


def wanted(model: str) -> np.ndarray:
    """Every cell registered for the model so far, sorted."""
    return _read_cells(_model_dir(model) / "want.npy")


def want(model: str, cell_ids) -> np.ndarray:
    """Register cells; downloads are cut to all registered cells. Returns the union."""
    new = np.asarray(cell_ids, dtype=np.int64).ravel()
    new = new[new >= 0]
    if not keeping():
        return np.unique(new)
    with _locked(model):
        have = wanted(model)
        union = np.union1d(have, new)
        if union.size != have.size:
            _keep(_model_dir(model) / "want.npy", union)
    return union


def _run_cells(model: str, run: datetime) -> np.ndarray:
    return _read_cells(_run_dir(model, run) / "cells.npy")


def _prepare_run(model: str, run: datetime) -> np.ndarray:
    """The cells this run's files are cut to. If cells were registered since the run's
    first file, its files are dropped and fetched again for the larger set (once)."""
    union = wanted(model)
    with _locked(model):
        have = _run_cells(model, run)
        if have.size and np.isin(union, have, assume_unique=True).all():
            return have
        folder = _run_dir(model, run)
        if folder.exists():
            shutil.rmtree(folder)
        _save(folder / "cells.npy", union)
        return union


def _prepare_unless_full(model: str, run: datetime) -> np.ndarray | None:
    """_prepare_run, or None (and the store marked full) when the disk is full."""
    return _fit(lambda: _prepare_run(model, run))


def _pick(stored_cells: np.ndarray, values: np.ndarray, cell_ids: np.ndarray) -> np.ndarray:
    """Values for cell_ids out of a file cut to stored_cells; nan for -1."""
    cell_ids = np.asarray(cell_ids, dtype=np.int64)
    out = np.full(cell_ids.shape, np.nan, dtype=np.float32)
    ok = cell_ids >= 0
    idx = np.searchsorted(stored_cells, cell_ids[ok])
    out[ok] = values[idx]
    return out


# ---- reading ----------------------------------------------------------------


# Files decoded at once. eccodes releases the GIL while decoding, so threads use several cores
# without the start-up cost of helper processes (about 4-5 s Pi CPU each). Checked 5 Dec 2026
# (eccodes 2.50): 30 rounds of 32 ICON global and RUC files on 8 threads, values identical to
# one at a time; 64 files 0.71 s -> 0.18 s wall on 4 cores, same CPU.
# Default: one per usable core (decision 0099, Pi run study 5: a ladder first fill on the
# simulated Pi 373 s with 1 thread, 258 s with 4; on 2 and 8 cores one per core was as fast as any).
# RW_DWD_DECODE_THREADS=1 decodes one file at a time as before.
DECODE_THREADS = max(1, int(os.environ.get("RW_DWD_DECODE_THREADS") or cores.decode_threads()))
_decode_lock = threading.BoundedSemaphore(DECODE_THREADS)


class OtherSize(ValueError):
    """A file has another number of values than the kept grid has cells."""

    def __init__(self, label: str, values: int, size: int) -> None:
        super().__init__(f"{label}: {values} values for {size} cells")
        self.values = values


def _cut(data: bytes, stored_cells: np.ndarray, size: int, label: str) -> np.ndarray:
    with _decode_lock:
        full = icon_native.values(data)
    if full.size != size:
        raise OtherSize(label, full.size, size)
    return full[stored_cells]


class File(NamedTuple):
    """One file of a model run: a variable at one step."""

    model: str
    run: datetime
    var: str
    step: int


class Files(NamedTuple):
    """The files of a model run: every variable at every step."""

    model: str
    run: datetime
    vars: Iterable[str]
    steps: Iterable[int]


class LastFile(NamedTuple):
    """The file a model's run writes last (var at step), and the hours its runs start (every every_h hours, or run_hours)."""

    model: str
    var: str
    step: int
    every_h: int = 1
    run_hours: Iterable[int] | None = None


def get(file: File, cell_ids, client: httpx.Client | None = None) -> np.ndarray | None:
    """Values (float32, nan where missing or cell -1) of one variable at one step, for cell_ids.
    From the store if kept; else downloaded, cut and kept. None if DWD failed."""
    model, run, var, step = file
    cell_ids = np.asarray(cell_ids, dtype=np.int64)
    if keeping():
        stored = _run_cells(model, run)
        path = _file(model, run, var, step)
        if stored.size and path.exists() and np.isin(cell_ids[cell_ids >= 0], stored).all():
            return _pick(stored, np.load(path), cell_ids)
    own = client is None
    client = client or httpx.Client(follow_redirects=True)
    try:
        data = _download(client, model, icon_native.url(model, var, run, step), Stats())
        if data is None:
            return None
        size = _size(model, client)
        if keeping():
            want(model, cell_ids)
            stored = _prepare_unless_full(model, run)
            if stored is not None:
                values = _cut(data, stored, size, f"{model} {var} {step}")
                _keep(_file(model, run, var, step), values)
                return _pick(stored, values, cell_ids)
        with _decode_lock:
            full = icon_native.values(data)
        out = np.full(cell_ids.shape, np.nan, dtype=np.float32)
        ok = cell_ids >= 0
        out[ok] = full[cell_ids[ok]]
        return out
    finally:
        if own:
            client.close()


def runs(model: str) -> list[datetime]:
    """Runs with a folder in the store, newest first."""
    folder = _model_dir(model)
    if not folder.exists():
        return []
    out = []
    for p in folder.iterdir():
        try:
            out.append(datetime.strptime(p.name, RUN_FORMAT).replace(tzinfo=UTC))
        except ValueError:
            continue
    return sorted(out, reverse=True)


def _published_file(model: str, run: datetime) -> Path:
    return _run_dir(model, run) / "published.txt"


def published(model: str, run: datetime) -> datetime | None:
    """When DWD published the newest file kept of the run (its Last-Modified time). For a complete run
    this is when DWD finished the run, as far as our files go: the info sheet's "ready" time (decision
    0135). None when unknown (runs kept before 21 Dec 2026, or a server without the header)."""
    try:
        return datetime.fromisoformat(_published_file(model, run).read_text().strip())
    except (OSError, ValueError):
        return None


def _note_published(model: str, run: datetime, times: list[datetime]) -> None:
    """Keeps the newest of `times` and what is kept already, via a temporary file and a rename."""
    if not times:
        return
    newest = max([*times, published(model, run) or min(times)])
    path = _published_file(model, run)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(newest.isoformat())
        os.replace(tmp, path)
    except OSError:
        tmp.unlink(missing_ok=True)  # a full disk: the time is only shown, never needed


# Files DWD never publishes; a run counts as complete without them (checked 5 Dec 2026).
NOT_PUBLISHED = {("icon-d2-ruc", "WW", 0)}


def missing(model: str, run: datetime, vars: Iterable[str], steps: Iterable[int]) -> list[tuple[str, int]]:
    """The (var, step) files of the run not kept yet (all of them if registered cells grew)."""
    steps = list(steps)
    pairs = [(v, s) for v in vars for s in steps if (model, v, s) not in NOT_PUBLISHED]
    stored = _run_cells(model, run)
    union = wanted(model)
    if not stored.size or not np.isin(union, stored, assume_unique=True).all():
        return pairs
    return [(v, s) for v, s in pairs if not _file(model, run, v, s).exists()]


def newest_complete(model: str, vars: Iterable[str], steps: Iterable[int]) -> datetime | None:
    """The newest kept run with every (var, step); serve this one."""
    vars, steps = list(vars), list(steps)
    for run in runs(model):
        if not missing(model, run, vars, steps):
            return run
    return None


def prune(model: str, vars: Iterable[str], steps: Iterable[int], now: datetime | None = None) -> list[datetime]:
    """Delete runs older than the newest complete one, and incomplete runs older than MAX_AGE."""
    now = now or datetime.now(UTC)
    complete = newest_complete(model, vars, steps)
    gone = []
    for run in runs(model):
        if run == complete:
            continue
        if (complete is not None and run < complete) or (run < now - MAX_AGE):
            shutil.rmtree(_run_dir(model, run), ignore_errors=True)
            gone.append(run)
    return gone


# ---- filling ----------------------------------------------------------------


def newest_available(client: httpx.Client, last: LastFile, now: datetime | None = None) -> datetime | None:
    """The newest run whose last file is on DWD's server (HEAD requests only)."""
    for run in _candidate_runs(last.model, now or datetime.now(UTC), last.every_h, last.run_hours):
        if icon_native.head_ok(client, icon_native.url(last.model, last.var, run, last.step)):
            return run
    return None


def fill(files: Files, client: httpx.Client | None = None, budget_s: float | None = None) -> Stats:
    """Download what the run is missing, cut to the registered cells, and keep it.
    Stops starting new downloads once budget_s seconds have passed; the rest is
    fetched by the next publish run. When the run is complete, older runs are deleted."""
    stats = Stats()
    if not keeping():
        return stats
    with _client(client) as client:
        _fill(files, client, budget_s, stats)
    return stats


@contextmanager
def _client(client: httpx.Client | None):
    """The caller's client, or one of our own that is closed afterwards."""
    if client is not None:
        yield client
        return
    with httpx.Client(follow_redirects=True) as own:
        yield own


def _fill(files: Files, client: httpx.Client, budget_s: float | None, stats: Stats) -> None:
    started = time.monotonic()
    full = threading.Event()  # set once a file did not fit: no more downloads this fill
    model, run = files.model, files.run
    vars, steps = list(files.vars), list(files.steps)
    try:
        _ensure_reserve()
        todo = missing(model, run, vars, steps)
        stats.kept = len(vars) * len(steps) - len(todo)
        if todo:
            size = _size(model, client)
            stored = _prepare_unless_full(model, run)
            if stored is None:
                full.set()  # every one() below then returns at once

            times: list[datetime] = []

            def one(var: str, step: int) -> bool:
                if _stopped(full, stats, started, budget_s):
                    return False
                data = _download(client, model, icon_native.url(model, var, run, step), stats, times)
                if data is None:
                    return False
                values = _cut_or_count(data, stored, size, f"{model} {var} {step}", stats)
                if values is None:
                    return False
                del data
                if not _keep(_file(model, run, var, step), values):
                    full.set()
                    stats.add(model, failed=1)
                    totals.add(model, failed=1)
                    return False
                return True

            with ThreadPoolExecutor(PARALLEL) as pool:
                futures = [pool.submit(one, v, s) for v, s in todo]
                done = sum(f.result() for f in as_completed(futures))
            if not full.is_set():
                _note_published(model, run, times)
            stats.missing = len(todo) - done
            stats.kept += done
        if not _grid_changed(model, run, client, stats):
            _tidy(model, vars, steps, stats, full.is_set())
    finally:
        stats.seconds = time.monotonic() - started


def _stopped(full: threading.Event, stats: Stats, started: float, budget_s: float | None) -> bool:
    """No more downloads in this fill: the disk is full, a file did not fit the kept grid, or the time is up."""
    return full.is_set() or bool(stats.other_sizes) or (budget_s is not None and time.monotonic() - started > budget_s)


def _cut_or_count(data: bytes, stored: np.ndarray, size: int, label: str, stats: Stats) -> np.ndarray | None:
    """_cut, or None for a file that cannot be read: counted as failed, and its number of values noted
    when it does not fit the kept grid (stats.other_sizes)."""
    model = label.split()[0]
    try:
        return _cut(data, stored, size, label)
    except ValueError as e:
        stats.add(model, failed=1)
        totals.add(model, failed=1)
        if isinstance(e, OtherSize):
            stats.other_sizes.append(e.values)
        return None


def _grid_changed(model: str, run: datetime, client: httpx.Client, stats: Stats) -> bool:
    """A file of the run did not fit the kept grid (stats.other_sizes). When the run's own CLAT has as many
    values, DWD changed the model's grid: the model's folder goes (grid, registered cells, runs, all cut to
    the old cells), and the next process builds it on the new grid. Otherwise one bad file changes nothing."""
    if not stats.other_sizes:
        return False
    values = stats.other_sizes[0]
    lat = _download(client, model, icon_native.url(model, "CLAT", run, 0), stats)
    if lat is None:
        return False
    with _decode_lock:
        cells_now = icon_native.values(lat).size
    if cells_now != values:
        return False
    with _locked(model):
        for p in _model_dir(model).iterdir():
            if p.name != ".lock":
                shutil.rmtree(p) if p.is_dir() else p.unlink()
    _grids.pop(model, None)
    _sizes.pop(model, None)
    stats.grid_changed = totals.grid_changed = True
    return True


def _tidy(model: str, vars: list[str], steps: list[int], stats: Stats, full: bool) -> None:
    """After a fill: a complete run deletes the older ones. A full disk makes room for the next run:
    old runs go by the same rules (the run served stays), and so do temporary files of killed processes."""
    if full:
        stats.full = totals.full = True
        prune(model, vars, steps)
        _remove_stray_tmp(model)
    elif stats.missing == 0:
        prune(model, vars, steps)
    stats.reserve_used = totals.reserve_used
