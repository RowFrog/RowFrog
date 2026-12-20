#!/usr/bin/env python3
"""The DWD ladder's downloads as their own job (decision 0126), started on the Pi at :25 and :50 UTC.

Usage (from the repository root, with the backend's satellite extra installed):
    python3 scripts/dwd_download.py

Downloads what is new of the four ICON models into the run store (dwd_store) and the fog-inputs
test's fields, for every club's launch point, the lake views' points (dwd_lakes) and the test points, exactly as a publish run does
in its "dwd ladder" step. The publish runs at :00 and :30 then find the files already there.

The journal gets the ladder's line per model, one summary line and the shared timing lines
("  times: run ..."); a failed download goes to stderr as a warning (the next run fetches it).
The run's requests go to sources_status.json (SOURCES_STATUS) and the call log as the job
"dwd-download", the timing row to timing/dwd_download_YYYY-MM.csv next to sources_status.json, with the
summary's figures as the columns files, mb_in, failed and models (to_timing).

RW_DWD_LADDER=off: nothing is done. RW_DWD_DOWNLOAD_BUDGET_S: seconds the downloads may take
(default 600, below the unit's 15-minute limit). Exit 1 only when the job itself failed.
"""

from __future__ import annotations

import atexit
import logging
import os
import sys
from datetime import UTC, datetime

import httpx

from rowfrog import call_log, locations, source_status, timing

JOB = "dwd-download"


def budget_s() -> float:
    return float(os.environ.get("RW_DWD_DOWNLOAD_BUDGET_S") or 600)


def club_points() -> list[tuple[float, float]]:
    """Every club's launch point once, in catalogue order: the cells the publish runs register too."""
    clubs = locations.load().clubs.values()
    return list(dict.fromkeys((c.launch_point.lat, c.launch_point.lon) for c in clubs))


def download(store, client, now: datetime, points: list[tuple[float, float]], budget: float) -> list[str]:
    """Registers the points' cells, then fills the newest runs (ladder first, then the fog inputs) within
    `budget` seconds. Returns the lines for the journal."""
    import time

    from rowfrog import dwd_lakes
    from rowfrog.sources import dwd_ladder, fog_inputs

    started = time.monotonic()
    dwd_ladder.register(store, points)
    dwd_lakes.register(store)  # the lake views' shadow (decision 0127), as the publish run's ladder step
    if fog_inputs.on():
        fog_inputs.register(store)
    with timing.step("ladder"):
        lines = [f"ladder {line}" for line in dwd_ladder.refresh(store, client, now, budget)]
    if fog_inputs.on():
        left = min(fog_inputs.budget_s(), budget - (time.monotonic() - started))
        with timing.step("fog inputs"):
            lines += [f"fog inputs {line}" for line in fog_inputs.refresh(store, client, max(left, 0.0))]
    return lines


def summary(stats) -> tuple[str, bool]:
    """The summary line from the store's totals, and whether any download failed or did not fit (or needed the reserve)."""
    models = ", ".join(sorted(stats.by_model)) or "none"
    line = f"dwd download: {stats.requests} files, {stats.bytes / 1e6:.1f} MB in, {stats.failed} failed; models {models}"
    line += stats.alarm()
    return line, stats.failed > 0 or stats.full or stats.reserve_used


def to_timing(stats) -> None:
    """The same figures as columns of the run's timing row, every run (a column that comes and goes would start
    a new numbered month file): files (downloads tried), mb_in, failed, models (models with a download)."""
    timing.value("files", stats.requests)
    timing.value("mb_in", stats.bytes / 1e6)
    timing.value("failed", stats.failed)
    timing.value("models", len(stats.by_model))


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(line_buffering=True)
    logging.basicConfig(level=logging.INFO, stream=sys.stdout, format="  %(levelname)s %(name)s: %(message)s")
    for noisy in ("httpx", "httpcore"):  # one line per request otherwise
        logging.getLogger(noisy).setLevel(logging.WARNING)
    try:
        from rowfrog.sources import dwd_ladder, dwd_store
    except ImportError as e:  # the satellite extra (numpy, eccodes) is missing
        print(f"dwd download: not installed ({e})", file=sys.stderr)
        return 1
    if dwd_ladder.mode() == "off":
        print("dwd download: ladder off (RW_DWD_LADDER=off), nothing to do")
        return 0
    source_status.start(JOB)
    call_log.start(JOB)
    recorder = source_status.RECORDER
    timing.start(JOB, recorder.path.parent / "timing" if recorder else None)
    atexit.register(timing.finish)
    status = "error"
    try:
        with httpx.Client(follow_redirects=True) as client:
            lines = download(dwd_store, client, datetime.now(UTC), club_points(), budget_s())
        for line in lines:
            print(f"  {line}")
        line, failed = summary(dwd_store.totals)
        print(f"  {line}")
        if failed:
            print(f"WARNING: {line} (the next run fetches them again)", file=sys.stderr)
        status = "ok"
        return 0
    except Exception as e:  # said in the journal; the next hour's run starts from what the store has
        print(f"ERROR: dwd download failed: {type(e).__name__}: {e}", file=sys.stderr)
        return 1
    finally:
        to_timing(dwd_store.totals)
        call_log.run_info(status)
        call_log.finish()


if __name__ == "__main__":
    sys.exit(main())
