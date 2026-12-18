"""Apple Silicon probe report (plan row 26): the Xcode 26 and iOS 18 info jobs
on Intel runners (every CI run) next to the same jobs on Apple Silicon (the
runs apple-silicon-probe.yml starts). Per job and runner type: runs, green,
red, cancelled (no runner among them), median and longest queue wait, median
and longest duration. Queue wait = job started_at minus job created_at.

Run: python3 scripts/probes/runner_probe_report.py --since 2026-12-07
(reads GitHub through `gh api`; tests pass their own fetch). Results go to the
owner before any job moves (owner, 2026-12-04)."""

import argparse
import json
import statistics
import subprocess
import sys
from datetime import datetime

REPO = "RowFrog/RowFrog"
JOBS = ("ios (Xcode 26)", "ios (iOS 18)")


def gh(path: str) -> dict:
    out = subprocess.run(["gh", "api", path], check=True, capture_output=True, text=True).stdout
    return json.loads(out)


def minutes(start: str | None, end: str | None) -> float | None:
    if not start or not end:
        return None
    return (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds() / 60


def kind(labels: list[str]) -> str:
    """'Apple Silicon' or 'Intel' from the job's runner labels."""
    return "Intel" if any(label.endswith("-intel") for label in labels) else "Apple Silicon"


def collect(fetch, since: str) -> dict[tuple[str, str], list[dict]]:
    """(job, runner kind) -> one row per finished job: conclusion, wait, took."""
    found: dict[tuple[str, str], list[dict]] = {}
    page = 1
    while True:
        listing = fetch(f"repos/{REPO}/actions/workflows/ci.yml/runs?created=>={since}&status=completed&per_page=100&page={page}")
        runs = listing.get("workflow_runs", [])
        for run in runs:
            for job in fetch(f"repos/{REPO}/actions/runs/{run['id']}/jobs?per_page=100").get("jobs", []):
                if job.get("name") not in JOBS or job.get("conclusion") in (None, "skipped"):
                    continue
                found.setdefault((job["name"], kind(job.get("labels") or [])), []).append({
                    "conclusion": job["conclusion"],
                    "no_runner": job["conclusion"] == "cancelled" and not job.get("runner_name"),
                    "wait": minutes(job.get("created_at"), job.get("started_at")),
                    "took": minutes(job.get("started_at"), job.get("completed_at")),
                })
        if len(runs) < 100:
            return found
        page += 1


def _median_max(values: list[float]) -> str:
    values = [v for v in values if v is not None]
    return f"{statistics.median(values):.1f} / {max(values):.1f}" if values else "-"


def report(found: dict) -> list[str]:
    lines = [
        "| Job | Runner | Runs | Green | Red | Cancelled (no runner) | Wait min, median / longest | Duration min, median / longest |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for (job, runner), rows in sorted(found.items()):
        green = sum(r["conclusion"] == "success" for r in rows)
        red = sum(r["conclusion"] in ("failure", "timed_out") for r in rows)
        cancelled = sum(r["conclusion"] == "cancelled" for r in rows)
        no_runner = sum(r["no_runner"] for r in rows)
        took = [r["took"] for r in rows if r["conclusion"] in ("success", "failure")]
        lines.append(
            f"| {job} | {runner} | {len(rows)} | {green} | {red} | {cancelled} ({no_runner}) "
            f"| {_median_max([r['wait'] for r in rows])} | {_median_max(took)} |"
        )
    return lines


def main(argv=None, fetch=gh) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--since", required=True, help="first day, YYYY-MM-DD")
    args = parser.parse_args(argv)
    print("\n".join(report(collect(fetch, args.since))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
