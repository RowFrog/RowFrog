#!/usr/bin/env python3
"""Compare our river gauges with PEGELONLINE, for the weekly health check
(owner 18 Dec 2026).

Usage (from the repository root, after `pip install -e backend`):
    python3 scripts/river_gauge_compare.py                    # one read-only call to PEGELONLINE
    python3 scripts/river_gauge_compare.py --stations FILE    # a saved stations.json instead

It reads data/river-gauges.json and PEGELONLINE's station list (one call for
all stations, with series, current values and remarks) and lists:

  - our gauges PEGELONLINE no longer has;
  - series (W, Q, VA) added or gone since the survey;
  - a low-water discharge limit (qMinCm, from the station remark) that is new,
    changed or gone;
  - discharge (Q) whose newest value is over STALE_HOURS older than the newest level;
  - gauges below their limit now, where a missing Q is expected (for information).

Exits 1 when something differs (a limit below which Q is missing does not
count), so a change can become a small PR to the gauge file.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

from rowfrog import river

PEGELONLINE = "https://www.pegelonline.wsv.de/webservices/rest-api/v2/stations.json"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; RowFrog/0.1; +https://github.com/RowFrog/RowFrog)"}
PATH = Path(__file__).resolve().parents[1] / "data" / "river-gauges.json"
STALE_HOURS = river.MAX_AGE.total_seconds() / 3600  # the publisher stops using Q this old


def ours_by_gauge(gauges: dict) -> dict[str, dict]:
    """Our gauges by uuid, with the clubs that use each."""
    found = {}
    for club_id, g in gauges.get("clubs", {}).items():
        if g.get("network") != "pegelonline":
            continue
        entry = found.setdefault(g["id"], {"name": g["name"], "series": set(g.get("series", ())), "qMinCm": g.get("qMinCm"), "clubs": []})
        entry["clubs"].append(club_id)
    return found


def _current(station: dict, series: str) -> dict | None:
    for t in station.get("timeseries", []):
        if t.get("shortname") == series:
            return t.get("currentMeasurement") or {}
    return None


def compare(gauges: dict, stations: list[dict]) -> tuple[list[str], list[str]]:
    """(differences, notes): differences mean the gauge file or the publisher may need a change."""
    by_id = {s["uuid"]: s for s in stations}
    diffs, notes = [], []
    for uuid, ours in sorted(ours_by_gauge(gauges).items(), key=lambda kv: kv[1]["name"]):
        name, clubs = ours["name"], len(ours["clubs"])
        s = by_id.get(uuid)
        if s is None:
            diffs.append(f"{name}: gone from PEGELONLINE ({clubs} clubs)")
            continue
        live = {t["shortname"] for t in s.get("timeseries", []) if t.get("shortname") in ("W", "Q", "VA")}
        limit = river.q_min_from_remark(s.get("remark"))
        w = (_current(s, "W") or {}).get("value")
        below = limit is not None and w is not None and w < limit
        for series in sorted(ours["series"] - live):
            if series == "Q" and below:
                notes.append(f"{name}: no Q now, level {w:g} cm below {limit:g} cm, as expected ({clubs} clubs)")
            else:
                diffs.append(f"{name}: series {series} gone ({clubs} clubs)")
        for series in sorted(live - ours["series"]):
            diffs.append(f"{name}: new series {series} ({clubs} clubs)")
        if limit != ours["qMinCm"]:
            diffs.append(f"{name}: discharge limit {ours['qMinCm']} -> {limit} cm (remark: {s.get('remark')!r})")
        elif below and "Q" in live:
            notes.append(f"{name}: level {w:g} cm below {limit:g} cm, Q still served")
        q, w_at = _current(s, "Q"), (_current(s, "W") or {}).get("timestamp")
        if q and q.get("timestamp") and w_at and "Q" in ours["series"]:
            behind = datetime.fromisoformat(w_at) - datetime.fromisoformat(q["timestamp"])
            if behind > timedelta(hours=STALE_HOURS):
                diffs.append(f"{name}: newest Q {behind.total_seconds() / 3600:.0f} h older than the level ({clubs} clubs)")
    return diffs, notes


def main() -> int:
    gauges = json.loads(PATH.read_text(encoding="utf-8"))
    if "--stations" in sys.argv:
        stations = json.loads(Path(sys.argv[sys.argv.index("--stations") + 1]).read_text(encoding="utf-8"))
    else:
        import httpx

        resp = httpx.get(PEGELONLINE, params={"includeTimeseries": "true", "includeCurrentMeasurement": "true"},
                         headers=HEADERS, timeout=120)
        resp.raise_for_status()
        stations = resp.json()
    diffs, notes = compare(gauges, stations)
    print(f"{len(ours_by_gauge(gauges))} gauges compared with {len(stations)} PEGELONLINE stations")
    for line in diffs:
        print("  DIFFERS:", line)
    for line in notes:
        print("  note:", line)
    if not diffs:
        print("  no differences")
    return 1 if diffs else 0


if __name__ == "__main__":
    sys.exit(main())
