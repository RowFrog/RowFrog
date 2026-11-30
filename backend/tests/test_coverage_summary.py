"""scripts/coverage_summary.py: one pytest JSON gives the package's and the scripts folder's own totals."""
import importlib.util
import json
import os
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
