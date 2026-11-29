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

import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from rowfrog import call_costs, call_log, cloudflare_usage, limits, published_sizes, source_status, usage


def main() -> int:
    # What the requests say about each service (sources-status.json, only where SOURCES_STATUS is set: the Pi).
    source_status.start("budget-check")
    call_log.start("budget-check")
    out = Path(sys.argv[1])
    now = datetime.now(timezone.utc)
    today = now.date()
    findings = None
    rows = usage.budget(days=35)
    if rows is None:
        text = f"# Usage limits, {today.isoformat()}\n\nThe usage counter did not answer, or RW_USAGE_KEY is not set."
        level = "warn"
    else:
        cloudflare = cloudflare_usage.daily(today)
        r2 = cloudflare_usage.r2_daily(today)
        findings = limits.check(rows + (cloudflare or []) + (r2 or []), today)
        # Open-Meteo's hourly limit from the job runs (decision 0074), R2's storage from Cloudflare.
        findings += limits.check_hours(usage.runs(days=8), today)
        storage = cloudflare_usage.r2_storage(today)
        findings += limits.check_storage(storage)
        if cloudflare is None:
            findings.append(limits.Finding("cloudflare", "warn", "cloudflare: Worker and D1 figures could not be read (token or analytics answer)."))
        if r2 is None:
            findings.append(limits.Finding("cloudflare-r2", "warn", "cloudflare-r2: R2 figures could not be read; the log line \"Cloudflare R2 analytics\" says why."))
        if storage is None and cloudflare is not None:
            findings.append(limits.Finding("cloudflare-r2-storage", "warn", "cloudflare-r2-storage: R2 storage could not be read; the log line \"Cloudflare R2 storage\" says why."))
        text = limits.report(findings, today)
        level = limits.worst(findings)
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
    summary_data = limits.summary(findings, now)
    # Each limited service's figures per day (last 35 days), for the Costs page's "Limits over time":
    # Cloudflare's come only from here (decision 0075).
    if rows is not None:
        summary_data["daily"] = limits.daily(rows + (cloudflare or []) + (r2 or []))
    write_json(out.with_suffix(".json"), summary_data)
    # The same report for the Costs page (api.rowfrog.com/costs): limits next to the calls, kept 120 days.
    if rows is not None:
        usage.report_budget({"kind": "budget", "day": today.isoformat(), "time": summary_data["time"], "summary": summary_data, "markdown": text})
    # For the Pi's RowFrog tile, next to budget-latest.json (written whole).
    write_json(out.parent / "call-costs-latest.json", call_costs.summary(lines, today, now, app))
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write(text + "\n")
    print(text)
    call_log.run_info("ok", level=level)
    call_log.finish()
    return 2 if level != "ok" else 0


def write_json(path: Path, data: dict) -> None:
    """Whole or not at all: a reader never sees half a file."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


if __name__ == "__main__":
    sys.exit(main())
