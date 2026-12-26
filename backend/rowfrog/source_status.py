"""What the jobs' own fetches say about the outside services (sources_status.json).

The Pi's connection monitor reads this file to tell whether the
services RowFrog depends on answer, without sending them anything itself while
the data keeps arriving. Nothing here makes a request: it only writes down the
requests the jobs make anyway.

    {"version": 1, "updated": "2026-11-21T18:00:12Z",
     "sources": {"openmeteo": {"job": "publish", "last_try": "...Z", "last_ok": "...Z",
                               "last_fail": null, "reason": "", "tries": 14, "failed": 0,
                               "retried": 0, "expect_min": 30, "bytes_in": 81234, "bytes_out": 5120,
                               "bytes_in_total": 912345678, "bytes_out_total": 40960000,
                               "bytes_since": "...Z"}, ...}}

- last_try: end of the last request to the source in the job's last run.
- last_ok: the last run in which at least one request succeeded and none failed.
- last_fail / reason: the last run in which a request failed, and why (timeout, dns,
  tls, refused, network, http-503, http-429, firewall, ...; the most frequent one).
- tries / failed: requests to the source in that run (counts only: no URLs, keys or clubs).
  failed counts the requests that stayed failed. A try that failed and that a later try of
  the same request (same method and URL) in the same run fixed counts under retried
  instead, so a job's own retries (DWD's radar asks each reading up to 3 times) don't show
  as outages; tries includes every try.
- expect_min: how often the source is normally fetched (minutes), null when irregular.
- bytes_in / bytes_out: data received from / sent to the source in that run, null when unknown.
  HTTP (httpx): the status line, headers and body as they cross the network, so compressed
  where the server compresses; TLS, TCP and DNS overhead are not counted. r2 (rclone): the
  size of the files handed to rclone in uploads that succeeded, nothing received counted.
  github (git fetch): null, unless the shell job gives a number (record --bytes-in).
- bytes_in_total / bytes_out_total: running totals over all jobs and runs since bytes_since;
  they only grow (a reader sees a reset when a total gets smaller, e.g. the file was lost).
  null while no number was ever known for the source.

A request counts as failed when it got no answer or an answer that says the service is
unavailable or refused us (5xx, 429, 401, 403, 407, 408). Other answers (200, 304, 404,
...) show the service is up and count as successes. Sources the job did not touch keep
their entries. The file is replaced atomically (temp file + os.replace) under a lock on
sources_status.json.lock, so several jobs can update it and a reader never sees half a file.

Where: SOURCES_STATUS (rowfrog.env); without it the publisher writes next to its --state
file and the other jobs write nothing (GitHub, tests, the Mac).

Standard library only, so the Pi's shell jobs can run this file directly:
    python3 -I backend/rowfrog/source_status.py record --job follow --source github --tries 1 --failed 1 --reason dns
"""

from __future__ import annotations

import argparse
import atexit
import contextlib
import fcntl
import json
import os
import socket
import ssl
import sys
import tempfile
import threading
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import NamedTuple

VERSION = 1
FILE_NAME = "sources_status.json"

# Host (or the end of it) -> source key. The first match wins; the keys are the Pi's names.
HOSTS = (
    ("open-meteo.com", "openmeteo"),
    ("dwd.de", "dwd"),
    ("dataspace.copernicus.eu", "copernicus"),
    ("gkd.bayern.de", "gkd"),
    ("pegelonline.wsv.de", "pegelonline"),
    ("existenz.ch", "bafu"),
    ("api.rowfrog.com", "rowfrogapi"),
    ("github.com", "github"),
    ("githubusercontent.com", "github"),
    ("meteoalarm.org", "meteoalarm"),       # Swiss warnings
    ("zamg.at", "geosphere"),               # Austrian warnings (GeoSphere Austria)
    ("geosphere.at", "geosphere"),
    ("planetarycomputer.microsoft.com", "planetary"),  # Landsat lake temperatures
    ("blob.core.windows.net", "planetary"),            # the Landsat files themselves
    ("api.cloudflare.com", "cloudflare"),   # budget check: Worker and D1 figures
    ("r2.cloudflarestorage.com", "r2"),
)
# Requests to these never count (test servers, the Mac's local servers).
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1", "testserver")

# How often each job normally fetches each source, in minutes (None: irregular). Where
# several jobs read a source, the file keeps the shortest interval as long as the job with
# it is still fetching (its last_try younger than 1.5 times that interval), so the model
# check's twice-a-day Open-Meteo reads never hide the publisher's every 30 minutes, and an
# interval that ended (e.g. no used club reads BAFU any more) gives way by itself.
EXPECT: dict[str, dict[str, int | None]] = {
    "publish": {
        "openmeteo": 30,      # the newest model run is asked in every run
        "dwd": 30,            # warnings and radar in every run (the ladder's files: dwd-download, decision 0126)
        "gkd": 30,            # water temperatures of the used clubs
        "pegelonline": 30,
        "bafu": 30,
        "meteoalarm": 30,     # Swiss warnings, for used Swiss clubs
        "geosphere": 30,      # Austrian warnings, for used Austrian clubs
        "rowfrogapi": 30,     # the usage counter, read at the start of every run
        "r2": 30,             # uploads during and after every run
        "copernicus": None,   # only when a satellite passed, ice maps twice a day in season
        "planetary": 1440,    # Landsat looked for once a day
    },
    "model-check": {"openmeteo": 720, "dwd": 720, "gkd": 720, "rowfrogapi": 720},  # 04:40 and 16:40 UTC
    "gkd-log": {"gkd": 1440},                                                       # 01:05 UTC
    "budget-check": {"rowfrogapi": 1440, "cloudflare": 1440},                       # 06:10 UTC
    "dwd-download": {"dwd": 30},                                                    # :25 and :50 UTC (decision 0126)
    # rowfrog-follow.timer runs every 15 minutes but skips while a forecast run is active.
    "follow": {"github": 30},
}
# Fetched by the publisher only for some clubs: every 30 minutes when a used club needs them,
# else only in the all-clubs runs (every 6 hours), which say so with expect=.
CLUB_DEPENDENT = frozenset({"gkd", "pegelonline", "bafu", "meteoalarm", "geosphere"})
ALL_CLUBS_EVERY = 360

FAILING_STATUS = {401, 403, 407, 408, 429}
# Every source entry, in this order.
FIELDS = ("job", "last_try", "last_ok", "last_fail", "reason", "tries", "failed", "retried", "expect_min",
          "bytes_in", "bytes_out", "bytes_in_total", "bytes_out_total", "bytes_since")


def utc_text(t: datetime) -> str:
    return t.astimezone(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def source_for(host: str | None) -> str | None:
    """The source key for a host; None for local hosts, "other" for an unknown outside host."""
    if not host:
        return None
    host = host.lower().rstrip(".")
    if host in LOCAL_HOSTS or host.endswith(".local"):
        return None
    for end, key in HOSTS:
        if host == end or host.endswith("." + end):
            return key
    return "other"


def status_failed(code: int) -> bool:
    return code >= 500 or code in FAILING_STATUS


def reason_for_status(code: int) -> str:
    return f"http-{code}"


def reason_for_error(error: BaseException) -> str:
    """A short reason for a request that got no answer: timeout, dns, tls, refused, proxy, network."""
    name = type(error).__name__.lower()
    seen: list[BaseException] = []
    e: BaseException | None = error
    while e is not None and len(seen) < 8:
        seen.append(e)
        e = e.__cause__ or e.__context__
    text = " ".join(str(x).lower() for x in seen)
    if "timeout" in name or any(isinstance(x, (TimeoutError, socket.timeout)) for x in seen) or "timed out" in text:
        return "timeout"
    if any(isinstance(x, socket.gaierror) for x in seen) or "name or service not known" in text \
            or "name resolution" in text or "nodename nor servname" in text or "getaddrinfo" in text:
        return "dns"
    if any(isinstance(x, ssl.SSLError) for x in seen) or "ssl" in text or "certificate" in text:
        return "tls"
    if "proxy" in name:
        return "proxy"
    if any(isinstance(x, ConnectionRefusedError) for x in seen) or "refused" in text:
        return "refused"
    if any(isinstance(x, ConnectionResetError) for x in seen) or "reset by peer" in text:
        return "reset"
    return "network"


class Tally:
    """Requests to one source in this run."""

    def __init__(self) -> None:
        self.tries = 0
        self.failed = 0
        self.retried = 0                   # failed tries a later try of the same request fixed
        self.reasons: Counter[str] = Counter()
        self.open: dict[str, list[str]] = {}  # request -> reasons of its failed tries not fixed yet (memory only)
        self.last: datetime | None = None
        self.bytes_in: int | None = None   # this run so far; None: nothing measured
        self.bytes_out: int | None = None
        self.added_in = 0                  # already in the file's totals (written part way)
        self.added_out = 0

    def add_bytes(self, received: int | None = None, sent: int | None = None) -> None:
        if received is not None:
            self.bytes_in = (self.bytes_in or 0) + int(received)
        if sent is not None:
            self.bytes_out = (self.bytes_out or 0) + int(sent)

    def mark_added(self) -> None:
        """The totals in the file now hold this run's bytes so far."""
        self.added_in, self.added_out = self.bytes_in or 0, self.bytes_out or 0

    def add(self, ok: bool, reason: str = "", when: datetime | None = None, request: str | None = None) -> None:
        """One try. `request` names the request (method and URL), so that a later try of it
        that succeeds turns its earlier failed tries into retried ones."""
        self.tries += 1
        self.last = when or datetime.now(UTC)
        if not ok:
            self.failed += 1
            reason = reason or "error"
            self.reasons[reason] += 1
            if request is not None:
                self.open.setdefault(request, []).append(reason)
        elif request is not None and request in self.open:
            for old in self.open.pop(request):
                self.failed -= 1
                self.retried += 1
                self.reasons[old] -= 1
                if self.reasons[old] <= 0:
                    del self.reasons[old]

    def reject(self, reason: str) -> None:
        """A request already counted as answered turned out to be a refusal (GKD's 200 "Request Rejected" page)."""
        if self.tries == 0:
            self.add(False, reason)
            return
        if self.failed < self.tries:
            self.failed += 1
        self.reasons[reason] += 1

    @property
    def reason(self) -> str:
        return self.reasons.most_common(1)[0][0] if self.reasons else ""


def _parse(text) -> datetime | None:
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None


class JobRun(NamedTuple):
    """What one job reports: its name, a tally per source, how often it expects to fetch each source
    (minutes, else EXPECT) and, in `before`, each source's last_ok from before its first write."""

    job: str
    tallies: dict[str, Tally]
    expect: dict[str, int | None] | None = None
    before: dict[str, str | None] | None = None


def merge(old: dict | None, run: JobRun, now: datetime) -> dict:
    """The new file contents: `old` with the sources of the run's tallies updated, everything else kept.

    `before` keeps each source's last_ok from before this run's first write: a run that
    writes part way (the publisher, once the club forecasts are online) and fails later
    goes back to it, so last_ok always names a run without a failure."""
    job, tallies, expect, before = run
    sources = dict((old or {}).get("sources") or {}) if isinstance(old, dict) and old.get("version") == VERSION else {}
    for key, tally in sorted(tallies.items()):
        if tally.tries == 0:
            continue
        entry = dict(sources.get(key) or {})
        old_min, old_try = entry.get("expect_min"), _parse(entry.get("last_try"))
        when = utc_text(tally.last or now)
        _note_result(entry, key, tally, when, before)
        entry["job"] = job
        entry["last_try"] = when
        entry["tries"] = tally.tries
        entry["failed"] = tally.failed
        entry["retried"] = tally.retried
        entry["expect_min"] = _expect_minutes((expect or {}).get(key, EXPECT.get(job, {}).get(key)), old_min, old_try, now)
        _add_bytes(entry, tally)
        if not entry.get("bytes_since"):
            entry["bytes_since"] = when
        sources[key] = {k: entry.get(k) for k in FIELDS}
    return {"version": VERSION, "updated": utc_text(now), "sources": dict(sorted(sources.items()))}


def _note_result(entry: dict, key: str, tally: Tally, when: str, before: dict[str, str | None] | None) -> None:
    """Sets last_ok, last_fail and reason of one source's entry from this run's tally."""
    if before is not None and key not in before:
        before[key] = entry.get("last_ok")
    entry.setdefault("last_ok", None)
    entry.setdefault("last_fail", None)
    entry.setdefault("reason", "")
    if tally.failed == 0:
        entry["last_ok"] = when
        if before is not None:
            before[key + " (ours)"] = when
        return
    # Only our own part-way last_ok goes back; one another job wrote since stays.
    if before is not None and key + " (ours)" in before and entry.get("last_ok") == before[key + " (ours)"]:
        entry["last_ok"] = before[key]
    entry["last_fail"] = when
    entry["reason"] = tally.reason


def _expect_minutes(minutes: int | None, old_min, old_try: datetime | None, now: datetime) -> int | None:
    """How often the source is expected to be fetched: this job's minutes, or the old entry's
    shorter ones while the job that fetches it more often is still at it."""
    if isinstance(old_min, int) and (minutes is None or old_min < minutes) and old_try is not None \
            and (now - old_try).total_seconds() < 1.5 * 60 * old_min:
        return old_min
    return minutes


def _add_bytes(entry: dict, tally: Tally) -> None:
    """This run's bytes in and out, and the totals with only what came since the last write added."""
    entry["bytes_in"] = tally.bytes_in
    entry["bytes_out"] = tally.bytes_out
    for name, run, added in (("in", tally.bytes_in, tally.added_in), ("out", tally.bytes_out, tally.added_out)):
        total = entry.get(f"bytes_{name}_total")
        total = total if isinstance(total, int) and total >= 0 else None
        if run is not None:
            total = (total or 0) + max(run - added, 0)
        entry[f"bytes_{name}_total"] = total


def write(path: Path, run: JobRun, now: datetime | None = None) -> dict:
    """Reads the file, merges this job's sources and replaces it atomically, under the lock."""
    path = Path(path)
    now = now or datetime.now(UTC)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path.with_name(path.name + ".lock"), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            old = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            old = None
        body = merge(old, run, now)
        fd, tmp = tempfile.mkstemp(prefix="." + path.name + ".", suffix=".tmp", dir=path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(body, f, indent=1)
                f.write("\n")
                f.flush()
                os.fsync(f.fileno())
            os.chmod(tmp, 0o644)
            os.replace(tmp, path)
            for tally in run.tallies.values():
                tally.mark_added()  # a later write in the same run adds only what came since
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise
    return body


class Recorder:
    """Counts one job run's requests per source and writes them to the status file."""

    def __init__(self, job: str, path: Path, expect: dict[str, int | None] | None = None) -> None:
        self.job = job
        self.path = Path(path)
        self.expect = expect
        self.tallies: dict[str, Tally] = {}
        self.before: dict[str, str | None] = {}  # last_ok before this run (see merge)
        self.lock = threading.Lock()
        self.pid = os.getpid()  # worker processes (fork) never write

    def note(self, source: str | None, ok: bool, reason: str = "", request: str | None = None) -> None:
        if source is None:
            return
        with self.lock:
            self.tallies.setdefault(source, Tally()).add(ok, reason, request=request)

    def add_bytes(self, source: str | None, received: int | None = None, sent: int | None = None) -> None:
        if source is None:
            return
        with self.lock:
            self.tallies.setdefault(source, Tally()).add_bytes(received, sent)

    def reject(self, source: str, reason: str) -> None:
        with self.lock:
            self.tallies.setdefault(source, Tally()).reject(reason)

    def flush(self) -> None:
        if os.getpid() != self.pid:
            return
        with self.lock:
            tallies = {k: v for k, v in self.tallies.items() if v.tries}
        if not tallies:
            return
        try:
            write(self.path, JobRun(self.job, tallies, self.expect, self.before))
        except OSError as e:  # bookkeeping must never stop a job
            print(f"  sources status not written: {e!r}", file=sys.stderr)


RECORDER: Recorder | None = None


def status_path(default_dir: Path | None = None) -> Path | None:
    """SOURCES_STATUS, else sources_status.json in `default_dir`, else None (nothing written)."""
    configured = os.environ.get("SOURCES_STATUS", "").strip()
    if configured:
        return Path(configured).expanduser()
    if default_dir is not None:
        return Path(default_dir) / FILE_NAME
    return None


def start(job: str, default_dir: Path | None = None, expect: dict[str, int | None] | None = None) -> Recorder | None:
    """Starts counting this process's httpx requests for `job`; written at exit (and by flush()).
    Returns None, and counts nothing, when no status file is set."""
    global RECORDER
    path = status_path(default_dir)
    if path is None:
        return None
    RECORDER = Recorder(job, path, expect)
    _hook_httpx()
    atexit.register(flush)
    return RECORDER


def note(source: str | None, ok: bool, reason: str = "") -> None:
    """Counts one request the job made without httpx (rclone, git)."""
    if RECORDER is not None:
        RECORDER.note(source, ok, reason)


def note_command(args: list[str], returncode: int | None = None, error: BaseException | None = None,
                 sent: int | None = None) -> None:
    """Counts one run of an upload command: rclone is the R2 bucket (r2); other commands are not counted.
    `sent`: the bytes of the files handed to it, counted when it succeeded (None: unknown)."""
    if not args or os.path.basename(args[0]) != "rclone":
        return
    if error is not None:
        note("r2", False, "timeout" if "timeout" in type(error).__name__.lower() else "start-failed")
    else:
        note("r2", returncode == 0, f"exit-{returncode}")
        if returncode == 0 and sent is not None and RECORDER is not None:
            RECORDER.add_bytes("r2", None, sent)


def reject(source: str, reason: str) -> None:
    """Turns the last answer from `source` into a failure (an answer that was a refusal in disguise)."""
    if RECORDER is not None:
        RECORDER.reject(source, reason)


def flush() -> None:
    if RECORDER is not None:
        RECORDER.flush()


_HOOKED = False
# Functions called with (source, request, response, error) for every counted request, also
# when no status file is set; call_log.py adds one. Installed with hook_httpx(). A listener
# may return a function that takes (received, sent) bytes: it then gets the request's bytes
# (the request and the answer's headers at once, the body as it arrives), counted as for
# bytes_in / bytes_out above.
LISTENERS: list = []
# Functions called with one Exchange (below); timing.py adds one.
TIMERS: list = []
# The outage rule (outage.py), when a job started it: GUARD.before(source, request) may
# raise instead of sending (a source or the network is down), GUARD.after(...) sees every
# outcome, and GUARD.retry(source, request, error) says whether to send once more.
GUARD = None


def hook_httpx() -> None:
    """Wraps httpx's transports (once) without starting a status file, for LISTENERS."""
    _hook_httpx()


def _hook_httpx() -> None:
    """Wraps httpx's real transports once, so every request any client makes is counted.
    Mock transports (tests) are other classes and stay untouched."""
    global _HOOKED, _COUNTED_STREAM
    if _HOOKED:
        return
    import httpx

    from rowfrog import connection, tls

    _COUNTED_STREAM = _counted_stream_class(httpx)
    sync_send = httpx.HTTPTransport.handle_request
    async_send = httpx.AsyncHTTPTransport.handle_async_request

    def handle_request(self, request):
        guard, source = _guarded(request)
        for attempt in range(2):
            start = time.monotonic()
            try:
                response = sync_send(self, request)
            except Exception as e:
                _counted(request, error=e)
                _timed(request, None, e, start)
                if _send_again(guard, source, request, attempt, e):
                    time.sleep(guard.RETRY_AFTER)
                    continue
                raise
            _counted(request, response)
            _timed(request, response, None, start)
            return response

    async def handle_async_request(self, request):
        import asyncio

        guard, source = _guarded(request)
        for attempt in range(2):
            start = time.monotonic()
            try:
                response = await connection.send_async(async_send, tls.transport_for(self, request.url.host), request)
            except Exception as e:
                _counted(request, error=e)
                _timed(request, None, e, start)
                if _send_again(guard, source, request, attempt, e):
                    await asyncio.sleep(guard.RETRY_AFTER)
                    continue
                raise
            _counted(request, response)
            _timed(request, response, None, start)
            return response

    httpx.HTTPTransport.handle_request = handle_request
    httpx.AsyncHTTPTransport.handle_async_request = handle_async_request
    _close_twins_too(httpx, tls)
    _HOOKED = True


def _close_twins_too(httpx, tls) -> None:
    """A closing transport also closes its key log twin (tls.py, decision 0139; transition code, goes
    with that part)."""
    async_close = httpx.AsyncHTTPTransport.aclose

    async def aclose(self):
        await tls.close_twin(self)
        await async_close(self)

    httpx.AsyncHTTPTransport.aclose = aclose


# The stream class that counts a streamed answer's bytes as they are read (set when hooked).
_COUNTED_STREAM = None


def _counted(request, response=None, error=None) -> None:
    """Hands one request's outcome to the listeners and the status recorder, and counts its bytes."""
    source = source_for(request.url.host)
    if source is None:
        return
    counters = _listener_counters(source, request, response, error)  # each takes (received, sent) bytes
    recorder = RECORDER
    if recorder is not None:
        _note_outcome(recorder, source, request, response, error)
        counters.append(lambda received=None, sent=None: recorder.add_bytes(source, received, sent))
    if counters:
        _count_bytes(counters, request, response)


def _listener_counters(source: str, request, response, error) -> list:
    """Tells every listener (call_log.py: the same request by category) and returns their byte counters."""
    counters = []
    for listener in list(LISTENERS):
        try:
            counter = listener(source, request, response, error)
        except Exception as e:  # bookkeeping must never stop a job
            print(f"  request listener: {e!r}", file=sys.stderr)
            continue
        if callable(counter):
            counters.append(counter)
    return counters


def _note_outcome(recorder, source: str, request, response, error) -> None:
    name = f"{request.method} {request.url}"  # kept in memory only, never written
    if error is not None:
        recorder.note(source, False, reason_for_error(error), name)
    elif status_failed(response.status_code):
        recorder.note(source, False, reason_for_status(response.status_code), name)
    else:
        recorder.note(source, True, request=name)


def _count_bytes(counters: list, request, response) -> None:
    """Counts the request's and the answer's head bytes now, the body when it has been read."""
    import httpx

    def count(received=None, sent=None):
        for counter in counters:
            try:
                counter(received, sent)
            except Exception as e:  # bookkeeping must never stop a job
                print(f"  byte counter: {e!r}", file=sys.stderr)

    count(None if response is None else _head_bytes(response), _request_bytes(request))
    if response is not None:
        try:
            count(len(response.content))  # already read (mock answers)
        except httpx.ResponseNotRead:
            response.stream = _COUNTED_STREAM(response.stream, count)


class Exchange(NamedTuple):
    """One request to a source and its outcome: the response, or the error; start and end
    in time.monotonic() seconds, the end when the answer's headers arrived."""

    source: str
    request: object
    response: object
    error: BaseException | None
    start: float
    end: float


def _timed(request, response, error, start: float) -> None:
    """Hands one request's outcome and times to the outage rule and the TIMERS."""
    end = time.monotonic()
    source = source_for(request.url.host)
    if source is None:
        return
    guard = GUARD
    if guard is not None:
        try:
            guard.after(source, request, response, error)
        except Exception as e:  # bookkeeping must never stop a job
            print(f"  outage rule: {e!r}", file=sys.stderr)
    exchange = Exchange(source, request, response, error, start, end)
    for timer in list(TIMERS):
        try:
            timer(exchange)
        except Exception as e:
            print(f"  request timer: {e!r}", file=sys.stderr)


def _guarded(request):
    """The outage rule's say before a request; raises when it must not go out."""
    guard = GUARD
    source = source_for(request.url.host)
    if guard is not None and source is not None:
        guard.before(source, request)
    return guard, source


def _send_again(guard, source, request, attempt: int, error) -> bool:
    """Whether the outage rule wants a failed first attempt sent once more."""
    return attempt == 0 and guard is not None and source is not None and guard.retry(source, request, error)


def _head_bytes(response) -> int:
    """The status line and headers of an answer, as HTTP/1.1 sends them."""
    reason = response.extensions.get("reason_phrase", b"") if hasattr(response, "extensions") else b""
    line = len(b"HTTP/1.1 200 \r\n") + len(reason or b"")
    return line + sum(len(k) + len(v) + 4 for k, v in response.headers.raw) + 2


def _request_bytes(request) -> int:
    """The request line, headers and body as sent (the body by its Content-Length when it streams)."""
    line = len(request.method) + len(request.url.raw_path) + len(b"  HTTP/1.1\r\n")
    head = line + sum(len(k) + len(v) + 4 for k, v in request.headers.raw) + 2
    try:
        body = len(request.content)
    except Exception:  # a streaming body that was not read
        try:
            body = int(request.headers.get("content-length", 0))
        except ValueError:
            body = 0
    return head + body


def _counted_stream_class(httpx):
    """httpx reads a body only from its own stream classes, so the counter is one of both."""

    class CountedStream(httpx.SyncByteStream, httpx.AsyncByteStream):
        """An answer's body stream that counts the bytes as they arrive (before any decompression)."""

        def __init__(self, inner, count) -> None:
            self.inner, self.count = inner, count

        def __iter__(self):
            for chunk in self.inner:
                self.count(len(chunk))
                yield chunk

        async def __aiter__(self):
            async for chunk in self.inner:
                self.count(len(chunk))
                yield chunk

        def close(self) -> None:
            if hasattr(self.inner, "close"):
                self.inner.close()

        async def aclose(self) -> None:
            if hasattr(self.inner, "aclose"):
                await self.inner.aclose()

    return CountedStream

def main(argv: list[str] | None = None) -> int:
    """For the shell jobs (rclone, git fetch): records one run's counts for one source."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    rec = sub.add_parser("record", help="record one run's requests to one source")
    rec.add_argument("--job", required=True)
    rec.add_argument("--source", required=True)
    rec.add_argument("--tries", type=int, default=1)
    rec.add_argument("--failed", type=int, default=0)
    rec.add_argument("--reason", default="")
    rec.add_argument("--bytes-in", type=int, help="bytes received in that run, if known")
    rec.add_argument("--bytes-out", type=int, help="bytes sent in that run, if known")
    rec.add_argument("--file", type=Path, help="default: SOURCES_STATUS")
    args = parser.parse_args(argv)
    path = args.file or status_path()
    if path is None:
        return 0  # nowhere to write: nothing to do
    tally = Tally()
    for i in range(max(args.tries, 1)):
        tally.add(i >= args.failed, args.reason or "error")
    tally.add_bytes(args.bytes_in, args.bytes_out)
    try:
        write(path, JobRun(args.job, {args.source: tally}))
    except OSError as e:
        print(f"sources status not written: {e!r}", file=sys.stderr)
    return 0  # bookkeeping never fails a job


if __name__ == "__main__":
    # Run as a file with python3 -I, so this folder's modules never shadow the standard library's.
    sys.exit(main())
