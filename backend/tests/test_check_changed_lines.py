"""Changed lines covered (scripts/check_changed_lines.py, decision 0117, plan row 17)."""

import importlib.util
import io
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("check_changed_lines", ROOT / "scripts" / "check_changed_lines.py")
check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check)

DIFF = """\
diff --git a/backend/rowfrog/a.py b/backend/rowfrog/a.py
index 1..2 100644
--- a/backend/rowfrog/a.py
+++ b/backend/rowfrog/a.py
@@ -3 +3 @@ def f():
-    return 1
+    return 2
@@ -10,0 +11,3 @@ def g():
+    x = 1
+    # a comment
+    return x
@@ -20,2 +23,0 @@ def h():
-    gone = 1
-    gone = 2
diff --git a/scripts/new.py b/scripts/new.py
new file mode 100644
--- /dev/null
+++ b/scripts/new.py
@@ -0,0 +1,2 @@
+import os
+print(os.sep)
diff --git a/scripts/old.py b/scripts/old.py
deleted file mode 100644
--- a/scripts/old.py
+++ /dev/null
@@ -1 +0,0 @@
-print(1)
"""


def test_the_diff_gives_added_and_changed_lines_per_file():
    assert check.changed_lines(DIFF) == {"backend/rowfrog/a.py": {3, 11, 12, 13}, "scripts/new.py": {1, 2}}


def test_coverage_paths_become_repository_paths(tmp_path):
    coverage = {"files": {
        "rowfrog/a.py": {"executed_lines": [1, 3], "missing_lines": [11]},
        "../scripts/new.py": {"executed_lines": [1], "missing_lines": [2]},
    }}
    files = check.measured(coverage, str(tmp_path), str(tmp_path / "backend"))
    assert files == {"backend/rowfrog/a.py": ({1, 3}, {11}), "scripts/new.py": ({1}, {2})}


def test_ranges():
    assert check.ranges([1, 2, 3, 7, 9, 10]) == "1-3, 7, 9-10"
    assert check.ranges([4]) == "4"


def test_only_lines_coverage_could_run_count():
    changed = {"backend/rowfrog/a.py": {3, 11, 12, 13}, "backend/tests/test_a.py": {1, 2}}
    # 12 is a comment: neither run nor missed. The test file is not measured.
    files = {"backend/rowfrog/a.py": ({3, 11}, {13})}
    text, passed = check.report(changed, files)
    assert "**67 %**: 2 of 3 changed lines ran" in text
    assert "fewer than 10 lines count, so only reported" in text
    assert "| `backend/rowfrog/a.py` | 2 of 3 | 13 |" in text
    assert passed


def test_ten_or_more_lines_below_80_percent_fail():
    changed = {"scripts/x.py": set(range(1, 11))}
    files = {"scripts/x.py": (set(range(1, 8)), {8, 9, 10})}
    text, passed = check.report(changed, files)
    assert "**70 %**: 7 of 10" in text and "add tests for the lines below" in text
    assert "| `scripts/x.py` | 7 of 10 | 8-10 |" in text
    assert not passed
    files = {"scripts/x.py": (set(range(1, 9)), {9, 10})}
    text, passed = check.report(changed, files)
    assert "**80 %**: 8 of 10" in text and "Not run" in text
    assert passed


def test_nothing_to_count_passes():
    text, passed = check.report({"docs/x.md": {1}}, {})
    assert "No changed line that the tests could run." in text and passed


def run(tmp_path, args, diff=""):
    return subprocess.run([sys.executable, str(ROOT / "scripts" / "check_changed_lines.py"), *args],
                          input=diff, capture_output=True, text=True, cwd=ROOT / "backend")


def test_without_coverage_numbers_it_never_fails(tmp_path):
    done = run(tmp_path, [str(tmp_path / "missing.json")], DIFF)
    assert done.returncode == 0 and "No coverage numbers" in done.stdout


def test_the_command_reads_the_diff_and_fails_below_the_share(tmp_path):
    coverage = tmp_path / "coverage.json"
    lines = list(range(1, 21))
    coverage.write_text(json.dumps({"files": {"rowfrog/a.py": {"executed_lines": lines[:10], "missing_lines": lines[10:]}}}))
    diff = "+++ b/backend/rowfrog/a.py\n@@ -0,0 +1,20 @@\n"
    done = run(tmp_path, [str(coverage)], diff)
    assert done.returncode == 1, done.stderr
    assert "**50 %**: 10 of 20" in done.stdout and "11-20" in done.stdout
    assert run(tmp_path, [], diff).returncode == 2
    # A refactor PR: the same lines are only reported.
    done = run(tmp_path, [str(coverage), "--report-only"], diff)
    assert done.returncode == 0 and "only reported: a refactor PR changes no behaviour" in done.stdout


def test_main_reads_stdin(tmp_path, monkeypatch, capsys):
    coverage = tmp_path / "coverage.json"
    coverage.write_text(json.dumps({"files": {}}))
    monkeypatch.setattr(sys, "stdin", io.StringIO(DIFF))
    assert check.main(["x", str(coverage)]) == 0
    assert "No changed line" in capsys.readouterr().out


def test_runs_without_git(tmp_path):
    # The Pi's push gate tests each commit in a git-archive export: no .git, so the root comes from the script's place.
    (tmp_path / "scripts").mkdir()
    (tmp_path / "backend").mkdir()
    script = tmp_path / "scripts" / "check_changed_lines.py"
    script.write_text((ROOT / "scripts" / "check_changed_lines.py").read_text(encoding="utf-8"), encoding="utf-8")
    coverage = tmp_path / "backend" / "coverage.json"
    coverage.write_text(json.dumps({"files": {"rowfrog/a.py": {"executed_lines": [1, 2], "missing_lines": [3]}}}))
    done = subprocess.run([sys.executable, str(script), str(coverage)], input="+++ b/backend/rowfrog/a.py\n@@ -0,0 +1,3 @@\n",
                          capture_output=True, text=True, cwd=tmp_path / "backend", env={**os.environ, "GIT_CEILING_DIRECTORIES": str(tmp_path.parent)})
    assert done.returncode == 0, done.stderr
    assert "2 of 3 changed lines" in done.stdout and "`backend/rowfrog/a.py` | 2 of 3 | 3 |" in done.stdout
