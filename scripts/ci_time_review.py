"""Reviews the CI time limits against how long the jobs really take (owner,
2026-12-04: "review them on a regular basis"). Reads every timeout-minutes in a
workflow (job and step, matrix values filled in), then the last N finished runs
on main from GitHub, and prints one Markdown table: per job and limited step the
limit, the average and the longest green time, and a flag.

Flags:
- "tight": the longest green run used more than 75 % of the limit, so a slow
  but good run could hit it.
- "loose": the limit is more than 3 times the average (the owner asked for
  about 2 times the usual time), so a hang is held longer than needed.

GitHub keeps run data for 90 days. The recurring-tasks thread runs this monthly
and writes the result into its run-log doc, so the history lasts longer.

Run: python3 scripts/ci_time_review.py [--workflow ci.yml] [--runs 40]
(reads GitHub through `gh api`; tests pass their own fetch)."""

import argparse
import importlib.util
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import yaml

REPO = "RowFrog/RowFrog"
ROOT = Path(__file__).resolve().parent.parent
TIGHT = 0.75
LOOSE = 3.0


def fill_text(text: str, matrix: dict) -> str:
    """A text with each ${{ matrix.x }} filled in."""
    return re.sub(r"\$\{\{\s*matrix\.(\w+)\s*\}\}", lambda m: str(matrix.get(m.group(1), "")), text)


def fill(value, matrix: dict):
    """A timeout-minutes value with ${{ matrix.x }} filled in, as a number."""
    if isinstance(value, str):
        value = re.sub(r"\$\{\{\s*matrix\.(\w+)\s*\}\}", lambda m: str(matrix.get(m.group(1), "")), value)
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def fallback_legs() -> list[dict]:
    """The Intel legs that ci.yml builds at run time (ios-intel job, decision 0122),
    read from scripts/ios_fallback_legs.py so their limits get reviewed too."""
    spec = importlib.util.spec_from_file_location("ios_fallback_legs", ROOT / "scripts" / "ios_fallback_legs.py")
    legs = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(legs)
    return [{"name": f"{name} on Intel", **values} for name, values in legs.INTEL.items()]


def job_names(key: str, job: dict) -> list[tuple[str, dict]]:
    """The names GitHub shows for a job, one per matrix entry, with its values.
    A job's own name (e.g. "ios (${{ matrix.name }})") wins over its key. An
    include built at run time (a ${{ fromJSON(...) }} string) is taken from the
    Intel fallback legs."""
    include = ((job.get("strategy") or {}).get("matrix") or {}).get("include") or []
    if isinstance(include, str):
        include = fallback_legs()
    if not include:
        return [(job.get("name") or key, {})]
    named = job.get("name")
    return [(fill_text(named, entry) if named else f"{key} ({entry.get('name', '')})", entry) for entry in include]


def limits(workflow: dict) -> dict[tuple[str, str], float]:
    """(job, step) -> minutes; step "" is the whole job."""
    found = {}
    for key, job in (workflow.get("jobs") or {}).items():
        for name, matrix in job_names(key, job):
            if (minutes := fill(job.get("timeout-minutes"), matrix)) is not None:
                found[(name, "")] = minutes
            for step in job.get("steps") or []:
                minutes = fill(step.get("timeout-minutes"), matrix)
                if minutes is not None and step.get("name"):
                    found[(name, step["name"])] = minutes
    return found


def minutes_between(start: str | None, end: str | None) -> float | None:
    if not start or not end:
        return None
    return (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds() / 60


def gh(path: str) -> dict:
    out = subprocess.run(["gh", "api", path], check=True, capture_output=True, text=True).stdout
    return json.loads(out)


def green_times(fetch, workflow_file: str, runs: int) -> dict[tuple[str, str], list[float]]:
    """(job, step) -> minutes of each green job or step in the last runs on main."""
    times: dict[tuple[str, str], list[float]] = {}
    listing = fetch(f"repos/{REPO}/actions/workflows/{workflow_file}/runs?branch=main&status=completed&per_page={runs}")
    for run in listing.get("workflow_runs", [])[:runs]:
        jobs = fetch(f"repos/{REPO}/actions/runs/{run['id']}/jobs?per_page=100").get("jobs", [])
        for job in jobs:
            if job.get("conclusion") != "success":
                continue
            if (took := minutes_between(job.get("started_at"), job.get("completed_at"))) is not None:
                times.setdefault((job["name"], ""), []).append(took)
            for step in job.get("steps") or []:
                if step.get("conclusion") != "success":
                    continue
                if (took := minutes_between(step.get("started_at"), step.get("completed_at"))) is not None:
                    times.setdefault((job["name"], step["name"]), []).append(took)
    return times


def flag(limit: float, average: float, longest: float) -> str:
    if longest > TIGHT * limit:
        return "tight"
    if limit > LOOSE * average:
        return "loose"
    return "ok"


def report(found: dict, times: dict) -> list[str]:
    lines = [
        "| Job | Step | Limit | Green runs | Average | Longest | Flag |",
        "| --- | --- | ---: | ---: | ---: | ---: | --- |",
    ]
    for (job, step), limit in sorted(found.items()):
        seen = times.get((job, step), [])
        if not seen:
            lines.append(f"| {job} | {step or '(whole job)'} | {limit:g} min | 0 | - | - | no data |")
            continue
        average, longest = sum(seen) / len(seen), max(seen)
        lines.append(
            f"| {job} | {step or '(whole job)'} | {limit:g} min | {len(seen)} | {average:.1f} min "
            f"| {longest:.1f} min | {flag(limit, average, longest)} |"
        )
    return lines


def main(argv=None, fetch=gh) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--workflow", default="ci.yml")
    parser.add_argument("--runs", type=int, default=40)
    args = parser.parse_args(argv)
    workflow = yaml.safe_load((ROOT / ".github" / "workflows" / args.workflow).read_text())
    found = limits(workflow)
    if not found:
        print(f"No time limits in {args.workflow}.")
        return 0
    print(f"Time limits in {args.workflow} against the last {args.runs} runs on main:\n")
    print("\n".join(report(found, green_times(fetch, args.workflow, args.runs))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
