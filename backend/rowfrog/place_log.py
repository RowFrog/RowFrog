"""What each club and lake costs, per UTC day (decision 0076).

The forecast run notes every club and lake whose weather it loaded fresh, with its
weight: a club's share of its launch point (clubs at one point share it, #680) and
a lake's number of grid points. At the end of the run the run's own Open-Meteo calls
for club weather (club-48h and sleet) and for lake views (lake-views) are split over
those places by weight. So a place's calls are a calculated share, not a measurement:
one request carries many points.

The shares are added up on the Pi in one file per UTC day (places-YYYY-MM-DD.json in
the call-log folder, written whole). The first run after a UTC day ended sends that
day's file to the usage counter in one POST (/places, D1 table "places"); a file the
counter did not take is sent again by the next run. About 990 rows a day: sending
after every run instead would be about 47,000 writes a day.

Outlook, UV, daily-mean and other-model calls are not split per place yet.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

CLUB_CATEGORIES = ("club-48h", "sleet")
LAKE_CATEGORIES = ("lake-views",)
KEEP_SENT_DAYS = 35     # sent day files stay this long on the Pi
SEND_MAX_DAYS = 100     # unsent files older than this are no longer sent (the counter takes 120 days)

# (kind, id) -> {"used": bool, "weight": float}; this run's fresh places.
_RUN: dict[tuple[str, str], dict] = {}


def start() -> None:
    _RUN.clear()


def note(kind: str, place_id: str, used: bool, weight: float) -> None:
    """A place whose weather this run loaded fresh: kind "club" or "lake"."""
    entry = _RUN.setdefault((kind, place_id), {"used": False, "weight": 0.0})
    entry["used"] = entry["used"] or used
    entry["weight"] += weight


def shares(lines: list[dict]) -> list[dict]:
    """This run's places with their share of the run's Open-Meteo calls."""
    calls = {
        "club": sum(l["calls"] for l in lines if l["service"] == "open-meteo" and l["category"] in CLUB_CATEGORIES),
        "lake": sum(l["calls"] for l in lines if l["service"] == "open-meteo" and l["category"] in LAKE_CATEGORIES),
    }
    weights = {k: sum(e["weight"] for (kind, _), e in _RUN.items() if kind == k) for k in calls}
    out = []
    for (kind, place_id), e in sorted(_RUN.items()):
        share = calls[kind] * e["weight"] / weights[kind] if weights[kind] else 0.0
        out.append({"kind": kind, "id": place_id, "used": e["used"], "fresh": 1,
                    "points": round(e["weight"], 4), "calls": round(share, 4)})
    return out


def _write_whole(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="." + path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump(data, out, ensure_ascii=False, separators=(",", ":"))
            out.write("\n")
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, path)
    except BaseException:
        with_tmp = Path(tmp)
        if with_tmp.exists():
            with_tmp.unlink()
        raise


def _read(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) and isinstance(data.get("places"), dict) else None
    except (OSError, ValueError):
        return None


def add_to_day(base: Path, day: date, rows: list[dict]) -> Path:
    """Adds this run's shares to the day's file."""
    path = base / f"places-{day.isoformat()}.json"
    data = _read(path) or {"day": day.isoformat(), "sent": False, "places": {}}
    for r in rows:
        key = f"{r['kind']}/{r['id']}"
        p = data["places"].setdefault(key, {"kind": r["kind"], "id": r["id"], "used": False, "fresh": 0, "points": 0.0, "calls": 0.0})
        p["used"] = p["used"] or r["used"]
        p["fresh"] += r["fresh"]
        p["points"] = round(p["points"] + r["points"], 4)
        p["calls"] = round(p["calls"] + r["calls"], 4)
    data["sent"] = False if rows else data.get("sent", False)
    _write_whole(path, data)
    return path


def send_finished_days(base: Path, today: date, client=None) -> list[str]:
    """Sends every unsent day file before today (UTC); returns the days sent. Old sent files are removed."""
    from . import usage

    sent = []
    for path in sorted(base.glob("places-*.json")):
        try:
            day = date.fromisoformat(path.stem.removeprefix("places-"))
        except ValueError:
            continue
        data = _read(path)
        if data is None:
            continue
        if data.get("sent"):
            if day < today - timedelta(days=KEEP_SENT_DAYS):
                path.unlink(missing_ok=True)
            continue
        if day >= today or day < today - timedelta(days=SEND_MAX_DAYS):
            continue
        post = {"day": day.isoformat(), "places": list(data["places"].values())}
        if usage.report_places(post, client):
            data["sent"] = True
            _write_whole(path, data)
            sent.append(day.isoformat())
        else:
            break  # the counter does not answer: the next run tries again
    return sent


def finish(lines: list[dict], base: Path | None, now: datetime, client=None) -> None:
    """At the end of the forecast run: adds the run's shares to today's file, sends finished days. Never raises."""
    try:
        rows = shares(lines)
        _RUN.clear()
        if base is None:
            return
        today = now.astimezone(timezone.utc).date()
        add_to_day(base, today, rows)
        from . import usage

        if usage.has_key():
            days = send_finished_days(base, today, client)
            if days:
                print(f"  places: sent {', '.join(days)} to the usage counter")
    except Exception as e:  # bookkeeping must never stop a job
        print(f"  places not kept: {e!r}", file=sys.stderr)
