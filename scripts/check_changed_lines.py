"""Changed lines of a pull request are at least 80 % covered by the tests (decision 0117, plan row 17).

  git diff -U0 HEAD^1 HEAD -- rowfrog ../scripts | python ../scripts/check_changed_lines.py coverage.json
  ... | python ../scripts/check_changed_lines.py coverage.json --report-only

Run from backend/, where pytest wrote coverage.json (pytest-cov, --cov-report=json).
CI checks out the PR merged into main, so HEAD^1 is main and the diff's line
numbers are the lines coverage measured.

A changed line counts when coverage could run it (a statement): blank lines,
comments and lines coverage leaves out don't count, nor do files it does not
measure (tests, the research scripts in backend/pyproject.toml omit). Writes the
share as Markdown with the changed lines no test ran. Exits 1 when the share is
below 80 % and at least 10 changed lines count; below that it only reports.
Without coverage numbers (the tests did not run) it never fails: the tests do.
--report-only never fails either: CI passes it for a "Refactor: ..., no behaviour
change" PR, whose tidied lines in untested scripts would otherwise ask for tests
of old code (#974 touched 41 lines, 78 % covered).
"""

import json
import os
import re
import sys
from pathlib import Path

LEAST = 80.0
# Fewer counted lines than this: a share of a handful of lines says little, so it only reports.
MIN_LINES = 10
# The repository root, from this file's place (scripts/), not from git: the Pi's push gate runs the
# tests in a git-archive export, which has no .git (failed there 14-16 Dec 2026).
ROOT = str(Path(__file__).resolve().parents[1])
HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


def changed_lines(diff: str) -> dict[str, set[int]]:
    """The added or changed line numbers per file (repository paths) in a `git diff -U0`."""
    files: dict[str, set[int]] = {}
    current = None
    for line in diff.splitlines():
        if line.startswith("+++ "):
            name = line[4:].strip()
            current = None if name == "/dev/null" else files.setdefault(name.removeprefix("b/"), set())
        elif current is not None and (m := HUNK.match(line)):
            start, count = int(m.group(1)), int(m.group(2) or 1)
            current.update(range(start, start + count))
    return {name: lines for name, lines in files.items() if lines}


def measured(coverage: dict, root: str, ran_in: str) -> dict[str, tuple[set[int], set[int]]]:
    """(lines run, lines not run) per file of the coverage JSON, as repository paths."""
    files = {}
    for name, f in coverage["files"].items():
        path = os.path.relpath(os.path.normpath(os.path.join(ran_in, name)), root).replace(os.sep, "/")
        files[path] = (set(f["executed_lines"]), set(f["missing_lines"]))
    return files


def ranges(lines: list[int]) -> str:
    """1, 2, 3, 7 as "1-3, 7"."""
    parts, start = [], None
    for i, n in enumerate(lines):
        if start is None:
            start = n
        if i + 1 == len(lines) or lines[i + 1] != n + 1:
            parts.append(str(start) if start == n else f"{start}-{n}")
            start = None
    return ", ".join(parts)


def report(changed: dict[str, set[int]], files: dict[str, tuple[set[int], set[int]]], only_report: bool = False) -> tuple[str, bool]:
    """Markdown for the run summary, and whether the check passes."""
    covered = counted = 0
    rows = []
    for name in sorted(changed):
        if name not in files:
            continue
        ran, missed = files[name]
        hit, miss = changed[name] & ran, sorted(changed[name] & missed)
        covered, counted = covered + len(hit), counted + len(hit) + len(miss)
        if miss:
            rows.append(f"| `{name}` | {len(hit)} of {len(hit) + len(miss)} | {ranges(miss)} |")
    lines = ["### Changed lines covered (backend and scripts)", ""]
    if not counted:
        lines.append("No changed line that the tests could run.")
        return "\n".join(lines) + "\n", True
    share = 100 * covered / counted
    passed = share >= LEAST or counted < MIN_LINES or only_report
    if share >= LEAST:
        verdict = ""
    elif only_report:
        verdict = f" Below {LEAST:.0f} %, only reported: a refactor PR changes no behaviour."
    elif counted < MIN_LINES:
        verdict = f" Below {LEAST:.0f} %, but fewer than {MIN_LINES} lines count, so only reported."
    else:
        verdict = f" Below {LEAST:.0f} %: add tests for the lines below."
    lines.append(f"**{share:.0f} %**: {covered} of {counted} changed lines ran in the tests (at least {LEAST:.0f} %).{verdict}")
    if rows:
        lines += ["", "| File | Changed lines run | Not run |", "|---|---|---|", *rows]
    return "\n".join(lines) + "\n", passed


def main(argv: list[str]) -> int:
    only_report = "--report-only" in argv
    argv = [a for a in argv if a != "--report-only"]
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        with open(argv[1], encoding="utf-8") as f:
            coverage = json.load(f)
    except (OSError, ValueError):
        print("### Changed lines covered\n\nNo coverage numbers: the tests did not run.")
        return 0
    text, passed = report(changed_lines(sys.stdin.read()), measured(coverage, ROOT, os.getcwd()), only_report)
    print(text, end="")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
