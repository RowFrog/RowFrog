"""One-time move of the Pi's RowFrog files to the lower-case names (decision 0100, 6 Dec 2026).

The shared Pi and RowFrog plan (picks N2 B, N2b, N3 A) gives every data file one style: lower
case, words joined by "_", monthly files as <kind>_YYYY-MM.csv, and time series starting with
`date, utc_offset`. The jobs write the new names; this module moves what is already there, old
months included, the first time a job starts after the update:

- state folder: sources-status.json -> sources_status.json, call-log/ -> call_log/,
  water-log/ -> water_log/ (satellite-water-* -> satellite_water_*, station-water-* ->
  station_water_*), call_log/places-YYYY-MM-DD.json -> places_YYYY-MM-DD.json, lake-grids/ -> lake_grids/, dwd-ladder/ -> dwd_ladder/ (compare-* ->
  compare_*), copernicus-deferred.json, site-files.txt.gz, deleted-files.txt and
  publish-weather.pickle -> copernicus_deferred.json, site_files.txt.gz, deleted_files.txt,
  publish_weather.pickle;
- timing/: timing_YYYY-MM.csv -> publish_YYYY-MM.csv, <job-name>_YYYY-MM.csv ->
  <job_name>_YYYY-MM.csv, items-/trace-<job>-<UTC> -> items_/trace_<job>_<UTC>, and the
  header `Date, UTC_Offset` -> `date, utc_offset` in every month;
- archive/<year>/: call-log-YYYY-MM.jsonl.gz -> call_log_YYYY-MM.jsonl.gz;
- the model check's store: summary-history.jsonl -> summary_history.jsonl,
  measured/gkd/<kind>-<station>.csv -> <kind>_<station>.csv,
  forecasts/YYYY/MM/DD-HH-app.csv.gz -> DD-HH_app.csv.gz.

Where something outside RowFrog may still read the old name (the Pi's connection monitor and
script folder: sources-status.json, call-log/, water-log/, dwd-ladder/, deleted-files.txt),
a link with the old name is left for LINK_DAYS days, then removed by
the first job run after that. Each step looks only at what is still there under an old name,
so running it again changes nothing. A failure is printed and never stops a job.
"""

from __future__ import annotations

import csv
import fcntl
import io
import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

LINK_DAYS = 30
RECORD = ".file-names.json"
OLD_FIRST = ["Date", "UTC_Offset"]
NEW_FIRST = ["date", "utc_offset"]

STATE_FOLDERS = (  # old, new, leave a link
    ("call-log", "call_log", True),
    ("water-log", "water_log", True),
    ("lake-grids", "lake_grids", False),
    ("dwd-ladder", "dwd_ladder", True),
)
STATE_FILES = (
    ("copernicus-deferred.json", "copernicus_deferred.json", False),
    ("site-files.txt.gz", "site_files.txt.gz", False),
    ("deleted-files.txt", "deleted_files.txt", True),       # the Pi's script folder deletes on R2 by this list
    ("publish-weather.pickle", "publish_weather.pickle", False),
)
MONTH_FILE = re.compile(r"^([a-z][a-z0-9-]*)_(\d{4}-\d{2})((?:\.\d+)?\.csv)$")
RUN_FILE = re.compile(r"^(items|trace)-(.+)-(\d{8}T\d{4}Z)\.(csv|tsv)$")


def migrate_state(state: Path, status: Path | None = None, now: datetime | None = None) -> list[str]:
    """Moves the files of a job's state folder (and its archive/ beside it). `status` is the
    sources status file the job uses; the old one is moved only when that is the new name."""
    return _guarded(state, lambda done: _state(state, status, done), now)


def migrate_store(store: Path, now: datetime | None = None) -> list[str]:
    """Moves the files of the model check's store. The store is a git clone (branch model-check) that
    commits everything in it, so nothing of this module's own is kept there: the lock sits beside
    the store and no links are made (the Pi's script folder reads both names of summary_history)."""
    return _guarded(store, lambda done: _store(store, done), now, lock_dir=store.parent)


def rename_first_columns(path: Path, head: list[str]) -> None:
    """Writes `head` as the file's first line, the rest as it is (temporary file, then replace)."""
    text = path.read_text(encoding="utf-8")
    rest = text.split("\n", 1)[1] if "\n" in text else ""
    buf = io.StringIO()
    csv.writer(buf).writerow(head)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(buf.getvalue() + rest, encoding="utf-8")
    os.replace(tmp, path)


# ---- steps --------------------------------------------------------------------------------


class _Done:
    def __init__(self) -> None:
        self.moved = 0
        self.headers = 0
        self.links: list[Path] = []
        self.skipped: list[str] = []


def _state(state: Path, status: Path | None, done: _Done) -> None:
    if status is not None and status.name == "sources_status.json":
        _move(status.with_name("sources-status.json"), status, True, done)
        old_lock = status.with_name("sources-status.json.lock")
        if old_lock.is_file() and not old_lock.is_symlink():
            old_lock.unlink()
    for old, new, link in STATE_FOLDERS + STATE_FILES:
        _move(state / old, state / new, link, done)
    _rename_in(state / "water_log", lambda n: n.replace("-water-", "_water_", 1) if n.endswith(".csv") else n, done)
    _rename_in(state / "call_log", lambda n: "places_" + n[7:] if n.startswith("places-") else n, done)
    _rename_in(state / "dwd_ladder", lambda n: "compare_" + n[8:] if n.startswith("compare-") else n, done)
    timing = state / "timing"
    _rename_in(timing, _timing_name, done)
    if timing.is_dir():
        for path in sorted(timing.glob("*.csv")):
            if not path.name.startswith("items_") and not path.is_symlink():
                done.headers += _lower_first_columns(path)
    archive = state.parent / "archive"
    if archive.is_dir():
        for year in sorted(p for p in archive.iterdir() if p.is_dir() and not p.is_symlink()):
            _rename_in(year, lambda n: "call_log_" + n[9:] if n.startswith("call-log-") else n, done)


def _store(store: Path, done: _Done) -> None:
    _move(store / "summary-history.jsonl", store / "summary_history.jsonl", False, done)
    _rename_in(store / "measured" / "gkd", lambda n: re.sub(r"^([a-z]+)-(.+\.csv)$", r"\1_\2", n), done)
    forecasts = store / "forecasts"
    if forecasts.is_dir():
        for month in sorted(p for p in forecasts.glob("[0-9][0-9][0-9][0-9]/[0-9][0-9]") if p.is_dir()):
            _rename_in(month, lambda n: re.sub(r"^(\d{2}-\d{2})-app\.csv\.gz$", r"\1_app.csv.gz", n), done)


def _timing_name(name: str) -> str:
    m = RUN_FILE.match(name)
    if m:
        return f"{m[1]}_{m[2].replace('-', '_')}_{m[3]}.{m[4]}"
    m = MONTH_FILE.match(name)
    if m:
        kind = "publish" if m[1] == "timing" else m[1].replace("-", "_")
        return f"{kind}_{m[2]}{m[3]}"
    return name


def _lower_first_columns(path: Path) -> int:
    try:
        with open(path, encoding="utf-8") as f:
            first = next(csv.reader(io.StringIO(f.readline())), [])
    except OSError:
        return 0
    if first[:2] != OLD_FIRST:
        return 0
    rename_first_columns(path, NEW_FIRST + first[2:])
    return 1


# ---- moving -------------------------------------------------------------------------------


def _move(old: Path, new: Path, link: bool, done: _Done) -> None:
    if old.is_symlink() or not old.exists():
        return
    if new.exists() or new.is_symlink():
        if old.is_dir() and new.is_dir() and not new.is_symlink():
            for child in sorted(old.iterdir()):  # a job already wrote under the new name: join them
                _move(child, new / child.name, False, done)
            if any(old.iterdir()):
                done.skipped.append(str(old))
                return
            old.rmdir()
        else:
            done.skipped.append(str(old))
            return
    else:
        os.rename(old, new)
        done.moved += 1
    if link:
        old.symlink_to(new.name)
        done.links.append(old)


def _rename_in(folder: Path, rename, done: _Done) -> None:
    if not folder.is_dir():
        return
    for path in sorted(folder.iterdir()):
        new = rename(path.name)
        if new != path.name:
            _move(path, folder / new, False, done)


# ---- bookkeeping ----------------------------------------------------------------------------


def _guarded(folder: Path, step, now: datetime | None, lock_dir: Path | None = None) -> list[str]:
    now = now or datetime.now(timezone.utc)
    if not folder.is_dir():
        return []
    try:
        with open((lock_dir or folder) / f".file-names-{folder.name}.lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            done = _Done()
            step(done)
            removed = _links(folder, done.links, now)
    except OSError as e:
        return [f"  file names: not moved: {e!r}"]
    out = []
    if done.moved or done.headers or done.links:
        out.append(f"  file names: {done.moved} moved to the new names, {done.headers} headers in lower case, "
                   f"{len(done.links)} links under the old names until {(now + timedelta(days=LINK_DAYS)):%Y-%m-%d}")
    if removed:
        out.append(f"  file names: {removed} links under the old names removed after {LINK_DAYS} days")
    if done.skipped:
        out.append(f"  file names: left under the old name (the new one exists): {', '.join(done.skipped)}")
    return out


def _links(folder: Path, new_links: list[Path], now: datetime) -> int:
    """Records new links; removes the recorded ones whose time is up. Returns how many were removed."""
    record = folder / RECORD
    try:
        kept = json.loads(record.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        kept = []
    until = (now + timedelta(days=LINK_DAYS)).isoformat(timespec="seconds")
    kept += [{"path": str(p), "until": until} for p in new_links]
    left, removed = [], 0
    for entry in kept:
        path = Path(entry["path"])
        if datetime.fromisoformat(entry["until"]) <= now:
            if path.is_symlink():
                path.unlink()
                removed += 1
        elif path.is_symlink():
            left.append(entry)
    if left:
        record.write_text(json.dumps(left, indent=1) + "\n", encoding="utf-8")
    elif record.exists():
        record.unlink()
    return removed
