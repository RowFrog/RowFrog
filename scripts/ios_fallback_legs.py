"""Which iOS info jobs found no Apple Silicon runner and must run on Intel (decision 0122).

The Xcode 26 and iOS 18 info jobs run on Apple Silicon (half the time of Intel,
plan row 26). When GitHub has no arm64 runner, it gives the job up after 15
minutes ("The job was not acquired by Runner of type hosted", 16 and 17 Dec
2026): the job ends cancelled with no runner name. This script reads the jobs of
the current run attempt and writes, as a GitHub output line, the Intel legs to
run instead:

    legs=[{"name": "Xcode 26 on Intel", "runner": "macos-26-intel", ...}]

Run in CI: python3 scripts/ios_fallback_legs.py (needs GH_TOKEN, GITHUB_REPOSITORY,
GITHUB_RUN_ID, GITHUB_RUN_ATTEMPT; the line goes to GITHUB_OUTPUT, else to stdout).
The owner wants to be asked about each fallback before a merge, as for a red
job (owner's pick, 18 Dec 2026), so each one also prints a warning."""

import json
import os
import subprocess
import sys

# The Intel twin of each Apple Silicon info job: the runner and the limits the
# job had on Intel before the move (ci.yml, owner 14 Dec 2026). The test checks
# that every info job in ci.yml has an entry here.
INTEL = {
    "Xcode 26": {"runner": "macos-26-intel", "ios": "26", "unit_minutes": 30, "job_minutes": 75, "ui_minutes": 40},
    "iOS 18": {"runner": "macos-15-intel", "ios": "18", "unit_minutes": 25, "job_minutes": 60, "ui_minutes": 30},
}


def gh(path: str) -> dict:
    out = subprocess.run(["gh", "api", path], check=True, capture_output=True, text=True).stdout
    return json.loads(out)


def no_runner(job: dict) -> bool:
    """GitHub gave the job up before any runner took it."""
    return job.get("conclusion") == "cancelled" and not job.get("runner_name")


def legs(jobs: list[dict]) -> list[dict]:
    """The Intel legs for the info jobs that found no runner, in INTEL's order."""
    missed = {job["name"] for job in jobs if no_runner(job)}
    return [{"name": f"{name} on Intel", "decides": False, **INTEL[name]}
            for name in INTEL if f"ios ({name})" in missed]


def main(argv=None, fetch=gh, env=os.environ) -> int:
    del argv
    path = (f"repos/{env['GITHUB_REPOSITORY']}/actions/runs/{env['GITHUB_RUN_ID']}"
            f"/attempts/{env['GITHUB_RUN_ATTEMPT']}/jobs?per_page=100")
    found = legs(fetch(path).get("jobs", []))
    for leg in found:
        print(f"::warning::{leg['name'].removesuffix(' on Intel')}: no Apple Silicon runner within 15 minutes, "
              "so it runs on Intel. Ask the owner before merging.")
    line = "legs=" + json.dumps(found)
    if env.get("GITHUB_OUTPUT"):
        with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            f.write(line + "\n")
    else:
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
