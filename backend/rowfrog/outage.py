"""The outage rule: when an outside service or the network is down, stop waiting for it (Nov 2026).

On 24 Nov 2026 a forecast run took 55 minutes instead of 2, because during an outage of
part of the internet (07:41-08:56 CET; the Pi's router and DNS were fine) every club
waited for DWD's warnings on its own. With this rule a run that meets an outage
builds from the data it kept and ends in a minute or two. Agreed with the owner in the
outage doc (27-29 Nov 2026):

1. Connect timeout CONNECT_TIMEOUT (10 s) on every outside request; a European host
   normally connects in under 0.1 s from the Pi, but DWD's map server took over 3 s
   at the start of the 29 Nov 10:00 UTC all-clubs radar burst (a false alarm at 3 s). Read timeouts stay as each source
   sets them, until the timing logs give each source's slowest normal answer.
2. A source is down after DOWN_AFTER_CONNECT failed connects or DNS failures in a row,
   or DOWN_AFTER_TIMEOUT timeouts or 5xx answers in a row. A 4xx or 429 never counts.
   While it is down its requests fail at once with SourceDown (an httpx.ConnectError,
   so every caller handles it as it handles a failed connect today).
3. While down, one test request goes out after TEST_AFTER[0] s, then TEST_AFTER[1] s,
   then every TEST_AFTER[-1] s; when it answers, the source is up again.
4. At the first failed connect the network itself is checked (at most once every
   TEST_AFTER[0] s): the Pi connection monitor's services_state.json when it says
   down or lan and is under HINT_MAX_AGE old, else an own check within
   NETWORK_CHECK_SECONDS: the router, one DNS lookup, one TCP connect to two large
   hosts. Network down: every outside request fails at once until a check passes.
5. A source that failed in the job's last run (sources_status.json) starts on trial:
   its first failure takes it down at once.
6. A dropped connection (not a timeout) of a GET is tried once more after RETRY_AFTER s.
7. One "outage:" line at the end of the run.
8. A request sent with the extension BUSY_IS_NOT_DOWN (only the forecast run's model run check,
   13 Dec 2026) does not count a 5xx answer toward "down": Open-Meteo's meta.json answers 503
   when busy at the full hour, and the weather calls right after still count as before.

Only active in jobs that call start() (the forecast run). Never makes a request of its
own except the network check, which runs only after a failed connect.
"""

from __future__ import annotations

import json
import os
import socket
import struct
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx

CONNECT_TIMEOUT = 10.0  # was 3 s until 29 Nov 2026: DWD's slow connects in a radar burst counted as down
DOWN_AFTER_CONNECT = 3  # was 2
DOWN_AFTER_TIMEOUT = 3
TEST_AFTER = (30.0, 60.0, 120.0)
RETRY_AFTER = 0.5
# Request extension (httpx extensions={BUSY_IS_NOT_DOWN: True}): a 5xx answer to it is not counted (point 8).
BUSY_IS_NOT_DOWN = "rowfrog_busy_is_not_down"
HINT_MAX_AGE = 6 * 60
NETWORK_CHECK_SECONDS = 3.0
# Large hosts for the network check, by address (no DNS needed): Cloudflare and Quad9.
CHECK_HOSTS = (("1.1.1.1", 443), ("9.9.9.9", 443))
CHECK_NAME = "one.one.one.one"
# The connection monitor's state file.
SERVICES_STATE = Path(os.environ.get("RW_CONNECTION_STATE") or "~/data/connection/services_state.json").expanduser()


class SourceDown(httpx.ConnectError):
    """Not sent: the source (or the network) is down for now (outage rule)."""


def kind_of(response, error) -> str:
    """ok, connect (failed connect or DNS), timeout (a timeout or a 5xx answer), dropped or other."""
    if error is None:
        return "timeout" if response is not None and response.status_code >= 500 else "ok"
    if isinstance(error, SourceDown):
        return "skipped"
    if isinstance(error, (httpx.ConnectError, httpx.ConnectTimeout)):
        return "connect"
    if isinstance(error, httpx.TimeoutException):
        return "timeout"
    if isinstance(error, (httpx.RemoteProtocolError, httpx.ReadError, httpx.WriteError)):
        return "dropped"
    return "other"


def _clock() -> str:
    return datetime.now().astimezone().strftime("%H:%M:%S")


class Source:
    def __init__(self, name: str, on_trial: bool = False) -> None:
        self.name = name
        self.on_trial = on_trial
        self.connects = 0   # failed connects in a row
        self.timeouts = 0   # timeouts or 5xx in a row
        self.down_since: float | None = None
        self.next_test = 0.0
        self.tests = 0
        self.testing = False
        self.skipped = 0
        self.reason = ""
        self.spells: list[list] = []  # [down clock, up clock or None, reason]

    def go_down(self, now: float, reason: str) -> None:
        self.down_since = now
        self.tests = 0
        self.next_test = now + TEST_AFTER[0]
        self.reason = reason
        self.spells.append([_clock(), None, reason])

    def go_up(self) -> None:
        self.down_since = None
        self.connects = self.timeouts = 0
        self.on_trial = False
        if self.spells and self.spells[-1][1] is None:
            self.spells[-1][1] = _clock()


class Guard:
    RETRY_AFTER = RETRY_AFTER

    def __init__(self, on_trial: set[str] | None = None, checker=None) -> None:
        self.sources: dict[str, Source] = {}
        self.on_trial = set(on_trial or ())
        self.lock = threading.Lock()
        self.checker = checker or network_check
        self.network_down_since: float | None = None
        self.network_next_test = 0.0
        self.network_tests = 0
        self.network_reason = ""
        self.network_spells: list[list] = []
        self.network_skipped = 0
        self.last_check = float("-inf")
        self.checks = 0

    def _source(self, name: str) -> Source:
        if name not in self.sources:
            self.sources[name] = Source(name, name in self.on_trial)
        return self.sources[name]

    # Called by source_status's request hook ------------------------------

    def before(self, source: str, request) -> None:
        now = time.monotonic()
        timeout = dict(request.extensions.get("timeout") or {})
        if timeout.get("connect") is None or timeout["connect"] > CONNECT_TIMEOUT:
            timeout["connect"] = CONNECT_TIMEOUT
            request.extensions["timeout"] = timeout
        with self.lock:
            if self.network_down_since is not None:
                if now < self.network_next_test:
                    self.network_skipped += 1
                    raise SourceDown(f"network down since {self.network_spells[-1][0]}; not sent (outage rule)")
                self.network_tests += 1
        if self.network_down_since is not None:
            up, reason = self.checker()
            with self.lock:
                if not up:
                    self.network_next_test = now + _test_delay(self.network_tests)
                    self.network_skipped += 1
                    raise SourceDown(f"network still down ({reason}); not sent (outage rule)")
                self.network_down_since = None
                self.network_spells[-1][1] = _clock()
        with self.lock:
            s = self._source(source)
            if s.down_since is None:
                return
            if now < s.next_test or s.testing:
                s.skipped += 1
                raise SourceDown(f"{source} down since {s.spells[-1][0]} ({s.reason}); not sent (outage rule)")
            s.testing = True
            s.tests += 1

    def after(self, source: str, request, response, error) -> None:
        kind = kind_of(response, error)
        if kind == "skipped":
            return
        if kind == "timeout" and response is not None and request.extensions.get(BUSY_IS_NOT_DOWN):
            kind = "busy"  # a 5xx answer to a request that asked for it: neither counted nor a reset
        with self.lock:
            check = self._note_answer(self._source(source), kind)
        if check:
            self._check_network()

    def _note_answer(self, s: Source, kind: str) -> bool:
        """Notes one answer of source `s` (under the lock); True when the network should be checked."""
        was_test, s.testing = s.testing, False
        if kind == "busy":
            if s.down_since is not None:
                s.next_test = time.monotonic() + _test_delay(s.tests)
            return False
        if kind == "ok" and s.down_since is not None:
            s.go_up()
            return False
        if kind == "ok":
            s.connects = s.timeouts = 0
            s.on_trial = False
            return False
        if kind == "other" or (kind == "dropped" and not was_test):
            return False
        return self._note_failure(s, kind)

    def _note_failure(self, s: Source, kind: str) -> bool:
        """Counts a failed call (under the lock) and takes the source down when it is time."""
        now = time.monotonic()
        check = False
        if kind == "connect":
            s.connects += 1
            check = self.network_down_since is None and now - self.last_check >= TEST_AFTER[0]
        else:
            s.timeouts += 1
        if s.down_since is not None:
            s.next_test = now + _test_delay(s.tests)
        elif s.on_trial or s.connects >= DOWN_AFTER_CONNECT or s.timeouts >= DOWN_AFTER_TIMEOUT:
            what = (f"{s.connects} failed connect{'s' if s.connects != 1 else ''}" if kind == "connect"
                    else f"{s.timeouts} timeout{'s' if s.timeouts != 1 else ''} or 5xx")
            s.go_down(now, what + (", failed in the last run" if s.on_trial else ""))
        return check

    def _check_network(self) -> None:
        """After a failed connect: asks the checker whether the network itself is down."""
        self.last_check = time.monotonic()
        self.checks += 1
        up, reason = self.checker()
        if up:
            return
        with self.lock:
            if self.network_down_since is None:
                self.network_down_since = time.monotonic()
                self.network_tests = 0
                self.network_next_test = self.network_down_since + TEST_AFTER[0]
                self.network_reason = reason
                self.network_spells.append([_clock(), None, reason])

    def retry(self, source: str, request, error) -> bool:
        """Once more after RETRY_AFTER for a dropped connection of a GET; never for a timeout."""
        return request.method == "GET" and kind_of(None, error) == "dropped"

    # The run's line ------------------------------------------------------------

    def line(self) -> str:
        parts = []
        for down, up, reason in self.network_spells:
            parts.append(f"network down {down}–{up or 'end of run'} ({reason}), {self.network_skipped} calls not sent")
        for s in sorted(self.sources.values(), key=lambda s: s.name):
            for down, up, reason in s.spells:
                parts.append(f"{s.name} down {down}–{up or 'end of run'} ({reason}), {s.skipped} calls not sent,"
                             f" {s.tests} test call{'s' if s.tests != 1 else ''}")
        trial = sorted(n for n in self.on_trial if n in self.sources and not self.sources[n].spells)
        if trial:
            parts.append("back up since the last run: " + ", ".join(trial))
        return "  outage: " + (" · ".join(parts) if parts else "none")


def _test_delay(tests: int) -> float:
    return TEST_AFTER[min(tests, len(TEST_AFTER) - 1)]


def _gateway() -> str | None:
    """The default route's router (Linux), or None."""
    try:
        for line in Path("/proc/net/route").read_text().splitlines()[1:]:
            fields = line.split()
            if len(fields) > 2 and fields[1] == "00000000":
                return socket.inet_ntoa(struct.pack("<L", int(fields[2], 16)))
    except (OSError, ValueError):
        pass
    return None


def _connects(host: str, port: int, timeout: float) -> bool:
    """True when the host answers (a refused connection is an answer too)."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except ConnectionRefusedError:
        return True
    except OSError:
        return False


def _resolves(name: str, timeout: float) -> bool:
    done: list[bool] = []

    def look() -> None:
        try:
            socket.getaddrinfo(name, 443)
            done.append(True)
        except OSError:
            done.append(False)

    t = threading.Thread(target=look, daemon=True)
    t.start()
    t.join(timeout)
    return bool(done and done[0])


def monitor_hint(path: Path = SERVICES_STATE, now: datetime | None = None) -> str | None:
    """The Pi monitor's state when it says down or lan and is under HINT_MAX_AGE old, else None."""
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
        state = str(body.get("state", ""))
        at = datetime.fromisoformat(str(body["time"]).replace("Z", "+00:00"))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    age = ((now or datetime.now(UTC)) - at).total_seconds()
    return state if state in ("down", "lan") and 0 <= age < HINT_MAX_AGE else None


def network_check() -> tuple[bool, str]:
    """(network up, what was seen), within about NETWORK_CHECK_SECONDS."""
    hint = monitor_hint()
    if hint:
        return False, f"Pi monitor says {hint}"
    gateway = _gateway()
    router = "router ?" if gateway is None else ("router ok" if _connects(gateway, 53, 0.5) else "router failed")
    dns = "DNS ok" if _resolves(CHECK_NAME, 1.0) else "DNS failed"
    tcp = any(_connects(host, port, 0.7) for host, port in CHECK_HOSTS)
    return tcp, f"{router}, {dns}, {'tcp ok' if tcp else 'tcp failed'}"


GUARD: Guard | None = None


def on_trial_from(status_file: Path | None) -> set[str]:
    """Sources whose last run in sources_status.json ended with a failure."""
    if status_file is None:
        return set()
    try:
        body = json.loads(Path(status_file).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    out = set()
    for key, entry in (body.get("sources") or {}).items():
        fail, ok = entry.get("last_fail"), entry.get("last_ok")
        if fail and (not ok or str(fail) > str(ok)):
            out.add(key)
    return out


def start(status_file: Path | None = None) -> Guard:
    """Starts the rule for this process's outside requests (via source_status's hook)."""
    global GUARD
    from rowfrog import source_status

    GUARD = Guard(on_trial_from(status_file))
    source_status.hook_httpx()
    source_status.GUARD = GUARD
    return GUARD


def stop() -> None:
    global GUARD
    from rowfrog import source_status

    source_status.GUARD = None
    GUARD = None


def own_retry(error: BaseException | None = None, status: int | None = None) -> bool:
    """Whether a module may retry on its own after this error or status. Never for a request
    the rule did not send; while the rule runs, not for network errors or 5xx either (the
    rule retries a dropped connection itself, and timeouts and 5xx count toward "down");
    without the rule (other jobs, tests) as before."""
    if error is not None and isinstance(error, SourceDown):
        return False
    if GUARD is None:
        return True
    if error is not None and isinstance(error, httpx.TransportError):
        return False
    return not (status is not None and status >= 500)


def is_down(error: BaseException) -> bool:
    """True for a request the rule did not send: callers skip their own retries and waits."""
    return isinstance(error, SourceDown)


def line() -> str | None:
    return GUARD.line() if GUARD is not None else None
