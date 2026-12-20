"""Writes test coverage as Markdown for a CI run's summary page.

  python scripts/coverage_summary.py pytest coverage.json "Backend"
  python scripts/coverage_summary.py pytest coverage.json "Scripts" ../scripts/
  python scripts/coverage_summary.py node node-test.log "Cloudflare Workers"
  python scripts/coverage_summary.py xccov xccov.json "iOS app (unit tests)"
  python scripts/coverage_summary.py v8 node-v8,browser-v8 "Website" web/public
  python scripts/coverage_summary.py pytest coverage.json "Backend" rowfrog/ --floor backend

pytest: the JSON from pytest-cov (--cov-report=json). node: the output of
`node --test --experimental-test-coverage`. xccov: `xcrun xccov view --report
--json` (with --only-targets the targets only; without, also the files tested
least). v8: folders of raw V8 coverage, comma-separated: NODE_V8_COVERAGE's files
and the browser tests' (RW_BROWSER_COVERAGE, web/tests/browser/launch.mjs); a line
counts when any run ran it, and the fourth argument is the folder the browser's
URLs point to. Its JavaScript files and the other files run from its parent folder
count (not tests, dist or vendor), a file no run loaded with 0 %. For pytest an optional fourth argument keeps only the files inside that
folder, seen from where the script runs (one JSON for the package and the
scripts folder, each with its own total). Prints the total and the files tested least, so a gap
shows without opening the logs.

--floor <part> also checks the total against that part's floor in
testdata/coverage-floor.json (decision 0091) and exits 1 when it is more than the
file's tolerance below. Without --floor, or without numbers, it never fails the job.
"""
import json
import os
import re
import sys
from pathlib import Path

LOWEST = 8
FLOORS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "testdata", "coverage-floor.json")


def table(rows):
    lines = ["| File | Lines covered |", "|---|---|"]
    lines += [f"| `{name}` | {pct:.0f} % |" for name, pct in rows]
    return "\n".join(lines)


def pytest_report(path, only=None):
    data = json.loads(Path(path).read_text())
    inside = os.path.join(os.path.abspath(only), "") if only else ""
    picked = {name: f["summary"] for name, f in data["files"].items()
              if os.path.abspath(name).startswith(inside)}
    statements = sum(f["num_statements"] for f in picked.values())
    total = 100 * sum(f["covered_lines"] for f in picked.values()) / statements if statements else None
    # Names as seen from the folder above the picked one ("scripts/publish_static.py"); coverage
    # writes files outside the folder it ran in with their full path.
    base = os.path.dirname(os.path.dirname(inside)) if only else os.getcwd()
    files = sorted(((os.path.relpath(os.path.abspath(name), base), f["percent_covered"]) for name, f in picked.items()
                    if f["num_statements"] >= 20), key=lambda r: r[1])
    return total, files[:LOWEST]


def node_report(path):
    text = Path(path).read_text(encoding="utf-8")
    rows, total, folders = [], None, []
    for line in text.splitlines():
        # "ℹ   index.js   | 85.12 | 70.00 | 90.00 | uncovered lines", folders on
        # their own lines above, one space deeper per level ("# " with tap).
        body = re.sub(r"^\s*[ℹ#] ", "", line)
        cells = [c.strip() for c in body.split("|")]
        if len(cells) < 4 or cells[0] in ("", "file"):
            continue
        depth = len(body) - len(body.lstrip(" "))
        folders[depth:] = []
        if not re.fullmatch(r"\d+(\.\d+)?", cells[1]):
            folders.append(cells[0])
            continue
        name = "/".join(folders + [cells[0]])
        if cells[0] == "all files":
            total = float(cells[1])
        elif "/tests/" not in f"/{name}/" and not name.endswith(".test.mjs"):
            rows.append((name, float(cells[1])))
    return total, sorted(rows, key=lambda r: r[1])[:LOWEST]


def xccov_report(path):
    targets = json.loads(Path(path).read_text())
    targets = targets.get("targets", targets) if isinstance(targets, dict) else targets
    targets = [t for t in targets if "Tests" not in t["name"]]
    rows = [(t["name"], 100 * t["lineCoverage"]) for t in targets]
    lines = sum(t.get("executableLines", 0) for t in targets)
    covered = sum(t.get("coveredLines", 0) for t in targets)
    # A report made without --only-targets lists each target's files too: the
    # ones tested least follow the targets (files of 20 lines or more).
    files = sorted(((f"{t['name']}: {f['name']}", 100 * f["lineCoverage"]) for t in targets
                    for f in t.get("files", []) if f.get("executableLines", 0) >= 20), key=lambda r: r[1])
    return (100 * covered / lines if lines else None), rows + files[:LOWEST]


SKIP = ("/tests/", "/dist/", "/vendor/", "/node_modules/")


def v8_lines(source, ranges):
    """{line number: ran} for the lines with code; a line ran when its first character's innermost range did."""
    count = [0] * len(source)
    # Outer ranges first, so the inner ones (blocks, functions inside functions) write over them.
    for start, end, n in sorted(ranges, key=lambda r: (r[0], -r[1])):
        count[start:end] = [n] * (min(end, len(source)) - start)
    lines, offset = {}, 0
    for number, line in enumerate(source.splitlines(keepends=True), 1):
        code = line.strip()
        if code and not code.startswith(("//", "/*", "*")):
            lines[number] = count[offset + len(line) - len(line.lstrip())] > 0
        offset += len(line)
    return lines


def _script_path(url, served, root):
    """The local file a V8 coverage entry is about, or None when it is not one of ours."""
    from urllib.parse import unquote, urlparse

    url = urlparse(url)
    if url.scheme == "file":
        path = unquote(url.path)
    elif url.scheme in ("http", "https"):
        path = os.path.join(served, unquote(url.path).lstrip("/"))
    else:
        return None
    path = os.path.abspath(path)
    if not path.endswith((".js", ".mjs")) or not path.startswith(root + os.sep) or any(s in path for s in SKIP):
        return None
    return path


def _v8_ranges(folders, served, root):
    """Each script's ranges per run, from the V8 coverage files in the folders (comma-separated),
    plus every served .js file with no run at all, so files no test loaded count as not run."""
    ranges = {}
    for folder in folders.split(","):
        for name in sorted(os.listdir(folder)):
            if not name.endswith(".json"):
                continue
            with open(os.path.join(folder, name), encoding="utf-8") as f:
                data = json.load(f)
            for script in data.get("result", []) if isinstance(data, dict) else data:
                path = _script_path(script["url"], served, root)
                if path:
                    ranges.setdefault(path, []).append(
                        [(r["startOffset"], r["endOffset"], r["count"]) for f in script["functions"] for r in f["ranges"]])
    for here, _dirs, names in os.walk(served):
        for name in names:
            path = os.path.join(here, name)
            if name.endswith(".js") and not any(s in path + "/" for s in SKIP):
                ranges.setdefault(path, [])
    return ranges


def _merged_lines(path, runs):
    """Line number -> whether any run ran it."""
    with open(path, encoding="utf-8") as f:
        source = f.read()
    merged = dict.fromkeys(v8_lines(source, []), False)
    for run in runs:
        for number, hit in v8_lines(source, run).items():
            merged[number] = merged.get(number, False) or hit
    return merged


def v8_report(folders, served):
    served = os.path.abspath(served)
    root = os.path.dirname(served)
    files, lines, ran = [], 0, 0
    for path, runs in _v8_ranges(folders, served, root).items():
        if not os.path.exists(path):
            continue  # made by the build (web/dist only)
        merged = _merged_lines(path, runs)
        if not merged:
            continue
        lines, ran = lines + len(merged), ran + sum(merged.values())
        if len(merged) >= 20:
            files.append((os.path.relpath(path, os.path.dirname(root)), 100 * sum(merged.values()) / len(merged)))
    return (100 * ran / lines if lines else None), sorted(files, key=lambda r: r[1])[:LOWEST]


def floor_check(total, part, path=FLOORS):
    """(passed, Markdown line) for the total against the part's floor."""
    data = json.loads(Path(path).read_text())
    floor, tolerance = data["parts"][part], data["tolerance"]
    if total is None:
        return True, f"Floor {floor} %: no total to check.\n"
    if total < floor - tolerance:
        return False, (f"**Below the floor:** {total:.1f} %, the floor for `{part}` is {floor} % "
                       f"(fails below {floor - tolerance:g} %, `testdata/coverage-floor.json`). "
                       "Add tests, or lower the floor with a decision record.\n")
    return True, f"Floor {floor} % (fails below {floor - tolerance:g} %): {total:.1f} %, passed.\n"


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    part = None
    if "--floor" in args:
        at = args.index("--floor")
        part = args[at + 1]
        del args[at:at + 2]
    kind, path, title = args[:3]
    extra = args[3:4]
    try:
        total, rows = {"pytest": pytest_report, "node": node_report, "xccov": xccov_report, "v8": v8_report}[kind](path, *extra)
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"### Test coverage: {title}\n\nNo coverage numbers ({error}).\n")
        return 0
    print(f"### Test coverage: {title}\n")
    print(f"**{total:.0f} %** of lines run by the tests.\n" if total is not None else "No total.\n")
    passed = True
    if part:
        passed, line = floor_check(total, part)
        print(line)
    if rows:
        print(("Targets, then the files tested least:" if kind == "xccov" else "Tested least:") + "\n")
        print(table(rows) + "\n")
    if not passed:
        print(f"::error::Test coverage of {title} is below its floor (testdata/coverage-floor.json)", file=sys.stderr)
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
