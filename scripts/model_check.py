#!/usr/bin/env python3
"""Store weather model forecasts and score them against DWD measurements.

Usage (from the repository root, after `pip install -e backend`):
    python3 scripts/model_check.py DATA_DIR [--stage 1] [--archive-days 0] [--no-forecast] [--app-dir DIR] [--gkd run|skip|only]

DATA_DIR keeps the stored forecasts (forecasts/YYYY/MM/DD-HH.csv.gz) and gets
report.md and stations.json; the workflow keeps it on the model-check branch.
It also gets summary.json (the headline numbers as data, see model_check.summary)
and summary_history.jsonl (one such line per run, the last 14 days), which the
Pi copies next to its reports for its RowFrog tile.
--archive-days N also loads N days of Open-Meteo's archived forecasts once,
so a first score exists without waiting weeks. See backend/rowfrog/model_check.py.

--app-dir (or RW_APP_DIR) is the publisher's output folder (the Pi's ~/site/v1):
the forecasts the app shows there are stored as model "app"
(forecasts/YYYY/MM/DD-HH-app.csv.gz). Every run also adds the GKD readings the
points name (Ammersee buoy, lake water) to DATA_DIR/measured/gkd/, because GKD
shows only the last days. See backend/rowfrog/app_check.py. --gkd skip leaves
that out, --gkd only does nothing else (no forecasts, no report): on the Pi a
night job reads GKD once a day instead (GKD turned the Pi away in busy hours,
Nov 2026; its tables keep about a week, so once a day loses nothing).
"""

from __future__ import annotations

import argparse
import atexit
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

from rowfrog import app_check, file_names, timing
from rowfrog import model_check as mc
from rowfrog import call_log, source_status
from rowfrog import usage

ROOT = Path(__file__).resolve().parent.parent


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("data_dir", type=Path)
    parser.add_argument("--stage", type=int, default=1)
    parser.add_argument("--archive-days", type=int, default=0)
    parser.add_argument("--no-forecast", action="store_true")
    parser.add_argument("--app-dir", type=Path, default=os.environ.get("RW_APP_DIR") or None)
    parser.add_argument("--gkd", choices=["run", "skip", "only"], default="run")
    args = parser.parse_args()
    # The first run after the switch to the lower-case names moves the store's old files (decision 0099).
    for line in file_names.migrate_store(args.data_dir):
        print(line)

    # What the requests say about each service (sources_status.json, only where SOURCES_STATUS is set: the Pi).
    source_status.start("gkd-log" if args.gkd == "only" else "model-check")
    # The same requests by category, sent once at the end (decision 0069).
    call_log.start("gkd-log" if args.gkd == "only" else "model-check")
    atexit.register(call_log.finish)
    # Wall, CPU, peak memory and disk per run, one row in timing/<job>_YYYY-MM.csv next to
    # sources_status.json (the Pi), as the forecast run's timing rows (decision 0098).
    recorder = source_status.RECORDER
    timing.start("gkd-log" if args.gkd == "only" else "model-check", recorder.path.parent / "timing" if recorder else None)
    atexit.register(timing.finish)
    now = datetime.now(timezone.utc)
    points = mc.load_points(ROOT / "data" / "model-check" / "points.json", args.stage)
    if args.gkd == "only":
        with httpx.Client(follow_redirects=True) as client:
            print("\n".join("  " + l for l in app_check.log_gkd(client, args.data_dir, points)))
        call_log.run_info("ok", points=len(points))
        return
    models = mc.models_for(args.stage)
    print(f"{len(points)} points, {len(models)} models")

    with httpx.Client(headers={"User-Agent": "RowFrog model check (github.com/RowFrog)"}, follow_redirects=True) as client:
        calls = 0.0
        if not args.no_forecast:
            rows, log = mc.fetch_forecasts(client, points, models, now)
            calls += len(models) * usage.call_weight(len(mc.VARIABLES), locations=len(points))
            print("\n".join("  " + l for l in log))
            if rows:
                mc.write_rows(args.data_dir / "forecasts" / f"{now:%Y/%m/%d-%H}.csv.gz", rows)
        if args.archive_days:
            rows, log = mc.fetch_archive(client, points, models, args.archive_days, now.date())
            calls += len(models) * usage.call_weight(len(mc.VARIABLES), days=args.archive_days, locations=len(points))
            print("\n".join("  " + l for l in log))
            if rows:
                mc.write_rows(args.data_dir / "forecasts" / "archive" / f"{now:%Y-%m-%d}.csv.gz", rows)

        usage.report_calls("open-meteo", calls, "model-check", client)
        if args.app_dir:
            rows, log = app_check.app_rows(args.app_dir, points)
            print("\n".join("  " + l for l in log))
            if rows:
                mc.write_rows(args.data_dir / "forecasts" / f"{now:%Y/%m/%d-%H}-app.csv.gz", rows)
        if args.gkd == "run":
            print("\n".join("  " + l for l in app_check.log_gkd(client, args.data_dir, points)))
        stored = mc.read_rows(args.data_dir)
        print(f"{len(stored)} stored forecast hours")
        since = now.date() - timedelta(days=3)
        obs, used, log = mc.observations(client, points, since)
        print("\n".join("  " + l for l in log))

    # GKD's measurements replace the land station's where a point has them; the land
    # station's wind is kept for the "On the lake vs on land" section.
    land = {}
    gkd = app_check.gkd_observations(args.data_dir, points)
    for pid, kinds in gkd.items():
        land[pid] = dict(obs.get(pid, {}))
        obs.setdefault(pid, {}).update(kinds)
    for p in points:
        if p.on_lake and "wind" in used.get(p.id, {}):
            used[p.id]["land wind"] = used[p.id]["wind"]
        for kind, station in (p.gkd or {}).items():
            used.setdefault(p.id, {})[kind] = {"station": station, "name": f"GKD {station}", "km": 0.0}
        if p.on_lake:  # the buoy measures no gusts; land gusts next to lake wind would make up a light
            obs.get(p.id, {}).pop("gust", None)
            used.get(p.id, {}).pop("gust", None)
    (args.data_dir / "stations.json").write_text(json.dumps(used, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    text = mc.report(points, stored, obs, used, now, land)
    (args.data_dir / "report.md").write_text(text + "\n", encoding="utf-8")
    write_summary(args.data_dir, mc.summary(points, stored, obs, used, now, gkd), now)
    call_log.run_info("ok", points=len(points), models=len(models), stored_hours=len(stored))
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write(text + "\n")
    print(text)


def write_summary(data_dir: Path, data: dict, now: datetime, keep_days: int = 14) -> None:
    """summary.json whole or not at all (os.replace), and the line added to
    summary_history.jsonl, which keeps only the last `keep_days` days."""
    line = json.dumps(data, ensure_ascii=False)
    tmp = data_dir / "summary.json.tmp"
    tmp.write_text(line + "\n", encoding="utf-8")
    os.replace(tmp, data_dir / "summary.json")
    history = data_dir / "summary_history.jsonl"
    cutoff = (now - timedelta(days=keep_days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    kept = []
    if history.exists():
        for old in history.read_text(encoding="utf-8").splitlines():
            try:
                if json.loads(old).get("time", "") >= cutoff:
                    kept.append(old)
            except ValueError:
                continue  # a broken line is dropped, not carried on
    tmp = data_dir / "summary_history.jsonl.tmp"
    tmp.write_text("".join(l + "\n" for l in kept + [line]), encoding="utf-8")
    os.replace(tmp, history)


if __name__ == "__main__":
    main()
