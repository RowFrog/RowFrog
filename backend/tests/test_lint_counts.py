import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "lint_counts", Path(__file__).resolve().parents[2] / "scripts" / "lint_counts.py")
lint = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lint)


def test_findings_are_counted_per_rule():
    assert lint.count_by_rule([{"code": "C901"}, {"code": "B905"}, {"code": "C901"}]) == {"B905": 1, "C901": 2}


def test_same_counts_pass():
    _, ok = lint.compare({"C901": 2}, {"C901": 2})
    assert ok


def test_a_count_that_grows_fails():
    report, ok = lint.compare({"C901": 3}, {"C901": 2})
    assert not ok
    assert "| `C901` | 2 | 3 | grew by 1: fix the new finding |" in report


def test_fewer_findings_pass_and_ask_to_lower_the_count():
    report, ok = lint.compare({"C901": 1}, {"C901": 2, "B905": 4})
    assert ok
    assert "| `B905` | 4 | 0 | fewer: lower the stored count (--write) |" in report


def test_a_rule_without_a_stored_count_fails():
    _, ok = lint.compare({"SIM102": 1}, {})
    assert not ok


def test_the_stored_file_lists_the_rules_and_counts():
    import json
    data = json.loads(Path(lint.COUNTS).read_text())
    assert data["select"] == ["C901", "PLR0913", "B", "SIM"]
    assert sum(data["counts"].values()) > 0
