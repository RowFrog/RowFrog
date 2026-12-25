"""The daily "Calls by category" table and summary (decision 0069).

scripts/budget_check.py reads the usage counter's call lines (usage.calls(),
written by call_log.py) and the app side (cloudflare_usage.app_requests), and
this module turns them into a Markdown table for the report and a small JSON
summary for the Pi's RowFrog tile (call_costs_latest.json next to
budget_latest.json). The tile reads only this summary, never the raw lines,
so their format can change.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from . import call_log
from .cloudflare_usage import MONITOR_KINDS

VERSION = 1
TOP = 6  # Open-Meteo categories in the summary


def _day(rows: list[dict], day: date) -> list[dict]:
    return [r for r in rows if r["day"] == day.isoformat()]


def _sum(rows: list[dict]) -> dict[tuple[str, str, str, str], dict]:
    """By (service, category, part, job), adding the days."""
    out: dict[tuple[str, str, str, str], dict] = {}
    for r in rows:
        key = (r["service"], r["category"], r["part"], r["job"])
        line = out.setdefault(key, {"requests": 0, "failed": 0, "offline": 0, "points": 0, "calls": 0.0, "variables": "",
                                    "bytes_in": 0})
        for k in ("requests", "failed", "offline", "points", "bytes_in"):
            line[k] += int(r.get(k) or 0)
        line["calls"] += float(r.get("calls") or 0)
        line["variables"] = r.get("variables") or line["variables"]
    return out


def report(rows: list[dict] | None, today: date, app: dict[str, int] | None = None) -> str:
    """The table for yesterday (the last full day), with the 7-day average beside it."""
    yesterday = today - timedelta(days=1)
    lines = ["", f"## Calls by category, {yesterday.isoformat()} (UTC)", ""]
    if rows is None:
        return "\n".join(lines + ["The usage counter's call lines could not be read."])
    rows = call_log.summary_lines(rows)
    day = _sum(_day(rows, yesterday))
    week_rows = [r for r in rows if yesterday - timedelta(days=6) <= date.fromisoformat(r["day"]) <= yesterday]
    week = _sum(week_rows)
    days_seen = len({r["day"] for r in week_rows}) or 1
    if not day and not week:
        lines.append("No call lines yet (they start with the first run after decision 0069).")
    else:
        lines += [
            "| Service | Category | Part | Job | Calls | Requests | MB in | Failed | Points | 7-day avg calls | Variables |",
            "|---|---|---|---|---:|---:|---:|---:|---:|---:|---|",
        ]
        keys = sorted(set(day) | set(week), key=lambda k: (k[0], -(day.get(k) or {}).get("calls", 0), -(day.get(k) or {}).get("requests", 0), k))
        for key in keys:
            d = day.get(key) or {"requests": 0, "failed": 0, "offline": 0, "points": 0, "calls": 0.0, "variables": "",
                                 "bytes_in": 0}
            w = week.get(key) or {"calls": 0.0, "variables": ""}
            failed = f"{d['failed']}" + (f" ({d['offline']} offline)" if d["offline"] else "")
            variables = (d["variables"] or w["variables"]).replace(",", ", ")
            lines.append(
                f"| {key[0]} | {key[1]} | {key[2]} | {key[3]} | {d['calls']:,.1f} | {d['requests']:,} | {_mb(d['bytes_in'])} | {failed} | "
                f"{d['points']:,} | {w['calls'] / days_seen:,.1f} | {variables} |"
            )
        om = [v for k, v in day.items() if k[0] == "open-meteo"]
        if om:
            total = sum(v["calls"] for v in om)
            used = sum(v["calls"] for k, v in day.items() if k[0] == "open-meteo" and k[2] == "used")
            lines += ["", f"Open-Meteo: {total:,.1f} calls, {used / total:.0%} for used clubs and lakes." if total else ""]
        lines += ["", "Calls are Open-Meteo's own count (1 per point and 10 variables); other services have requests only. "
                  "MB in: what the answers brought, as it crossed the network (lines from before the byte count show 0). "
                  "\"offline\": failed while the Pi's network was down."]
    if app is not None:
        lines += ["", f"### App side, {yesterday.isoformat()}", "", "| Kind | Requests |", "|---|---:|"]
        lines += [f"| {k} | {n:,} |" for k, n in sorted(app.items(), key=lambda kv: -kv[1])]
    else:
        lines += ["", "App side: could not be read (CLOUDFLARE_API_TOKEN with zone analytics, CLOUDFLARE_ZONE_ID)."]
    return "\n".join(lines)


def _mb(n: int) -> str:
    return f"{n / 1e6:,.1f}"


def summary(rows: list[dict] | None, today: date, now: datetime, app: dict[str, int] | None = None) -> dict:
    """call_costs_latest.json: yesterday's calls per service, Open-Meteo's top categories and used share."""
    yesterday = today - timedelta(days=1)
    body: dict = {"version": VERSION, "time": now.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                  "day": yesterday.isoformat(), "ok": rows is not None, "services": [], "open_meteo": None, "app": app}
    if rows is None:
        return body
    day = _sum(_day(call_log.summary_lines(rows), yesterday))
    services: dict[str, dict] = {}
    for (service, _category, _part, _job), v in day.items():
        s = services.setdefault(service, {"key": service, "calls": 0.0, "requests": 0, "failed": 0, "bytes_in": 0})
        s["calls"] += v["calls"]
        s["bytes_in"] += v["bytes_in"]
        s["requests"] += v["requests"]
        s["failed"] += v["failed"]
    body["services"] = [{**s, "calls": round(s["calls"], 1)} for s in sorted(services.values(), key=lambda s: (-s["calls"], -s["requests"]))]
    om = {k: v for k, v in day.items() if k[0] == "open-meteo"}
    total = sum(v["calls"] for v in om.values())
    if om:
        by_category: dict[str, float] = {}
        for (_, category, _, _), v in om.items():
            by_category[category] = by_category.get(category, 0.0) + v["calls"]
        top = sorted(by_category.items(), key=lambda kv: -kv[1])[:TOP]
        used = sum(v["calls"] for k, v in om.items() if k[2] == "used")
        other = sum(v["calls"] for k, v in om.items() if k[2] == "other")
        body["open_meteo"] = {
            "calls": round(total, 1),
            "top": [{"category": c, "calls": round(n, 1), "share": round(n / total, 4) if total else 0.0} for c, n in top],
            "used_share": round(used / total, 4) if total else 0.0,
            "other_share": round(other / total, 4) if total else 0.0,
        }
    return body


def app_post(app: dict[str, int], day: date) -> dict:
    """The app side as call lines for the counter (job "app"), sent once a day; sent again, not added twice."""
    # The Pi pages are not our API: their own service "monitor", one category per address, so
    # they never add to rowfrog-api's figures.
    lines = [{"service": "monitor" if kind in MONITOR_KINDS else "rowfrog-api", "category": kind,
              "part": "all", "requests": n, "failed": 0, "offline": 0, "points": 0, "calls": 0.0, "variables": ""}
             for kind, n in sorted(app.items()) if n]
    return {"run": f"app-{day.isoformat()}", "job": "app", "day": day.isoformat(), "lines": lines}
