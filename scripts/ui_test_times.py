"""Each UI test's time in the run summary (plan row 32, owner 2026-12-04: "measure
each UI test's time"). Reads the xcodebuild log of the UI test step and prints a
Markdown table: test, result, seconds, slowest first. A test that started but
never finished (the step hit its time limit, or the runner died) is listed as
"did not finish", so a hang names its test.

Run: python3 scripts/ui_test_times.py ui-tests.log "ios (newest Xcode)" """

import re
import sys
from pathlib import Path

CASE = re.compile(r"Test Case '-\[(?:\w+\.)?(\w+) (\w+)\]' (started|passed|failed|skipped)(?: \((\d+(?:\.\d+)?) seconds\))?")


def parse(text: str) -> list[tuple[str, str, float | None]]:
    """(Class.test, result, seconds) in the order the tests started."""
    order: list[str] = []
    done: dict[str, tuple[str, float | None]] = {}
    for match in CASE.finditer(text):
        cls, test, state, seconds = match.groups()
        name = f"{cls}.{test}"
        if state == "started":
            if name not in order:
                order.append(name)
            done.pop(name, None)
        else:
            if name not in order:
                order.append(name)
            done[name] = (state, float(seconds) if seconds else None)
    return [(name, *done.get(name, ("did not finish", None))) for name in order]


def table(rows, job: str) -> list[str]:
    lines = [f"### UI test times: {job}", ""]
    if not rows:
        return lines + ["No UI test ran (the runner did not start, or the step was skipped)."]
    lines += ["| Test | Result | Seconds |", "| --- | --- | ---: |"]
    timed = sorted((r for r in rows if r[2] is not None), key=lambda r: -r[2])
    for name, result, seconds in timed + [r for r in rows if r[2] is None]:
        lines.append(f"| {name} | {result} | {'-' if seconds is None else f'{seconds:.1f}'} |")
    total = sum(r[2] for r in timed)
    lines += ["", f"{len(rows)} tests, {total / 60:.1f} min in tests."]
    return lines


def main(argv=None) -> int:
    args = sys.argv[1:] if argv is None else argv
    path = Path(args[0])
    job = args[1] if len(args) > 1 else "UI tests"
    text = path.read_text(errors="replace") if path.exists() else ""
    print("\n".join(table(parse(text), job)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
