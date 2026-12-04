"""ui_test_times.py (plan row 32): each UI test's time from the xcodebuild log,
slowest first, and a test that never finished named as such."""
import importlib.util
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
spec = importlib.util.spec_from_file_location("ui_test_times", SCRIPTS / "ui_test_times.py")
times = importlib.util.module_from_spec(spec)
spec.loader.exec_module(times)

LOG = """\
Test Case '-[RowFrogUITests.TapTests testTour]' started.
Test Case '-[RowFrogUITests.TapTests testTour]' passed (98.300 seconds).
Test Case '-[RowFrogUITests.SwipeTests testQuickSwipes]' started.
Test Case '-[RowFrogUITests.SwipeTests testQuickSwipes]' failed (511.900 seconds).
Test Case '-[RowFrogUITests.TapTests testHangs]' started.
"""


def test_parse_keeps_order_results_and_unfinished():
    assert times.parse(LOG) == [
        ("TapTests.testTour", "passed", 98.3),
        ("SwipeTests.testQuickSwipes", "failed", 511.9),
        ("TapTests.testHangs", "did not finish", None),
    ]


def test_table_slowest_first_then_unfinished(tmp_path, capsys):
    log = tmp_path / "ui-tests.log"
    log.write_text(LOG)
    assert times.main([str(log), "iOS 18"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "### UI test times: iOS 18"
    assert out[4:7] == [
        "| SwipeTests.testQuickSwipes | failed | 511.9 |",
        "| TapTests.testTour | passed | 98.3 |",
        "| TapTests.testHangs | did not finish | - |",
    ]
    assert out[-1] == "3 tests, 10.2 min in tests."


def test_missing_log_says_no_test_ran(tmp_path, capsys):
    assert times.main([str(tmp_path / "none.log")]) == 0
    assert "No UI test ran" in capsys.readouterr().out
