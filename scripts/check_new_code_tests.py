"""A new logic file comes with its tests (decision 0092, plan row 17).

  python3 scripts/check_new_code_tests.py origin/main          # files this branch adds
  git diff --name-only --diff-filter=A origin/main... | python3 scripts/check_new_code_tests.py --files -
  python3 scripts/check_new_code_tests.py --all                # every file, as if new (a survey)

CI passes the PR's added files from GitHub's compare API (--files -), so it
needs no history.

A file counts as tested when a test file of its part names it: its file name
without the extension (Swift: or a type it declares) as a whole word. Parts:

  backend/rowfrog/**.py, scripts/*.py   backend/tests/
  cloudflare/<worker>/*.js              cloudflare/tests/
  web/public/**.js                      web/tests/ (with browser/)
  ios/RowFrog/**.swift, RowFrogWidget   ios/RowFrogTests/, ios/RowFrogUITests/

Left out: __init__.py, the research scripts coverage leaves out
(backend/pyproject.toml [tool.coverage.run] omit), vendor folders, and Swift
files that declare a View (row 20 moves their logic out step by step). A file
can opt out with a line `No test needed: <reason>` in its first 15 lines; the
reason shows in the run summary. Exits 1 when a new file is untested.
"""
import fnmatch
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PARTS = [
    # (source pattern, test folders, test file pattern)
    (r"backend/rowfrog/.+\.py", ["backend/tests"], r".+\.py"),
    (r"scripts/[^/]+\.py", ["backend/tests"], r".+\.py"),
    (r"cloudflare/[^/]+/[^/]+\.(js|mjs)", ["cloudflare/tests"], r".+\.mjs"),
    (r"web/public/.+\.js", ["web/tests"], r".+\.mjs"),
    (r"ios/(RowFrog|RowFrogWidget)/.+\.swift", ["ios/RowFrogTests", "ios/RowFrogUITests"], r".+\.swift"),
]
OPT_OUT = re.compile(r"No test needed:\s*(.+)")
VIEW = re.compile(r"^\s*(?:(?:private|fileprivate|public)\s+)?struct\s+\w+\s*:\s*[^{]*\bView\b", re.M)
TYPE = re.compile(r"^\s*(?:(?:private|fileprivate|public|final)\s+)*(?:struct|enum|class|actor|extension)\s+(\w+)", re.M)


def coverage_omit():
    text = Path(ROOT, "backend", "pyproject.toml").read_text(encoding="utf-8")
    block = re.search(r"\[tool\.coverage\.run\]\s*omit\s*=\s*\[(.*?)\]", text, re.S)
    return re.findall(r'"([^"]+)"', block.group(1)) if block else []


def part_of(path):
    for source, tests, test_file in PARTS:
        if re.fullmatch(source, path):
            return tests, test_file
    return None


def skipped(path, text, omit):
    """None when the file needs a test, else why not."""
    name = os.path.basename(path)
    if name == "__init__.py" or "/vendor/" in path or "/tests/" in path or name.endswith((".test.mjs", ".test.js")):
        return "not code under test"
    if any(fnmatch.fnmatch("/" + path, pattern) for pattern in omit):
        return "research script (left out of coverage)"
    if path.endswith(".swift") and VIEW.search(text):
        return "SwiftUI view"
    head = "\n".join(text.splitlines()[:15])
    found = OPT_OUT.search(head)
    return f"opted out: {found.group(1).strip()}" if found else None


def names(path, text):
    stem = os.path.basename(path).split(".")[0]
    found = {stem}
    if path.endswith(".swift"):
        found |= {t for t in TYPE.findall(text) if len(t) > 3}
    return found


CACHE = {}


def test_texts(folders, pattern):
    cache, key = CACHE, tuple(folders)
    if key not in cache:
        texts = []
        for folder in folders:
            for here, _, files in os.walk(os.path.join(ROOT, folder)):
                texts += [Path(here, f).read_text(encoding="utf-8", errors="replace")
                          for f in files if re.fullmatch(pattern, f)]
        cache[key] = "\n".join(texts)
    return cache[key]


def check(paths):
    """[(path, verdict, ok)] for the files that belong to a part."""
    omit, rows = coverage_omit(), []
    for path in sorted(paths):
        part = part_of(path)
        full = os.path.join(ROOT, path)
        if not part or not os.path.exists(full):
            continue
        text = Path(full).read_text(encoding="utf-8", errors="replace")
        why = skipped(path, text, omit)
        if why:
            rows.append((path, why, True))
            continue
        tests = test_texts(*part)
        hit = sorted(n for n in names(path, text) if re.search(rf"\b{re.escape(n)}\b", tests))
        rows.append((path, f"named in the tests ({', '.join(hit[:3])})" if hit else "no test names it", bool(hit)))
    return rows


def added(base):
    out = subprocess.run(["git", "diff", "--name-only", "--diff-filter=A", f"{base}...HEAD"],
                         cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return [line for line in out.splitlines() if line]


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if args == ["--all"]:
        paths = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
    elif args == ["--files", "-"]:
        paths = sys.stdin.read().split()
    else:
        paths = added(args[0] if args else "origin/main")
    rows = check(paths)
    print("### New files and their tests\n")
    if not rows:
        print("No new code files.\n")
        return 0
    print("| File | Tests |\n|---|---|")
    for path, verdict, ok in rows:
        print(f"| `{path}` | {'' if ok else '**'}{verdict}{'' if ok else '**'} |")
    missing = [path for path, _, ok in rows if not ok]
    print()
    if missing:
        print(f"{len(missing)} new file(s) without a test. Add a test that names it, or a line "
              "`No test needed: <reason>` near its top (decision 0092).\n")
    return 1 if missing and args != ["--all"] else 0


if __name__ == "__main__":
    sys.exit(main())
