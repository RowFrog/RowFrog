"""Turns swift-format's lint output into a count per rule and fails on enforced rules.

  xcrun swift-format lint --recursive --parallel ios/RowFrog ... 2> lint.txt
  python3 scripts/swift_lint_check.py lint.txt ios/swift-lint-enforced.json

swift-format reports every rule switched on in `.swift-format` (2,838 findings
on 12 Nov 2026). Turning them all into errors at once would need one huge
change, so rules are enforced one at a time: `ios/swift-lint-enforced.json`
maps a rule name to the most findings allowed (normally 0). The job fails when
an enforced rule has more; every other rule is only counted.

Prints Markdown for the CI run's summary page: the enforced rules first, then
the counts of the rest, so the next rule to enforce can be picked from real
numbers. Exit 0 when every enforced rule is within its limit, 1 otherwise.
"""
import json
import re
import sys
from collections import Counter

# "path/File.swift:12:5: warning: [RuleName] message"
FINDING = re.compile(r"^(?P<where>.+?:\d+:\d+): (?:warning|error): \[(?P<rule>[A-Za-z]+)\] (?P<text>.*)$")


def findings(lines):
    """(rule, "file:line:col", message) for each finding line; other lines are skipped."""
    out = []
    for line in lines:
        m = FINDING.match(line.rstrip("\n"))
        if m:
            out.append((m["rule"], m["where"], m["text"]))
    return out


def check(found, enforced):
    """Markdown report and whether every enforced rule is within its limit."""
    counts = Counter(rule for rule, _, _ in found)
    ok = True
    lines = ["### Swift lint (swift-format)", "", "| Enforced rule | Findings | Allowed |", "|---|---|---|"]
    for rule, allowed in sorted(enforced.items()):
        n = counts.get(rule, 0)
        mark = "" if n <= allowed else " ❌"
        ok = ok and n <= allowed
        lines.append(f"| `{rule}` | {n}{mark} | {allowed} |")
    over = [(rule, where, text) for rule, where, text in found if rule in enforced and counts[rule] > enforced[rule]]
    if over:
        lines += ["", "Findings of enforced rules:", ""]
        lines += [f"- `{where}` [{rule}] {text}" for rule, where, text in over]
    rest = sorted(((n, rule) for rule, n in counts.items() if rule not in enforced), key=lambda r: (-r[0], r[1]))
    lines += ["", f"Not enforced yet (count only): {sum(n for n, _ in rest)} findings", ""]
    lines += ["| Rule | Findings |", "|---|---|"] + [f"| `{rule}` | {n} |" for n, rule in rest]
    return "\n".join(lines), ok


def main(argv):
    if len(argv) != 3:
        print(__doc__)
        return 2
    with open(argv[1], encoding="utf-8", errors="replace") as f:
        found = findings(f)
    with open(argv[2], encoding="utf-8") as f:
        enforced = {rule: int(n) for rule, n in json.load(f)["enforced"].items()}
    report, ok = check(found, enforced)
    print(report)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
