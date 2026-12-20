"""Checks the jobs' call totals against the free limits of the outside services.

Used by scripts/budget_check.py with the rows from usage.budget(). Warns at
70 % of a limit and raises an alert at 85 %, both for the busiest recent day
and for the month as projected from the last week, and says how many days
are left at the current growth.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

# Free limits: Open-Meteo's non-commercial API (open-meteo.com/en/pricing),
# the free Copernicus Data Space account (about 10,000 Sentinel Hub requests and
# 10,000 processing units a month) and Cloudflare's free Workers plan (100,000 Worker requests a day for
# the whole account; D1 100,000 rows written and 5 million read a day; R2
# 1 million class A and 10 million class B operations a month).
LIMITS = {
    "open-meteo": {"day": 10_000, "month": 300_000},
    "copernicus": {"month": 10_000},
    "copernicus-units": {"month": 10_000},
    "cloudflare-workers": {"day": 100_000},
    "cloudflare-d1-writes": {"day": 100_000},
    "cloudflare-d1-reads": {"day": 5_000_000},
    "cloudflare-r2-writes": {"month": 1_000_000},
    "cloudflare-r2-reads": {"month": 10_000_000},
}
# R2's free operations count per billing period, which for this account runs from the 10th
# to the 10th (Cloudflare dashboard, R2 usage "November 10 - December 10", seen 29 Nov 2026).
PERIOD_START_DAY = {"cloudflare-r2-writes": 10, "cloudflare-r2-reads": 10}
# R2 storage: 10 GB free (as MB here, so the figures read well).
R2_STORAGE_MB = 10_000

# Limits over a sliding window (decision 0077): Open-Meteo publishes no reset time, so its
# hour and day are also checked as any 60 minutes and any 24 hours, from the Pi's call log.
WINDOWS = {"open-meteo": {"hour": (3600, 5_000), "24h": (86400, 10_000)}}
WINDOW_TEXT = {"hour": "busiest 60 minutes", "24h": "busiest 24 hours"}
# Open-Meteo's hour runs up to the publisher's own limits (decision 0128): above 4,000 only places in
# use load, 4,500 stops it. So its warning starts at 80 % and its alert at 90 % instead of 70 / 85 %.
WINDOW_LEVELS = {("open-meteo", "hour"): (0.80, 0.90)}
# Reported only since 29 Nov 2026 (#684): left out until the first run reports units.
OPTIONAL = {"copernicus-units"}
WARN = 0.70
ALERT = 0.85
LEVELS = ("ok", "warn", "alert")


# Names for people (budget_latest.json, the Pi's RowFrog tile).
NAMES = {
    "open-meteo": "Weather API (Open-Meteo)",
    "copernicus": "Satellite pictures (Copernicus)",
    "copernicus-units": "Satellite processing units (Copernicus)",
    "cloudflare-workers": "Worker requests",
    "cloudflare-d1-writes": "D1 rows written",
    "cloudflare-d1-reads": "D1 rows read",
    "cloudflare-r2-writes": "R2 writes (class A)",
    "cloudflare-r2-reads": "R2 reads (class B)",
    "cloudflare-r2-storage": "R2 storage (MB)",
}


@dataclass(frozen=True)
class Finding:
    service: str
    level: str  # ok, warn, alert
    text: str
    # For a limit check: "day" (busiest of the last 7 full days) or "month" (projected),
    # with the calls and the limit they are measured against. Empty for other findings.
    period: str = ""
    used: float = 0.0
    limit: int = 0


def _level(share: float, warn: float = WARN, alert: float = ALERT) -> str:
    return "alert" if share >= alert else "warn" if share >= warn else "ok"


def per_day(rows: list[dict], service: str) -> dict[date, float]:
    totals: dict[date, float] = {}
    for r in rows:
        if r["service"] == service:
            d = date.fromisoformat(r["day"])
            totals[d] = totals.get(d, 0.0) + float(r["calls"])
    return totals


def check(rows: list[dict], today: date) -> list[Finding]:
    findings = []
    for service, limits in LIMITS.items():
        totals = per_day(rows, service)
        if (service.startswith("cloudflare") or service in OPTIONAL) and not totals:
            continue  # read from Cloudflare, or not reported yet; budget_check says when Cloudflare failed
        complete = [today - timedelta(days=i) for i in range(1, 8)]  # the last 7 full days
        last7 = [totals.get(d, 0.0) for d in complete]
        prev7 = [totals.get(today - timedelta(days=i), 0.0) for i in range(8, 15)]
        if not any(totals.get(today - timedelta(days=i)) for i in range(0, 3)):
            findings.append(Finding(service, "warn", f"{service}: no calls reported for 2 days. Is the usage counter set up and the job running?"))
            continue
        avg = sum(last7) / 7
        if "day" in limits:
            busiest = max(last7)
            share = busiest / limits["day"]
            findings.append(Finding(
                service, _level(share),
                f"{service}: busiest day of the last week {busiest:,.0f} calls = {share:.0%} of {limits['day']:,} a day.",
                "day", busiest, limits["day"],
            ))
            growth = (avg - sum(prev7) / 7) / 7 if any(prev7) else 0.0
            room = ALERT * limits["day"] - avg
            if growth > 0 and room > 0:
                findings.append(Finding(
                    service, "ok" if room / growth > 60 else "warn",
                    f"{service}: growing by about {growth:,.0f} calls a day each day; {ALERT:.0%} of the daily limit in about {room / growth:,.0f} days.",
                ))
        if "month" in limits:
            first, end = month_period(today, PERIOD_START_DAY.get(service, 1))
            so_far = sum(v for d, v in totals.items() if first <= d < today)
            projected = so_far + avg * (end - today).days
            share = projected / limits["month"]
            what = "this month" if first.day == 1 else f"this period ({first.isoformat()} to {(end - timedelta(days=1)).isoformat()})"
            findings.append(Finding(
                service, _level(share),
                f"{service}: {what} projected {projected:,.0f} calls = {share:.0%} of {limits['month']:,} a month.",
                "month", projected, limits["month"],
            ))
    return findings


def month_period(today: date, start_day: int = 1) -> tuple[date, date]:
    """The monthly period that holds `today`: its first day and the day after its last."""
    first = today.replace(day=start_day) if today.day >= start_day else _month_shift(today, -1).replace(day=start_day)
    return first, _month_shift(first, 1)


def _month_shift(d: date, n: int) -> date:
    y, m = divmod(d.month - 1 + n, 12)
    year, month = d.year + y, m + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


def storage_finding(storage: dict | None) -> Finding | None:
    """R2's stored size against its free 10 GB (None: not read)."""
    if not storage:
        return None
    mb = storage["bytes"] / 1_000_000
    share = mb / R2_STORAGE_MB
    return Finding(
        "cloudflare-r2-storage", _level(share),
        f"cloudflare-r2-storage: {mb:,.1f} MB in {storage['objects']:,} files on {storage['day']} = {share:.0%} of {R2_STORAGE_MB / 1000:,.0f} GB.",
        "month", mb, R2_STORAGE_MB,
    )


def run_calls(entries: list[dict], service: str) -> list[tuple[datetime, datetime, float]]:
    """(start, end, calls) of each run in the Pi's call log entries (call_log day files) with calls to `service`.
    A run without its start (before decision 0074) counts as starting when it ended."""
    out = []
    for e in entries:
        calls = sum(float(l.get("calls") or 0) for l in e.get("lines") or [] if l.get("service") == service)
        if calls <= 0:
            continue
        try:
            end = datetime.fromisoformat(str(e["time"]).replace("Z", "+00:00"))
            start = datetime.fromisoformat(str((e.get("info") or {}).get("start") or e["time"]).replace("Z", "+00:00"))
        except (KeyError, ValueError):
            continue
        out.append((min(start, end), end, calls))
    return sorted(out)


def calls_since(entries: list[dict], service: str, since: datetime) -> float:
    """The calls of the runs that ended at or after `since`, each run whole (as busiest_window counts them)."""
    return sum(calls for _, end, calls in run_calls(entries, service) if end >= since)


def busiest_window(runs: list[tuple[datetime, datetime, float]], seconds: int) -> tuple[float, datetime | None]:
    """The most calls in any `seconds` long window, and where it starts. A run counts whole in every
    window it touches (its calls are not known by the minute), so this is never too low."""
    best, at = 0.0, None
    span = timedelta(seconds=seconds)
    # Sliding a window later only adds runs until one drops out at its end: so the busiest
    # window starts where some run ends.
    for _, end, _ in runs:
        total = sum(c for s, e, c in runs if s < end + span and e >= end)
        if total > best:
            best, at = total, end
    return best, at


def window_check(entries: list[dict], now: datetime, days: int = 7) -> list[Finding]:
    """Each sliding-window limit against the runs of the last `days` days."""
    findings = []
    since = now - timedelta(days=days)
    for service, windows in WINDOWS.items():
        runs = [r for r in run_calls(entries, service) if r[1] >= since]
        if not runs:
            continue
        for period, (seconds, limit) in windows.items():
            used, at = busiest_window(runs, seconds)
            share = used / limit
            when = at.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC") if at else ""
            findings.append(Finding(
                service, _level(share, *WINDOW_LEVELS.get((service, period), (WARN, ALERT))),
                f"{service}: {WINDOW_TEXT[period]} of the last {days} days {used:,.0f} calls (window from {when}) = {share:.0%} of {limit:,}.",
                period, used, limit,
            ))
    return findings


def daily(rows: list[dict]) -> dict[str, dict[str, float]]:
    """The calls per day of each service with a limit: {service: {"YYYY-MM-DD": calls}}."""
    out: dict[str, dict[str, float]] = {}
    for service in LIMITS:
        totals = per_day(rows, service)
        if totals:
            out[service] = {d.isoformat(): round(v, 2) for d, v in sorted(totals.items())}
    return out


def worst(findings: list[Finding]) -> str:
    return max((f.level for f in findings), key=LEVELS.index, default="ok")


def report(findings: list[Finding], today: date) -> str:
    marks = {"ok": "OK", "warn": "Warning", "alert": "ALERT"}
    lines = [f"# Usage limits, {today.isoformat()}", "", f"Overall: **{marks[worst(findings)]}**", ""]
    lines += [f"- {marks[f.level]}: {f.text}" for f in findings]
    lines += [
        "",
        f"Warning from {WARN:.0%} of a limit, alert from {ALERT:.0%}. Next steps when it rises: "
        "refresh unused clubs less often, or take Open-Meteo's paid plan (see the regional weather models doc); "
        "for Cloudflare, count each club once an hour instead of on every load, or take Workers Paid.",
    ]
    return "\n".join(lines)


def summary(findings: list[Finding] | None, now: datetime) -> dict:
    """The check's numbers as data (budget_latest.json on the Pi, read by its RowFrog tile).
    `findings` None: the usage counter did not answer."""
    services = [
        {"key": f.service, "name": NAMES.get(f.service, f.service), "period": f.period,
         "used": round(f.used), "limit": f.limit, "share": round(f.used / f.limit, 4), "level": f.level, "unit": "calls"}
        for f in findings or [] if f.period
    ]
    notes = [{"key": f.service, "level": f.level, "text": f.text} for f in findings or [] if not f.period and f.level != "ok"]
    if findings is None:
        notes.append({"key": "usage-counter", "level": "warn", "text": "The usage counter did not answer, or RW_USAGE_KEY is not set."})
    level = worst(findings or []) if findings is not None else "warn"
    return {
        "version": 1,
        "time": now.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "level": level,
        "warn_from": WARN,
        "alert_from": ALERT,
        "services": services,
        "notes": notes,
    }
