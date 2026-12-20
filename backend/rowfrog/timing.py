"""Where a job's time goes: steps, items, requests and named waits (timing logs, Nov 2026).

Measures only; nothing here changes what a job fetches or writes. Each job run ends with

    times: run 828 s wall, 412 s CPU (main 168, helpers 244), peak 610 MB main / 900 MB helpers
      weather          270 s · net 168 · wait 96 (open-meteo pacing 96) · cpu 6
      ...
    net: openmeteo 18 req 168 s 41.0 MB · dwd 74 req 39 s 2.1 MB · ...
    wait: open-meteo pacing 2× 96 s · copernicus pacing 0× 0 s · ...

and, at level 2 (the default), the slowest items of each kind (club builds, lake views,
map steps, pictures, ...) and per-source answer times (p50, p95, max). The numbers also
go to files next to the job's state (TIMING_DIR, else <state folder>/timing):

- <job>_YYYY-MM.csv (publish_YYYY-MM.csv for the forecast run; "-" in a job's name becomes "_"):
  one row per run (date local, utc_offset, then one column per
  value), the way the Pi's own monitors keep their data, for charts and a Pi tile;
- items_<job>_<UTC>.csv: one row per item of one run (kind, id, seconds, CPU seconds, units),
  so a single club or lake can be followed across runs; kept ITEMS_DAYS days;
- trace_<job>_<UTC>.tsv, level 3 only: one row per request and per item; kept TRACE_DAYS days.

RW_TIMING=summary (level 1), detail (level 2, the default) or trace (level 3).

Network time comes from source_status's request hook (one hook on every httpx
client). "net" in a step is the wall time with at least one request open, "wait"
the named pauses and "cpu" the main process's CPU time. They overlap (a named wait
can hold a request open, and CPU runs while requests are in flight), so they are
side by side, not parts of the wall time. Requests run side by side too, so the sum
of seconds in flight per source (the net: line) can be larger than the step's net.

Bookkeeping must never stop a job: every write is guarded.
"""

from __future__ import annotations

import csv
import io
import os
import resource
import sys
import threading
import time
from collections import Counter
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

LEVELS = {"summary": 1, "detail": 2, "trace": 3}
ITEMS_DAYS = 14
TRACE_DAYS = 7
SLOWEST = 5  # items of each kind named in the journal at level 2

# The forecast run's steps, in the order the run does them (docs: timing doc, "Forecast run: steps").
# Steps not listed still show; the CSV has a column for each of these.
PUBLISH_STEPS = (
    "start-up", "lists and model run", "satellite ice and water", "club weather", "outlooks", "other models",
    "local warnings", "lake weather", "radar wait", "club builds", "club writes and early upload",
    "other-model builds", "lake views", "water logs and state save", "weather maps", "pictures", "dwd ladder",
)
# Named waits the code reports with wait(); others still show in the wait: line.
WAITS = ("open-meteo pacing", "copernicus pacing", "copernicus 429", "retry", "dwd retry", "radar retry",
         "gkd retry", "dropped connection retry")


def level() -> int:
    return LEVELS.get(os.environ.get("RW_TIMING", "detail").strip().lower(), 2)


class Step:
    def __init__(self, name: str) -> None:
        self.name = name
        self.wall = 0.0
        self.cpu = 0.0            # this process, user + system
        self.cpu_helpers = 0.0    # helper processes that ended during the step
        self.waits: Counter[str] = Counter()
        self.windows: list[tuple[float, float]] = []
        self.write_bytes = 0
        self.read_bytes = 0


def _cpu_self() -> float:
    r = resource.getrusage(resource.RUSAGE_SELF)
    return r.ru_utime + r.ru_stime


def _cpu_children() -> float:
    r = resource.getrusage(resource.RUSAGE_CHILDREN)
    return r.ru_utime + r.ru_stime


def _io() -> tuple[int, int]:
    """Bytes this process read from and wrote to the disk (Linux), else zeros."""
    try:
        values = dict(line.split(": ") for line in Path("/proc/self/io").read_text().splitlines())
        return int(values.get("read_bytes", 0)), int(values.get("write_bytes", 0))
    except (OSError, ValueError):
        return 0, 0


class Timing:
    """One job run's figures. The module keeps one (TIMING), started with start()."""

    def __init__(self, job: str, folder: Path | None) -> None:
        self.job = job
        self.folder = folder
        self.level = level()
        self.started = time.monotonic()
        self.started_at = datetime.now(UTC)
        self.cpu0 = _cpu_self()
        self.cpu_children0 = _cpu_children()
        self.io0 = _io()
        self.steps: dict[str, Step] = {}
        self.main = threading.get_ident()
        self.current: Step | None = None
        self.lock = threading.Lock()
        self.waits: Counter[str] = Counter()       # seconds by name, all threads
        self.wait_counts: Counter[str] = Counter()
        self.items: list[tuple[str, str, float, float | None, float | None]] = []
        self.item_ends: list[float] = []  # monotonic time each item was recorded (trace start = end - seconds)
        self.requests: list[tuple[str, float, float, str, str]] = []  # source, start, end, outcome, path kind
        self.extra_lines: list[str] = []
        self.values: dict[str, float] = {}        # extra CSV values (e.g. copernicus units)

    # ---- recording -------------------------------------------------------

    @contextmanager
    def step(self, name: str):
        if threading.get_ident() != self.main or self.current is not None:
            yield  # a step inside a step, or from another thread: the outer step counts it
            return
        step = self.steps.setdefault(name, Step(name))
        t0, c0, k0, (r0, w0) = time.monotonic(), _cpu_self(), _cpu_children(), _io()
        self.current = step
        try:
            yield
        finally:
            self.current = None
            t1 = time.monotonic()
            r1, w1 = _io()
            step.wall += t1 - t0
            step.cpu += _cpu_self() - c0
            step.cpu_helpers += _cpu_children() - k0
            step.read_bytes += max(0, r1 - r0)
            step.write_bytes += max(0, w1 - w0)
            step.windows.append((t0, t1))

    def wait(self, name: str, seconds: float) -> None:
        if seconds <= 0:
            return
        with self.lock:
            self.waits[name] += seconds
            self.wait_counts[name] += 1
            if self.current is not None and threading.get_ident() == self.main:
                self.current.waits[name] += seconds

    def item(self, kind: str, item_id: str, seconds: float, cpu: float | None = None, units: float | None = None) -> None:
        with self.lock:
            self.items.append((kind, str(item_id), float(seconds), cpu, units))
            self.item_ends.append(time.monotonic())

    def request(self, source: str, start: float, end: float, outcome: str, path: str = "") -> None:
        with self.lock:
            self.requests.append((source, start, end, outcome, path))

    # ---- figures -----------------------------------------------------------

    def _net_wall(self, windows: list[tuple[float, float]]) -> float:
        """Seconds within `windows` with at least one request open."""
        spans = sorted((s, e) for _, s, e, _, _ in self.requests)
        total = 0.0
        for w0, w1 in windows:
            last = w0
            for s, e in spans:
                if e <= last or s >= w1:
                    continue
                s = max(s, last)
                e = min(e, w1)
                if e > s:
                    total += e - s
                    last = e
        return total

    def _per_source(self) -> dict[str, dict]:
        out: dict[str, dict] = {}
        for source, s, e, outcome, _ in self.requests:
            entry = out.setdefault(source, {"req": 0, "seconds": 0.0, "times": [], "failed": Counter()})
            entry["req"] += 1
            entry["seconds"] += e - s
            entry["times"].append(e - s)
            if outcome != "ok":
                entry["failed"][outcome] += 1
        try:
            from rowfrog import source_status

            recorder = source_status.RECORDER
            for key, tally in (recorder.tallies.items() if recorder else ()):
                if key in out:
                    out[key]["bytes_in"] = tally.bytes_in
                    out[key]["bytes_out"] = tally.bytes_out
        except Exception as e:  # the byte counts are extra: the timing rows stand without them
            print(f"  timing: byte counts left out: {e!r}", file=sys.stderr)
        return out

    def lines(self) -> list[str]:
        wall = time.monotonic() - self.started
        cpu_main = _cpu_self() - self.cpu0
        cpu_helpers = _cpu_children() - self.cpu_children0
        main_peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
        helper_peak = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024
        r1, w1 = _io()
        out = [f"  times: run {wall:.0f} s wall, {cpu_main + cpu_helpers:.0f} s CPU (main {cpu_main:.0f}, helpers"
               f" {cpu_helpers:.0f}), peak {main_peak:.0f} MB main / {helper_peak:.0f} MB helpers,"
               f" disk read {(r1 - self.io0[0]) / 1e6:.1f} MB, written {(w1 - self.io0[1]) / 1e6:.1f} MB"]
        out += self._step_lines(wall)
        out += self._net_lines()
        if self.waits:
            out.append("  wait: " + " · ".join(f"{n} {self.wait_counts[n]}× {s:.1f} s" for n, s in self.waits.most_common()))
        else:
            out.append("  wait: none")
        if self.level >= 2:
            out += self._slowest_lines()
        out.extend(self.extra_lines)
        self.values.update(wall=wall, cpu_main=cpu_main, cpu_helpers=cpu_helpers, peak_main_mb=main_peak,
                           peak_helpers_mb=helper_peak, disk_read_mb=(r1 - self.io0[0]) / 1e6,
                           disk_written_mb=(w1 - self.io0[1]) / 1e6)
        return out

    def _step_lines(self, wall: float) -> list[str]:
        """One line per step, then the time outside all steps."""
        out = []
        width = max([len(n) for n in self.steps] + [10])
        counted = 0.0
        for step in self.steps.values():
            counted += step.wall
            out.append(self._step_line(step, width))
        if self.steps:
            out.append(f"    {'outside steps':<{width}} {max(0.0, wall - counted):6.1f} s")
        return out

    def _step_line(self, step, width: int) -> str:
        net = self._net_wall(step.windows)
        waited = sum(step.waits.values())
        named = ", ".join(f"{n} {s:.1f}" for n, s in step.waits.most_common())
        # side by side, not a sum: net, wait and CPU overlap (radar: net 6.5, wait 6.5, cpu 0.5 in 6.5 s)
        row = (f"    {step.name:<{width}} {step.wall:6.1f} s · net {net:.1f} · wait {waited:.1f}"
               f"{' (' + named + ')' if named else ''} · cpu {step.cpu:.1f}")
        if step.cpu_helpers >= 0.05:
            row += f" · helpers cpu {step.cpu_helpers:.1f}"
        if step.write_bytes >= 100_000:
            row += f" · wrote {step.write_bytes / 1e6:.1f} MB"
        if self.level >= 2 and len(step.windows) > 1:
            row += " (parts " + " + ".join(f"{e - s:.1f}" for s, e in step.windows) + ")"
        return row

    def _net_lines(self) -> list[str]:
        """The requests per source (and at level 2 their answer times); none without requests."""
        sources = self._per_source()
        if not sources:
            return []
        parts = []
        for key, e in sorted(sources.items(), key=lambda kv: -kv[1]["seconds"]):
            text = f"{key} {e['req']} req {e['seconds']:.1f} s"
            if e.get("bytes_in") is not None:
                text += f" {e['bytes_in'] / 1e6:.1f} MB"
            if e["failed"]:
                text += " (" + " ".join(f"{k}×{n}" for k, n in e["failed"].most_common()) + ")"
            parts.append(text)
        out = ["  net: " + " · ".join(parts)]
        if self.level >= 2:
            detail = []
            for key, e in sorted(sources.items()):
                times = sorted(e["times"])
                detail.append(f"{key} p50 {_quantile(times, 0.5):.2f} s p95 {_quantile(times, 0.95):.2f} s"
                              f" max {times[-1]:.2f} s")
            out.append("  net answers: " + " · ".join(detail))
        return out

    def _slowest_lines(self) -> list[str]:
        """The slowest items of each kind (level 2)."""
        kinds: dict[str, list] = {}
        for kind, item_id, seconds, _cpu, _units in self.items:
            kinds.setdefault(kind, []).append((seconds, item_id))
        out = []
        for kind, rows in kinds.items():
            rows.sort(reverse=True)
            total = sum(s for s, _ in rows)
            slow = ", ".join(f"{i} {s:.1f}" for s, i in rows[:SLOWEST])
            out.append(f"  slowest {kind}: {slow} s ({len(rows)} in {total:.1f} s)")
        return out

    # ---- files ---------------------------------------------------------------

    def _row(self, clubs: str) -> tuple[list[str], list[str]]:
        local = self.started_at.astimezone()
        offset = local.strftime("%z")
        head = ["date", "utc_offset", "run_utc", "job", "clubs", "wall_s", "cpu_main_s", "cpu_helpers_s",
                "peak_main_mb", "peak_helpers_mb", "disk_read_mb", "disk_written_mb"]
        row = [local.strftime("%Y-%m-%d %H:%M:%S"), f"{offset[:3]}:{offset[3:]}", _utc(self.started_at), self.job, clubs]
        row += [f"{self.values.get(k, 0):.1f}" for k in ("wall", "cpu_main", "cpu_helpers", "peak_main_mb",
                                                         "peak_helpers_mb", "disk_read_mb", "disk_written_mb")]
        steps = PUBLISH_STEPS if self.job == "publish" else tuple(self.steps)
        for name in steps:
            step = self.steps.get(name)
            head += [f"{_col(name)}_s", f"{_col(name)}_net_s", f"{_col(name)}_cpu_s"]
            row += ["", "", ""] if step is None else [f"{step.wall:.1f}", f"{self._net_wall(step.windows):.1f}", f"{step.cpu:.1f}"]
        other = sum(s.wall for n, s in self.steps.items() if n not in steps)
        head.append("other_steps_s")
        row.append(f"{other:.1f}")
        sources = self._per_source()
        try:
            from rowfrog import source_status

            keys = [k for _, k in source_status.HOSTS] + ["other"]
        except Exception:
            keys = sorted(sources)
        for key in dict.fromkeys(keys):
            e = sources.get(key, {})
            head += [f"{key}_req", f"{key}_s", f"{key}_failed"]
            row += [str(e.get("req", 0)), f"{e.get('seconds', 0):.1f}", str(sum(e.get("failed", {}).values()))]
        for name in WAITS:
            head.append(f"wait_{_col(name)}_s")
            row.append(f"{self.waits.get(name, 0):.1f}")
        head.append("wait_other_s")
        row.append(f"{sum(s for n, s in self.waits.items() if n not in WAITS):.1f}")
        for key in sorted(self.values):
            if key in ("wall", "cpu_main", "cpu_helpers", "peak_main_mb", "peak_helpers_mb", "disk_read_mb", "disk_written_mb"):
                continue
            head.append(key)
            row.append(f"{self.values[key]:.2f}")
        return head, row

    def write_files(self, clubs: str = "") -> None:
        if self.folder is None:
            return
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            head, row = self._row(clubs)
            month = self.started_at.astimezone().strftime("%Y-%m")
            path = self.folder / f"{_file_job(self.job)}_{month}.csv"
            path = _matching(path, head)
            new = not path.exists()
            with open(path, "a", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                if new:
                    w.writerow(head)
                w.writerow(row)
            stamp = self.started_at.strftime("%Y%m%dT%H%MZ")
            if self.items and self.level >= 2:
                with open(self.folder / f"items_{_file_job(self.job)}_{stamp}.csv", "w", newline="", encoding="utf-8") as f:
                    w = csv.writer(f)
                    w.writerow(["kind", "id", "seconds", "cpu_seconds", "units"])
                    for kind, item_id, seconds, cpu, units in self.items:
                        w.writerow([kind, item_id, f"{seconds:.3f}", "" if cpu is None else f"{cpu:.3f}",
                                    "" if units is None else f"{units:.3f}"])
            if self.level >= 3:
                with open(self.folder / f"trace_{_file_job(self.job)}_{stamp}.tsv", "w", encoding="utf-8") as f:
                    f.write("type\tsource_or_kind\tpath_or_id\tstart_s\tseconds\toutcome_or_cpu\n")
                    for source, s, e, outcome, kind in self.requests:
                        f.write(f"request\t{source}\t{kind}\t{s - self.started:.3f}\t{e - s:.3f}\t{outcome}\n")
                    # An item's start: when it was recorded minus its seconds. Exact for what the main
                    # process times itself (club inputs, lake view inputs, pictures); for work done in a
                    # helper process it is when the result came back, so only roughly when it ran.
                    for (kind, item_id, seconds, cpu, _), end in zip(self.items, self.item_ends, strict=True):
                        f.write(f"item\t{kind}\t{item_id}\t{end - seconds - self.started:.3f}\t{seconds:.3f}"
                                f"\t{'' if cpu is None else f'{cpu:.3f}'}\n")
            _prune(self.folder, "items_", ITEMS_DAYS)
            _prune(self.folder, "trace_", TRACE_DAYS)
        except OSError as e:
            print(f"  timing files not written: {e!r}", file=sys.stderr)


def _quantile(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    return values[min(len(values) - 1, int(q * len(values)))]


def _col(name: str) -> str:
    return "".join(c if c.isalnum() else "_" for c in name.lower()).strip("_")


def _utc(t: datetime) -> str:
    return t.astimezone(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _file_job(job: str) -> str:
    """The job's name as it goes into file names: lower case, "_" between words."""
    return job.replace("-", "_")


def _matching(path: Path, head: list[str]) -> Path:
    """`path`, or a numbered one beside it when the file's columns differ (a code update in mid-month)."""
    n = 1
    candidate = path
    while candidate.exists():
        try:
            with open(candidate, encoding="utf-8") as f:
                first = next(csv.reader(io.StringIO(f.readline())), [])
        except OSError:
            first = []
        if first == head:
            return candidate
        n += 1
        candidate = path.with_name(f"{path.stem}.{n}{path.suffix}")
    return candidate


def _prune(folder: Path, prefix: str, days: int) -> None:
    cutoff = time.time() - days * 86400
    for p in folder.glob(prefix + "*"):
        try:
            if p.stat().st_mtime < cutoff:
                p.unlink()
        except OSError:
            pass  # gone already or in use: the next run prunes it


TIMING: Timing | None = None


def start(job: str, folder: Path | None = None) -> Timing:
    """Starts measuring this job run; TIMING_DIR moves the files, else `folder` (None: no files)."""
    global TIMING
    configured = os.environ.get("TIMING_DIR", "").strip()
    TIMING = Timing(job, Path(configured).expanduser() if configured else folder)
    try:
        from rowfrog import source_status

        source_status.hook_httpx()
        if _on_request not in source_status.TIMERS:
            source_status.TIMERS.append(_on_request)
    except Exception as e:
        print(f"  timing: request hook not set: {e!r}", file=sys.stderr)
    return TIMING


def _on_request(exchange) -> None:
    """Notes one request (a source_status.Exchange) in the timing."""
    source, request, response, error, start, end = exchange
    t = TIMING
    if t is None:
        return
    if error is not None:
        try:
            from rowfrog import source_status

            outcome = source_status.reason_for_error(error)
        except Exception:
            outcome = "error"
    elif response.status_code >= 400:
        outcome = f"http-{response.status_code}"
    else:
        outcome = "ok"
    path = ""
    if t.level >= 3:
        segments = [s for s in request.url.path.split("/") if s]
        path = "/".join(segments[:3])  # the kind of request, never ids or keys from the query
    t.request(source, start, end, outcome, path)


def finish(clubs: str = "") -> list[str]:
    """Prints the timing lines, writes the files and gives the lines."""
    t = TIMING
    if t is None:
        return []
    try:
        lines = t.lines()
    except Exception as e:  # never stops a job
        lines = [f"  times: not measured ({type(e).__name__}: {e})"]
    for line in lines:
        print(line)
    t.write_files(clubs)
    return lines


@contextmanager
def step(name: str):
    if TIMING is None:
        yield
        return
    with TIMING.step(name):
        yield


def wait(name: str, seconds: float) -> None:
    if TIMING is not None:
        TIMING.wait(name, seconds)


def sleep(name: str, seconds: float) -> None:
    """time.sleep that is counted as a named wait."""
    t0 = time.monotonic()
    time.sleep(seconds)
    wait(name, time.monotonic() - t0)


async def asleep(name: str, seconds: float) -> None:
    """asyncio.sleep that is counted as a named wait."""
    import asyncio

    t0 = time.monotonic()
    await asyncio.sleep(seconds)
    wait(name, time.monotonic() - t0)


def item(kind: str, item_id: str, seconds: float, cpu: float | None = None, units: float | None = None) -> None:
    if TIMING is not None:
        TIMING.item(kind, item_id, seconds, cpu, units)


def line(text: str) -> None:
    """An extra line printed with the timing lines (copernicus:, outage:)."""
    if TIMING is not None:
        TIMING.extra_lines.append(text)


def value(name: str, number: float) -> None:
    """An extra column in the run's CSV row."""
    if TIMING is not None:
        TIMING.values[name] = float(number)


@contextmanager
def timed_item(kind: str, item_id: str):
    t0, c0 = time.monotonic(), time.thread_time()
    try:
        yield
    finally:
        item(kind, item_id, time.monotonic() - t0, time.thread_time() - c0)


def timed(fn, arg):
    """fn(arg) with its wall and CPU seconds: (result, seconds, cpu seconds). For helper
    processes (use functools.partial(timed, fn)), whose own figures can't be seen from here."""
    t0, c0 = time.monotonic(), time.process_time()
    result = fn(arg)
    return result, time.monotonic() - t0, time.process_time() - c0
