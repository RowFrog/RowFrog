"""scripts/coverage_summary.py: one pytest JSON gives the package's and the scripts folder's own totals."""
import importlib.util
import json
import os
import re
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "coverage_summary.py"
spec = importlib.util.spec_from_file_location("coverage_summary", SCRIPT)
coverage_summary = importlib.util.module_from_spec(spec)
spec.loader.exec_module(coverage_summary)


def summary(covered, statements):
    return {"summary": {"covered_lines": covered, "num_statements": statements,
                        "percent_covered": 100 * covered / statements}}


def test_each_folder_gets_its_own_total(tmp_path, monkeypatch):
    backend = tmp_path / "backend"
    backend.mkdir()
    scripts = tmp_path / "scripts"
    report = backend / "coverage.json"
    report.write_text(json.dumps({"totals": {"percent_covered": 50.0}, "files": {
        "rowfrog/a.py": summary(90, 100),
        "rowfrog/b.py": summary(10, 20),
        # coverage names files outside the folder it ran in by their full path
        str(scripts / "publish_static.py"): summary(30, 100),
    }}))
    monkeypatch.chdir(backend)
    total, rows = coverage_summary.pytest_report("coverage.json", "rowfrog/")
    assert round(total) == 83  # 100 of 120 lines, not the 50 % of everything
    assert rows == [("rowfrog/b.py", 50.0), ("rowfrog/a.py", 90.0)]
    total, rows = coverage_summary.pytest_report("coverage.json", "../scripts/")
    assert round(total) == 30
    assert rows == [(os.path.join("scripts", "publish_static.py"), 30.0)]


def test_without_a_folder_every_file_counts(tmp_path, monkeypatch):
    (tmp_path / "coverage.json").write_text(json.dumps({"totals": {}, "files": {
        "rowfrog/a.py": summary(50, 100), "other/c.py": summary(100, 100)}}))
    monkeypatch.chdir(tmp_path)
    total, _ = coverage_summary.pytest_report("coverage.json")
    assert total == 75


def test_xccov_lists_targets_then_the_files_tested_least(tmp_path):
    report = tmp_path / "xccov.json"
    report.write_text(json.dumps([
        {"name": "RowFrog.app", "lineCoverage": 0.5, "executableLines": 200, "coveredLines": 100, "files": [
            {"name": "ConditionsCard.swift", "lineCoverage": 0.1, "executableLines": 120},
            {"name": "ColdStart.swift", "lineCoverage": 0.9, "executableLines": 60},
            {"name": "Tiny.swift", "lineCoverage": 0.0, "executableLines": 5}]},
        {"name": "RowFrogWidgetExtension.appex", "lineCoverage": 1.0, "executableLines": 100, "coveredLines": 100},
        {"name": "RowFrogTests.xctest", "lineCoverage": 1.0, "executableLines": 900, "coveredLines": 900},
    ]))
    total, rows = coverage_summary.xccov_report(report)
    assert round(total) == 67  # 200 of 300 lines; the test bundle does not count
    assert rows == [("RowFrog.app", 50.0), ("RowFrogWidgetExtension.appex", 100.0),
                    ("RowFrog.app: ConditionsCard.swift", 10.0), ("RowFrog.app: ColdStart.swift", 90.0)]


def test_v8_counts_a_line_run_by_the_node_or_the_browser_tests(tmp_path):
    app = tmp_path / "web" / "public" / "app"
    app.mkdir(parents=True)
    source = "// A comment\nexport function a() {\n  return 1;\n}\n\nexport function b() {\n  return 2;\n}\n"
    (app / "x.js").write_text(source)
    (app / "never.js").write_text("export const c = 3;\n")
    (app / "vendor").mkdir()
    (app / "vendor" / "lib.js").write_text("var v = 1;\n")
    a, b = source.index("export function a"), source.index("export function b")
    whole = {"startOffset": 0, "endOffset": len(source), "count": 1}
    # The node tests load the file and call a(); the browser calls b(); a function not called is a range of count 0.
    node, browser = tmp_path / "v8-unit", tmp_path / "v8-browser"
    node.mkdir()
    browser.mkdir()
    (node / "1.json").write_text(json.dumps({"result": [{"url": (app / "x.js").as_uri(), "functions": [
        {"ranges": [whole]}, {"ranges": [{"startOffset": b, "endOffset": len(source) - 1, "count": 0}]}]}]}))
    (browser / "1.json").write_text(json.dumps([
        {"url": "http://127.0.0.1:8765/app/x.js", "functions": [
            {"ranges": [whole]}, {"ranges": [{"startOffset": a, "endOffset": b - 2, "count": 0}]}]},
        {"url": "http://127.0.0.1:8765/app/vendor/lib.js", "functions": [{"ranges": [{"startOffset": 0, "endOffset": 10, "count": 1}]}]},
    ]))
    lines = coverage_summary.v8_lines(source, [(0, len(source), 1), (b, len(source) - 1, 0)])
    assert lines == {2: True, 3: True, 4: True, 6: False, 7: False, 8: False}, "comments and blank lines do not count"
    total, rows = coverage_summary.v8_report(f"{node},{browser}", str(tmp_path / "web" / "public"))
    # x.js: all 6 code lines ran in one run or the other; never.js: its one line ran nowhere; vendor is left out.
    assert round(total) == round(100 * 6 / 7)
    assert rows == []  # both files are under 20 lines


def floors(tmp_path):
    path = tmp_path / "floor.json"
    path.write_text(json.dumps({"tolerance": 0.5, "parts": {"backend": 90}}))
    return str(path)


def test_floor_passes_within_the_tolerance(tmp_path):
    passed, line = coverage_summary.floor_check(89.6, "backend", floors(tmp_path))
    assert passed and "passed" in line


def test_floor_fails_more_than_the_tolerance_below(tmp_path):
    passed, line = coverage_summary.floor_check(89.4, "backend", floors(tmp_path))
    assert not passed and "Below the floor" in line and "89.4" in line


def test_floor_without_a_total_does_not_fail(tmp_path):
    assert coverage_summary.floor_check(None, "backend", floors(tmp_path))[0]


def test_main_exits_1_below_the_floor_and_still_prints_the_table(tmp_path, monkeypatch, capsys):
    report = tmp_path / "coverage.json"
    report.write_text(json.dumps({"files": {"a.py": {"summary": {
        "num_statements": 100, "covered_lines": 50, "percent_covered": 50.0}}}}))
    monkeypatch.setattr(coverage_summary, "FLOORS", floors(tmp_path))
    monkeypatch.chdir(tmp_path)
    assert coverage_summary.main(["pytest", str(report), "Backend", "--floor", "backend"]) == 1
    out = capsys.readouterr().out
    assert "**50 %**" in out and "Below the floor" in out and "a.py" in out
    assert coverage_summary.main(["pytest", str(report), "Backend"]) == 0


def test_the_floor_file_lists_every_part_the_workflows_check():
    data = json.loads(Path(coverage_summary.FLOORS).read_text())
    workflows = Path(SCRIPT).parent.parent / ".github" / "workflows"
    used = set()
    for name in ("ci.yml", "website.yml"):
        used |= set(re.findall(r"--floor (\w+)", (workflows / name).read_text()))
    assert used == set(data["parts"]) and 0 < data["tolerance"] < 2
