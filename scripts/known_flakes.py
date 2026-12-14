"""Labels each failure in an iOS job's logs as a known flake or as new (plan
row 27), so the owner sees at once whether a red job is new.

Reads the logs the iOS steps write (build.log, unit-tests.log, ui-tests.log)
and the list in testdata/known-flakes.json. A failure is a Swift compile error
("<file>.swift:<line>:<column>: error: <message>"; on the Xcode 26 and iOS 18
jobs that is Swift the older SDK rejects, plan row 29), an xcodebuild test
error line ("<file>:<line>: error: -[Class test] : <message>"), or one of the
step's own failure messages that a known flake names. Prints a Markdown section for the
run summary; prints nothing when nothing failed. Always exits 0: it labels,
it never decides.

Run: python3 scripts/known_flakes.py "ios (Xcode 26)" unit-tests.log ui-tests.log
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FLAKES = ROOT / "testdata" / "known-flakes.json"
TEST_ERROR = re.compile(r"error: -\[(?:\w+\.)?(\w+) (\w+)\] : (.*)")
COMPILE_ERROR = re.compile(r"([\w+-]+\.swift):(\d+):\d+: error: (.*)")
COMPILE = "compile error"


def load(path: Path = FLAKES) -> list[dict]:
    flakes = json.loads(path.read_text(encoding="utf-8"))["flakes"]
    for flake in flakes:
        flake["regex"] = re.compile(flake["pattern"])
    return flakes


def failures(text: str, flakes: list[dict]) -> list[tuple[str, str]]:
    """(where, message) for each failure, in log order, each once."""
    found: list[tuple[str, str]] = []
    for line in text.splitlines():
        match = TEST_ERROR.search(line)
        compile_error = COMPILE_ERROR.search(line)
        if compile_error:
            item = (f"{compile_error.group(1)}:{compile_error.group(2)}", f"{COMPILE}: {compile_error.group(3).strip()}")
        elif match:
            item = (f"{match.group(1)}.{match.group(2)}", match.group(3).strip())
        elif any(f["regex"].search(line) for f in flakes):
            item = ("(step)", line.strip())
        else:
            continue
        if item not in found:
            found.append(item)
    return found


def label(message: str, flakes: list[dict]) -> dict | None:
    return next((f for f in flakes if f["regex"].search(message)), None)


def report(job: str, found: list[tuple[str, str]], flakes: list[dict]) -> list[str]:
    if not found:
        return []
    labelled = [(where, message, label(message, flakes)) for where, message in found]
    compiled = sum(1 for _, message, _ in labelled if message.startswith(COMPILE))
    new = sum(1 for _, message, flake in labelled if flake is None and not message.startswith(COMPILE))
    if compiled:
        head = f"### Failures: {job}: COMPILE ERROR ({compiled}), the build failed on this SDK"
    else:
        head = f"### Failures: {job}: " + (f"{new} NEW" if new else "all known flakes")
    lines = [head, "", "| Where | Known flake | Message |", "| --- | --- | --- |"]
    for where, message, flake in labelled:
        if message.startswith(COMPILE):
            known = "**compile error**"
        elif flake:
            known = f"{flake['id']}: {flake['note']}"
        else:
            known = "**NEW**"
        lines.append(f"| {where} | {known} | {message[:200].replace('|', '/')} |")
    return lines


def main(argv=None) -> int:
    args = sys.argv[1:] if argv is None else argv
    job, logs = args[0], [Path(p) for p in args[1:]]
    flakes = load()
    text = "\n".join(p.read_text(errors="replace") for p in logs if p.exists())
    lines = report(job, failures(text, flakes), flakes)
    if lines:
        print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
