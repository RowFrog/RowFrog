#!/usr/bin/env python3
"""Daily check of the outside services' call totals against their free limits.

Usage (from the repository root, after `pip install -e backend`, with RW_USAGE_KEY set,
and CLOUDFLARE_API_TOKEN / CLOUDFLARE_ACCOUNT_ID for the Cloudflare figures;
on the Pi the report also lists the sizes of the published files, see published_sizes):
    python3 scripts/budget_check.py OUT.md

Writes the report to OUT.md (and the job summary on GitHub), the same numbers as
data to OUT.json next to it (for the Pi's RowFrog tile, see limits.summary), and
exits with 2 when something needs attention (warning or alert), else 0.
"""

from __future__ import annotations

import atexit
import json
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import NamedTuple

from rowfrog import call_costs, call_log, cloudflare_usage, limits, published_sizes, source_status, timing, usage


def main() -> int:
    _start_records()
    out = Path(sys.argv[1])
    now = datetime.now(UTC)
    today = now.date()
    rows = usage.budget(days=35)
    limits_part = _limits_part(rows, today, now)
    text = limits_part.text
    # The sizes a phone downloads, for the data-per-user estimate (Pi only: its published folder).
    published = published_sizes.folder()
    if published:
        text += published_sizes.report(published_sizes.measure(published))
    # Calls by category (decision 0069): the jobs' lines from the counter, the app side from Cloudflare.
    lines = usage.calls(days=8) if rows is not None else None
    app = cloudflare_usage.app_requests(today - timedelta(days=1))
    text += "\n" + call_costs.report(lines, today, app)
    if app:
        post = call_costs.app_post(app, today - timedelta(days=1))
        if post["lines"]:
            usage.report_lines(post)
    out.write_text(text + "\n", encoding="utf-8")
    _write_summaries(out, rows, limits_part, text, now)
    # For the Pi's RowFrog tile, next to budget_latest.json (written whole; decision 0100).
    write_json(out.parent / "call_costs_latest.json", call_costs.summary(lines, today, now, app))
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write(text + "\n")
    print(text)
    call_log.run_info("ok", level=limits_part.level)
    call_log.finish()
    return 2 if limits_part.level != "ok" else 0


def _start_records() -> None:
    """What the requests say about each service (sources_status.json, only where SOURCES_STATUS is set:
    the Pi), and the run's wall, CPU, peak memory and disk, one row in timing/budget-check_YYYY-MM.csv
    next to sources_status.json (the Pi), as the forecast run's timing rows (decision 0098)."""
    source_status.start("budget-check")
    call_log.start("budget-check")
    recorder = source_status.RECORDER
    timing.start("budget-check", recorder.path.parent / "timing" if recorder else None)
    atexit.register(timing.finish)


class LimitsPart(NamedTuple):
    """The report's limits part, its worst level, the findings and every limited service's rows."""

    text: str
    level: str
    findings: list | None
    all_rows: list | None


def _limits_part(rows: list | None, today, now: datetime) -> LimitsPart:
    """Checks the counter's rows (None: it did not answer) and Cloudflare's figures against the limits."""
    if rows is None:
        text = f"# Usage limits, {today.isoformat()}\n\nThe usage counter did not answer, or RW_USAGE_KEY is not set."
        return LimitsPart(text, "warn", None, None)
    cloudflare = cloudflare_usage.daily(today)
    r2 = cloudflare_usage.r2_daily(today)
    all_rows = rows + (cloudflare or []) + (r2 or [])
    findings = limits.check(all_rows, today)
    # Open-Meteo's hour and day as any 60 minutes and any 24 hours, from the Pi's call log (decision 0077).
    findings += limits.window_check(call_log.recent_entries(call_log.folder(), today), now)
    stored = limits.storage_finding(cloudflare_usage.r2_storage(today)) if r2 is not None else None
    if stored:
        findings.append(stored)
    if cloudflare is None:
        findings.append(limits.Finding("cloudflare", "warn", "cloudflare: Worker and D1 figures could not be read (token or analytics answer)."))
    if r2 is None:
        findings.append(limits.Finding("cloudflare-r2", "warn", "cloudflare-r2: R2 figures could not be read; the log line \"Cloudflare R2 analytics\" says why."))
    return LimitsPart(limits.report(findings, today), limits.worst(findings), findings, all_rows)


def _write_summaries(out: Path, rows: list | None, part: LimitsPart, text: str, now: datetime) -> None:
    """The numbers as data next to the report (OUT.json, for the Pi's tile) and, when the counter
    answered, the same report for the Costs page (api.rowfrog.com/costs), kept 120 days."""
    summary_data = limits.summary(part.findings, now)
    # Each limited service's figures per day (last 35 days), for the Costs page's "Limits over time":
    # Cloudflare's come only from here (decision 0075).
    if rows is not None:
        summary_data["daily"] = limits.daily(part.all_rows)
    write_json(out.with_suffix(".json"), summary_data)
    if rows is not None:
        today = now.date()
        usage.report_budget({"kind": "budget", "day": today.isoformat(), "time": summary_data["time"], "summary": summary_data, "markdown": text})


def write_json(path: Path, data: dict) -> None:
    """Whole or not at all: a reader never sees half a file."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


if __name__ == "__main__":
    sys.exit(main())
