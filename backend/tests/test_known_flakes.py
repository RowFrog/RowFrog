"""known_flakes.py (plan row 27): each failure in an iOS job's logs is labelled
as a known flake from testdata/known-flakes.json, or as new."""
import importlib.util
import json
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
spec = importlib.util.spec_from_file_location("known_flakes", SCRIPTS / "known_flakes.py")
flakes_mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(flakes_mod)

UI_LOG = """\
Test Case '-[RowFrogUITests.SwipeTests testSwipeChangesTheClub]' started.
/Users/runner/work/RowFrog/RowFrog/ios/RowFrogUITests/SwipeTests.swift:31: error: -[RowFrogUITests.SwipeTests testSwipeChangesTheClub] : Failed to get matching snapshots: Timed out while evaluating UI query.
/Users/runner/work/RowFrog/RowFrog/ios/RowFrogUITests/SwipeTests.swift:31: error: -[RowFrogUITests.SwipeTests testSwipeChangesTheClub] : Failed to get matching snapshots: Timed out while evaluating UI query.
/Users/runner/work/RowFrog/RowFrog/ios/RowFrogUITests/TapTests.swift:90: error: -[RowFrogUITests.TapTests testTour] : XCTAssertTrue failed - Next is missing
"""


def test_every_known_flake_has_a_working_pattern_and_a_note():
    raw = json.loads((SCRIPTS.parent / "testdata" / "known-flakes.json").read_text())
    ids = [f["id"] for f in raw["flakes"]]
    assert len(ids) == len(set(ids))
    for flake in flakes_mod.load():
        assert flake["note"] and flake["seen"]
        assert flake["regex"].pattern


def test_failures_are_found_once_each_and_labelled():
    flakes = flakes_mod.load()
    found = flakes_mod.failures(UI_LOG, flakes)
    assert found == [
        ("SwipeTests.testSwipeChangesTheClub", "Failed to get matching snapshots: Timed out while evaluating UI query."),
        ("TapTests.testTour", "XCTAssertTrue failed - Next is missing"),
    ]
    assert flakes_mod.label(found[0][1], flakes)["id"] == "ui-query-timeout"
    assert flakes_mod.label(found[1][1], flakes) is None


def test_a_step_message_counts_as_a_failure():
    flakes = flakes_mod.load()
    found = flakes_mod.failures("2026-12-05 The simulator did not finish booting in 10 minutes.\nok\n", flakes)
    assert found == [("(step)", "2026-12-05 The simulator did not finish booting in 10 minutes.")]
    assert flakes_mod.label(found[0][1], flakes)["id"] == "simulator-boot"


def test_report_says_new_or_all_known():
    flakes = flakes_mod.load()
    mixed = flakes_mod.report("ios (Xcode 26)", flakes_mod.failures(UI_LOG, flakes), flakes)
    assert mixed[0] == "### Failures: ios (Xcode 26): 1 NEW"
    assert any("| TapTests.testTour | **NEW** |" in line for line in mixed)
    assert any(line.startswith("| SwipeTests.testSwipeChangesTheClub | ui-query-timeout: ") for line in mixed)
    known = flakes_mod.report("ios (iOS 18)", [("(step)", "never finished bootstrapping")], flakes)
    assert known[0] == "### Failures: ios (iOS 18): all known flakes"
    assert flakes_mod.report("ios", [], flakes) == []


def test_main_reads_the_logs_and_prints_nothing_when_green(tmp_path, capsys):
    ui = tmp_path / "ui-tests.log"
    ui.write_text(UI_LOG)
    assert flakes_mod.main(["ios (newest Xcode)", str(tmp_path / "unit-tests.log"), str(ui)]) == 0
    assert "1 NEW" in capsys.readouterr().out
    ui.write_text("Test Case '-[RowFrogUITests.TapTests testTour]' passed (98.3 seconds).\n")
    assert flakes_mod.main(["ios", str(ui)]) == 0
    assert capsys.readouterr().out == ""


BUILD_LOG = """\
/Users/runner/work/RowFrog/RowFrog/ios/RowFrog/Views/ChartCard.swift:88:14: error: value of optional type 'Double?' must be unwrapped
/Users/runner/work/RowFrog/RowFrog/ios/RowFrog/Views/ChartCard.swift:88:14: error: value of optional type 'Double?' must be unwrapped
** TEST BUILD FAILED **
"""


def test_a_compile_error_is_named_as_such_not_as_a_new_flake():
    flakes = flakes_mod.load()
    found = flakes_mod.failures(BUILD_LOG, flakes)
    assert found == [("ChartCard.swift:88", "compile error: value of optional type 'Double?' must be unwrapped")]
    lines = flakes_mod.report("ios (Xcode 26)", found, flakes)
    assert lines[0] == "### Failures: ios (Xcode 26): COMPILE ERROR (1), the build failed on this SDK"
    assert any("| ChartCard.swift:88 | **compile error** |" in line for line in lines)
