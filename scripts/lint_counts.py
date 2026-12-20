"""Readability findings may shrink, never grow (decision 0113, coding guideline).

  python3 scripts/lint_counts.py            # compare with testdata/lint-counts.json
  python3 scripts/lint_counts.py --write    # store today's counts (after fixing findings)

Runs ruff with the rules in testdata/lint-counts.json ("select": complexity,
too many arguments, likely bugs, simpler forms) over backend/ and scripts/,
counts the findings per rule and prints a table for the run summary. Exits 1
when a rule has more findings than stored, or a rule without a stored count
shows up. Fewer findings pass; the table then asks to lower the stored count,
so the number can't creep back up. These rules only count: the hard ruff
rules stay in backend/pyproject.toml.

A ruff bump can move a count by itself: then store the new counts in the
same PR and say so in its description.
"""
import collections
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COUNTS = os.path.join(ROOT, "testdata", "lint-counts.json")


def run_ruff(select):
    """ruff's findings as a list of dicts (it runs from backend/, like CI)."""
    out = subprocess.run(
        ["ruff", "check", ".", "../scripts", "--select", ",".join(select),
         "--exit-zero", "--output-format", "json"],
        cwd=os.path.join(ROOT, "backend"), capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def count_by_rule(findings):
    return dict(sorted(collections.Counter(f["code"] for f in findings).items()))


def compare(now, stored):
    """(report lines, ok): ok is False when any rule has more findings than stored."""
    lines = ["### Readability findings (ruff, may shrink, never grow)", "",
             "| Rule | Stored | Now | |", "|---|---:|---:|---|"]
    ok = True
    for rule in sorted(set(now) | set(stored)):
        have, allowed = now.get(rule, 0), stored.get(rule)
        if allowed is None:
            note, ok = "new rule finding: fix it or store a count with a reason", False
        elif have > allowed:
            note, ok = f"grew by {have - allowed}: fix the new finding", False
        elif have < allowed:
            note = "fewer: lower the stored count (--write)"
        else:
            note = ""
        lines.append(f"| `{rule}` | {'' if allowed is None else allowed} | {have} | {note} |")
    lines += ["", f"Total now {sum(now.values())}, stored {sum(stored.values())}."]
    return lines, ok


def main(argv):
    with open(COUNTS, encoding="utf-8") as f:
        data = json.load(f)
    now = count_by_rule(run_ruff(data["select"]))
    if "--write" in argv:
        data["counts"] = now
        with open(COUNTS, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
            f.write("\n")
        print(f"Stored {sum(now.values())} findings in {os.path.relpath(COUNTS, ROOT)}.")
        return 0
    lines, ok = compare(now, data["counts"])
    print("\n".join(lines))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
