"""What each outside call of a job run costs, by category (decision 0069, option D).

Every request to an outside service is already seen by the httpx hook in
source_status.py. This module listens to that hook and adds each request to a
line per service, category and part ("used" for the clubs and lakes people
load, "other" for the rest, "all" where a request serves both or nobody
said). For Open-Meteo a line also has the points, the variables asked for and
Open-Meteo's own count (open_meteo.params_weight: 1.0 per point up to 10
variables, more above); Schneeregen's extra rain and snowfall get their own
line ("sleet"), as in decision 0042.

At the end of a run, finish() sends all lines in one POST to the usage counter
(/calls on api.rowfrog.com, D1 table "calls"). Where a folder is known (the
Pi: CALL_LOG_DIR, else the folder of SOURCES_STATUS), the run is also
appended to a day file there (one line per run, never rewritten), lines the
counter did not take go to outbox.json (written whole, removed when empty)
and are sent again by the next run, and day files of past months are packed
into <archive>/<year>/call_log_YYYY-MM.jsonl.gz (CALL_LOG_ARCHIVE, else
../archive next to the folder's parent).

Each POST also carries the run itself ("info", decision 0074): when it started, how
long it took, how it ended (status), the Pi's network state from its connection
monitor, the job's own summary (run_info(); the forecast run: clubs and lakes fresh,
kept or without weather, forecasts, lake views) and the failed requests by service
and category with their reasons (timeout, dns, http-503 ...). The counter keeps one
row per run (D1 table "runs") for the Costs page.

No request is made for counting: only the POST to our own counter, once per run.
"""

from __future__ import annotations

import contextlib
import contextvars
import gzip
import json
import os
import re
import sys
import tempfile
import threading
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import NamedTuple

from . import source_status

# Open-Meteo's answer when an IP address has used up its day (seen 16 Nov 2026 on a shared cloud IP).
LIMIT_TEXT = "limit exceeded"
SLEET_VARIABLES = ("rain", "snowfall")  # sleet.HOURLY; here to keep this module free of imports
OUTBOX_MAX_DAYS = 100  # the counter keeps 120 days; older lines are dropped from the outbox
POST_MAX_LINES = 300   # the counter takes at most this many lines in one POST
MAX_FAILURES = 40      # failure rows in a run's info (the counter takes at most 50)
MAX_REASONS = 6        # reasons per failure row

# Which part a request serves: "used", "other" or "all" (the default).
_PART: contextvars.ContextVar[str] = contextvars.ContextVar("call_log_part", default="all")


@contextlib.contextmanager
def part(used: bool | None):
    """Requests inside count as "used" (True), "other" (False) or "all" (None).
    asyncio tasks started inside take it along; threads do not (they count as "all")."""
    token = _PART.set("all" if used is None else "used" if used else "other")
    try:
        yield
    finally:
        _PART.reset(token)


def current_part() -> str:
    """The part the request being made serves: "used", "other" or "all"."""
    return _PART.get()


def set_part(used: bool | None) -> None:
    """The same as part() for a loop that changes it each time (reset with set_part(None))."""
    _PART.set("all" if used is None else "used" if used else "other")


# Category by service: (text in host + path, category); the first match wins.
RULES: dict[str, tuple[tuple[str, str], ...]] = {
    "dwd": (
        ("maps.dwd.de/geoserver/dwd/wms", "radar"),
        ("maps.dwd.de/geoserver/dwd/ows", "warnings"),
        ("/weather/alerts/", "warnings"),
        # Model files (weather/nwp/v1/m/<model>/), one category per model: the DWD ladder's
        # store, visibility and the ICON-D2 maps all read them.
        ("/weather/nwp/v1/m/icon-d2-ruc/", "icon-d2-ruc"),
        ("/weather/nwp/v1/m/icon-d2/", "icon-d2"),
        ("/weather/nwp/v1/m/icon-eu/", "icon-eu"),
        ("/weather/nwp/v1/m/icon/", "icon-global"),
        ("/weather/nwp/", "weather-maps"),
        ("/climate_environment/", "observations"),
    ),
    "copernicus": (
        ("identity.dataspace", "token"),
        ("/oauth/", "token"),
        ("sh.dataspace.copernicus.eu/api/v1/catalog", "picture-search"),
        ("sh.dataspace.copernicus.eu", "pictures"),
        ("catalogue.dataspace", "ice-search"),
        ("download.dataspace", "ice-download"),
    ),
    "planetary": (
        ("/api/stac/", "landsat-search"),
        ("/api/sas/", "token"),
        ("blob.core.windows.net", "landsat-download"),
    ),
    "gkd": (
        ("/watertemperature/", "water-temperature"),
        ("/waterlevel/", "water-level"),
        ("/wind/", "wind"),
        ("/air-temperature/", "air-temperature"),
    ),
    "pegelonline": (
        ("/WT/", "water-temperature"),
        ("/measurements", "water-level"),
    ),
    "bafu": (("/hydro/", "water-stations"),),
    "meteoalarm": (("/warnings/", "warnings"),),
    "geosphere": (("", "warnings"),),
    "rowfrogapi": (
        ("/usage", "usage-read"),
        ("/budget", "usage-report"),
        ("/calls", "usage-report"),
    ),
    "cloudflare": (("/graphql", "analytics"),),
    "github": (("", "follow"),),
}
# The services' names in the counter (as in limits.LIMITS where they have a limit).
SERVICE_NAMES = {"openmeteo": "open-meteo", "rowfrogapi": "rowfrog-api"}


def category_for(source: str, host: str, path: str) -> str:
    where = f"{host}{path}"
    for text, category in RULES.get(source, ()):
        if text in where:
            return category
    return "other"


def open_meteo_category(host: str, path: str, params: dict[str, str]) -> str:
    """The category of one Open-Meteo request, from what it asks for."""
    if path.startswith("/data/"):
        return "model-run-check"  # meta.json: free
    if host.startswith("archive-api"):
        return "archive"
    if "daily" in params:
        return "daily-mean"
    hourly = [v for v in (params.get("hourly") or "").split(",") if v]
    if hourly == ["uv_index"]:
        return "uv"
    if hourly == ["visibility"] and params.get("models") == "ecmwf_ifs":
        return "fog-ifs"  # fog_blend: ECMWF IFS visibility per point, kept 6 hours (decision 0106)
    if "past_hours" in params or int(params.get("forecast_hours") or 0) >= 7 * 24:
        return "outlook"
    if (params.get("models") or "icon_seamless") != "icon_seamless":
        return "other-models"
    if "temperature_2m" not in hourly:
        return "lake-views"  # open_meteo.LAKE_HOURLY: wind, fog and thunderstorms only
    return "club-48h"


@dataclass
class Line:
    requests: int = 0
    failed: int = 0
    points: int = 0
    calls: float = 0.0
    variables: set[str] = field(default_factory=set)
    bytes_in: int = 0   # received: answer headers and body as they cross the network (source_status)
    bytes_out: int = 0  # sent: request line, headers and body
    reasons: Counter = field(default_factory=Counter)  # failed requests by reason (only in the run's info)

    def body(self) -> dict:
        return {"requests": self.requests, "failed": self.failed, "points": self.points,
                "calls": round(self.calls, 2), "variables": ",".join(sorted(self.variables)),
                "bytes_in": self.bytes_in, "bytes_out": self.bytes_out}


class Use(NamedTuple):
    """What one request adds to its line: requests (0 for a share of another request's answer),
    whether it failed and why, the forecast points and Open-Meteo calls it cost, its variables."""

    requests: int = 1
    failed: bool = False
    points: int = 0
    calls: float = 0.0
    variables: tuple | list = ()
    reason: str = ""


ONE_REQUEST = Use()


class Log:
    """One job run's lines, by (service, category, part)."""

    def __init__(self) -> None:
        self.lines: dict[tuple[str, str, str], Line] = {}
        self.lock = threading.Lock()

    def add(self, service: str, category: str, part_: str, use: Use = ONE_REQUEST) -> None:
        requests, failed, points, calls, variables, reason = use
        with self.lock:
            line = self.lines.setdefault((service, category, part_), Line())
            line.requests += requests
            line.failed += 1 if failed else 0
            if failed:
                line.reasons[reason or "error"] += 1
            line.points += points
            line.calls += calls
            line.variables.update(variables)

    def counter(self, service: str, category: str, part_: str):
        """A function that adds (received, sent) bytes to this line (source_status's byte counter)."""
        key = (service, category, part_)

        def count(received: int | None = None, sent: int | None = None) -> None:
            with self.lock:
                line = self.lines.setdefault(key, Line())
                line.bytes_in += int(received or 0)
                line.bytes_out += int(sent or 0)
        return count

    def rows(self) -> list[dict]:
        with self.lock:
            return [{"service": s, "category": c, "part": p, **line.body()}
                    for (s, c, p), line in sorted(self.lines.items())]

    def calls_by_service(self) -> dict[str, float]:
        with self.lock:
            out: dict[str, float] = {}
            for (s, _c, _p), line in self.lines.items():
                if line.calls:
                    out[s] = out.get(s, 0.0) + line.calls
        return {s: round(v, 2) for s, v in sorted(out.items())}

    def failures(self) -> list[dict]:
        """Failed requests by service and category (parts added), with their reasons, most first."""
        with self.lock:
            out: dict[tuple[str, str], dict] = {}
            for (s, c, _p), line in self.lines.items():
                if line.failed:
                    f = out.setdefault((s, c), {"service": s, "category": c, "failed": 0, "reasons": Counter()})
                    f["failed"] += line.failed
                    f["reasons"].update(line.reasons)
        rows = sorted(out.values(), key=lambda f: (-f["failed"], f["service"], f["category"]))
        return [{**f, "reasons": dict(f["reasons"].most_common(MAX_REASONS))} for f in rows[:MAX_FAILURES]]


LOG: Log | None = None
JOB: str | None = None
_PID: int | None = None
_DEFAULT_DIR: Path | None = None
_STARTED: datetime | None = None
_INFO: dict = {}  # run_info(): the job's status and summary for the run's info


def _params(request) -> dict[str, str]:
    return {k: v for k, v in request.url.params.multi_items()}


def _failed(response, error) -> bool:
    return error is not None or source_status.status_failed(response.status_code)


def listen(source: str, request, response=None, error=None):
    """source_status's hook calls this for every outside request (also on worker processes,
    which never send: see finish). Returns the line's byte counter."""
    log = LOG
    if log is None:
        return None
    service = SERVICE_NAMES.get(source, source)
    where = _PART.get()
    failed = _failed(response, error)
    reason = "" if not failed else source_status.reason_for_error(error) if error is not None \
        else source_status.reason_for_status(response.status_code)
    host, path = request.url.host, request.url.path
    if source != "openmeteo":
        category = category_for(source, host, path)
        log.add(service, category, where, Use(failed=failed, reason=reason))
        return log.counter(service, category, where)
    params = _params(request)
    category = open_meteo_category(host, path, params)
    if category == "model-run-check":
        log.add(service, category, where, Use(failed=failed, reason=reason))
        return log.counter(service, category, where)
    from .sources import open_meteo  # here: open_meteo imports nothing from this module

    names = [v for v in (params.get("hourly") or params.get("daily") or "").split(",") if v]
    models = max(1, len([m for m in (params.get("models") or "").split(",") if m]))
    points = params.get("latitude", "").count(",") + 1
    weight = open_meteo.params_weight(params) * models
    sleet = [v for v in names if v in SLEET_VARIABLES]
    base = [v for v in names if v not in SLEET_VARIABLES]
    if sleet and base:
        # The extra rain and snowfall are Schneeregen's: what the request costs above the same without them.
        without = open_meteo.params_weight({**params, "hourly": ",".join(base)}) * models
        log.add(service, category, where, Use(failed=failed, points=points, calls=without, variables=base, reason=reason))
        log.add(service, "sleet", where, Use(requests=0, points=points, calls=weight - without, variables=sleet))
    else:
        log.add(service, category, where, Use(failed=failed, points=points, calls=weight, variables=names, reason=reason))
    return log.counter(service, category, where)  # Schneeregen's extra variables ride in the same answer


# Kind of a file we put online (relative to the site's v1 folder), the app side's kinds
# (cloudflare_usage.APP_PATHS) where they match: (test, category), the first match wins.
UPLOAD_KINDS: tuple[tuple, ...] = (
    (lambda p: p.startswith("clubs/") and "/models/" in p, "club-models"),
    (lambda p: p.startswith("clubs/") and p.endswith("/forecast"), "club-forecast"),
    (lambda p: p.startswith("lakes/") and p.endswith("/view"), "lake-view"),
    (lambda p: p.startswith("maps/"), "maps"),
    (lambda p: p.endswith((".jpg", ".jpeg", ".png", "/satellite")), "pictures"),
    (lambda p: p.startswith("status/"), "status"),
)


def upload_kind(name: str) -> str:
    for test, category in UPLOAD_KINDS:
        if test(name):
            return category
    return "other-files"


def uploaded(names: list[str], sizes: dict[str, int], ok: bool, reason: str = "") -> None:
    """One upload batch to R2 (rclone, not httpx): a line per kind of file, a request per file
    (each file is one write, a class A operation at R2) and the bytes of the files sent."""
    log = LOG
    if log is None or not names:
        return
    where = _PART.get()
    for name in names:
        category = upload_kind(name)
        log.add("r2", category, where, Use(failed=not ok, reason=reason))
        if ok:
            log.counter("r2", category, where)(None, sizes.get(name, 0))


def limit_hit(service: str = "open-meteo") -> None:
    """An answer that says the day's limit is used up (Open-Meteo: "Daily API request limit exceeded")."""
    if LOG is not None:
        LOG.add(service, "limit-exceeded", _PART.get(), Use(calls=0.0))


def start(job: str, default_dir: Path | None = None) -> Log:
    """Starts this run's lines for `job`; finish() sends them. `default_dir`: where
    sources_status.json goes without SOURCES_STATUS (the publisher: next to its state)."""
    global LOG, JOB, _PID, _DEFAULT_DIR, _STARTED, _INFO
    LOG, JOB, _PID, _DEFAULT_DIR = Log(), job, os.getpid(), default_dir
    _STARTED, _INFO = datetime.now(UTC), {}
    source_status.hook_httpx()
    if listen not in source_status.LISTENERS:
        source_status.LISTENERS.append(listen)
    return LOG


def current_rows() -> list[dict]:
    """This run's lines so far (empty before start() or after finish())."""
    return LOG.rows() if LOG is not None else []


def run_info(status: str | None = None, **summary) -> None:
    """The job says how its run ended ("ok", "error", "exit-2" ...; "unknown" when it never
    says) and adds figures to the run's summary (small: numbers, short texts, small dicts)."""
    if status is not None:
        _INFO["status"] = status
    if summary:
        _INFO.setdefault("summary", {}).update(summary)


# --- where the lines go -------------------------------------------------------------------

def folder() -> Path | None:
    """The Pi's folder for the day files and the outbox; None: nothing kept locally."""
    configured = os.environ.get("CALL_LOG_DIR", "").strip()
    if configured:
        return Path(configured).expanduser()
    status = source_status.status_path(_DEFAULT_DIR)
    return status.parent / "call_log" if status else None


def archive_folder(base: Path) -> Path:
    configured = os.environ.get("CALL_LOG_ARCHIVE", "").strip()
    if configured:
        return Path(configured).expanduser()
    return base.parent.parent / "archive"  # STATE/call_log -> ../archive next to STATE


def services_state_path() -> Path:
    """The connection monitor's state file: SERVICES_STATE when set, else services_state.json in
    ~/data/connection."""
    configured = os.environ.get("SERVICES_STATE")
    if configured:
        return Path(configured).expanduser()
    return Path("~/data/connection/services_state.json").expanduser()


def net_state(now: datetime) -> str | None:
    """The Pi's connection monitor's view of the network ("down" or "lan") when it is at most 10 minutes old.
    Only those two of its own probes are used; "ok" and "partial" (a service down) say nothing new."""
    path = services_state_path()
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
        state = str(body.get("state", "")).lower()
        when = datetime.fromisoformat(str(body.get("time")).replace("Z", "+00:00"))
    except (OSError, ValueError, AttributeError, TypeError):
        return None
    if when.tzinfo is None or abs((now - when).total_seconds()) > 600:
        return None
    return state if state in ("down", "lan") else None


def services_state(now: datetime) -> str:
    """The connection monitor's whole state for the run's info: ok, partial, lan, down;
    "old" when its file is more than 10 minutes old, "none" without the file."""
    path = services_state_path()
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
        state = re.sub(r"[^a-z]", "", str(body.get("state", "")).lower())[:12] or "none"
        when = datetime.fromisoformat(str(body.get("time")).replace("Z", "+00:00"))
    except OSError:
        return "none"
    except (ValueError, AttributeError, TypeError):
        return "old"
    if when.tzinfo is None or abs((now - when).total_seconds()) > 600:
        return "old"
    return state


def info_for(log: Log, now: datetime) -> dict:
    started = _STARTED or now
    return {
        "start": started.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "seconds": max(0, round((now - started).total_seconds())),
        "status": _INFO.get("status", "unknown"),
        "net": services_state(now),
        # The run's calls by service (Open-Meteo's own count), for the busiest hour on the Costs page.
        "summary": {**_INFO.get("summary", {}), "calls": log.calls_by_service()},
        "failures": log.failures(),
    }


def _write_whole(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="." + path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def _append(path: Path, entry: dict) -> None:
    """One line per run, written in one go (readers skip a half last line)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, separators=(",", ":")) + "\n")


def read_outbox(base: Path) -> list[dict]:
    try:
        posts = json.loads((base / "outbox.json").read_text(encoding="utf-8"))
        return [p for p in posts if isinstance(p, dict) and p.get("lines")]
    except (OSError, ValueError, TypeError):
        return []


def write_outbox(base: Path, posts: list[dict], before: list[dict]) -> None:
    """Whole or not at all; removed when nothing waits, and left alone when nothing changed."""
    path = base / "outbox.json"
    if posts == before:
        return
    if not posts:
        with contextlib.suppress(FileNotFoundError):
            path.unlink()
        return
    _write_whole(path, json.dumps(posts, separators=(",", ":")) + "\n")


DAY_FILE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})\.jsonl$")


def pack_months(base: Path, today: date) -> list[Path]:
    """Packs the day files of past months into one .jsonl.gz per month; returns the packs written."""
    months: dict[tuple[int, int], list[Path]] = {}
    try:
        names = sorted(p.name for p in base.iterdir())
    except OSError:
        return []
    for name in names:
        m = DAY_FILE.match(name)
        if m and (int(m[1]), int(m[2])) < (today.year, today.month):
            months.setdefault((int(m[1]), int(m[2])), []).append(base / name)
    written = []
    for (year, month), files in sorted(months.items()):
        pack = archive_folder(base) / f"{year}" / f"call_log_{year}-{month:02d}.jsonl.gz"
        pack.parent.mkdir(parents=True, exist_ok=True)
        data = b"".join(f.read_bytes() for f in files)
        # A pack already there (a month's late day file) gets a second gzip member; gzip reads both.
        with open(pack, "ab") as out:
            out.write(gzip.compress(data))
            out.flush()
            os.fsync(out.fileno())
        for f in files:
            f.unlink()
        written.append(pack)
    return written


def send(posts: list[dict], client=None) -> list[dict]:
    """Sends the posts oldest first; returns those the counter did not take."""
    from . import usage

    left = []
    for n, post in enumerate(posts):
        if not usage.report_lines(post, client):
            left = posts[n:]
            break
    return left


def finish(job: str | None = None, client=None, now: datetime | None = None) -> dict | None:
    """Sends this run's lines (and any waiting ones), keeps them on the Pi. Never raises."""
    global LOG
    log, LOG = LOG, None
    if log is None or os.getpid() != _PID:
        return None
    try:
        return _finish(job or JOB or "run", log, client, now or datetime.now(UTC))
    except Exception as e:  # bookkeeping must never stop a job
        print(f"  call log not sent: {e!r}", file=sys.stderr)
        return None


def _finish(job: str, log: Log, client, now: datetime) -> dict | None:
    lines = log.rows()
    net = net_state(now)
    day = now.astimezone(UTC).date().isoformat()
    stamp = now.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    # A run without outside requests still sends its info (lines may then be empty).
    post = {"run": f"{job}-{stamp}-{os.getpid()}", "job": job, "day": day,
            "lines": [{**line, "offline": line["failed"] if net else 0} for line in lines],
            "info": info_for(log, now)}
    base = folder()
    if base is not None:
        _append(base / f"{day}.jsonl", {"time": now.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                                        "net": net or "ok", **post})
    from . import usage

    if not usage.has_key():
        if base is not None:
            pack_months(base, now.date())
        return post
    before = read_outbox(base) if base is not None else []
    oldest = (now.date() - timedelta(days=OUTBOX_MAX_DAYS)).isoformat()
    # The counter takes at most POST_MAX_LINES lines at a time: a bigger run goes in parts.
    # The run's info goes with the first part only.
    parts = [{**{k: v for k, v in post.items() if k != "info" or not n},
              "run": f"{post['run']}-{n // POST_MAX_LINES + 1}" if n else post["run"],
              "lines": post["lines"][n:n + POST_MAX_LINES]} for n in range(0, max(1, len(post["lines"])), POST_MAX_LINES)]
    waiting = [p for p in before if str(p.get("day", "")) >= oldest] + parts
    left = send(waiting, client)
    if base is not None:
        write_outbox(base, left, before)
        pack_months(base, now.date())
    if left:
        print(f"  call log: {len(left)} runs wait for the usage counter", file=sys.stderr)
    return post


def recent_entries(base: Path | None, today: date, days: int = 8) -> list[dict]:
    """The runs kept on the Pi (day files, and the month packs for days already packed) of the last `days` UTC days."""
    if base is None:
        return []
    wanted = {(today - timedelta(days=i)).isoformat() for i in range(days)}
    texts = []
    for day in sorted(wanted):
        path = base / f"{day}.jsonl"
        if path.exists():
            texts.append(path.read_text(encoding="utf-8", errors="replace"))
    months = {d[:7] for d in wanted} - {today.isoformat()[:7]}
    for month in sorted(months):
        pack = archive_folder(base) / month[:4] / f"call_log_{month}.jsonl.gz"
        if pack.exists():
            texts.append(gzip.decompress(pack.read_bytes()).decode("utf-8", errors="replace"))
    out = []
    for text in texts:
        for line in text.splitlines():
            try:
                entry = json.loads(line)
            except ValueError:
                continue  # a half last line
            if isinstance(entry, dict) and str(entry.get("day", "")) in wanted:
                out.append(entry)
    return out


def summary_lines(rows: list[dict]) -> list[dict]:
    """Adds rows of the same day, job, service, category and part (outbox resends may split them)."""
    out: dict[tuple, dict] = {}
    for r in rows:
        key = (r["day"], r["job"], r["service"], r["category"], r["part"])
        line = out.setdefault(key, {"day": r["day"], "job": r["job"], "service": r["service"],
                                    "category": r["category"], "part": r["part"], "requests": 0, "failed": 0,
                                    "offline": 0, "points": 0, "calls": 0.0, "variables": "",
                                    "bytes_in": 0, "bytes_out": 0})
        for k in ("requests", "failed", "offline", "points", "bytes_in", "bytes_out"):
            line[k] += int(r.get(k) or 0)
        line["calls"] += float(r.get("calls") or 0)
        line["variables"] = r.get("variables") or line["variables"]
    return list(out.values())
