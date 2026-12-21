"""Helper counts by the fixed table or by the work expected (decision 0101)."""

import pytest

from rowfrog import cores, helper_plan, timing


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    for name in ("RW_HELPERS", "CLUB_WORKERS", "LAKE_VIEW_WORKERS", "MAP_WORKERS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(helper_plan, "HISTORY", {"items": {}, "start": {}})
    monkeypatch.setattr(helper_plan, "CHOSEN", {})
    monkeypatch.setattr(helper_plan, "RUN_KIND", "all clubs · ladder on")
    monkeypatch.setattr(cores.os, "process_cpu_count", lambda: 4)


def history(per_item, start, pool="club builds"):
    helper_plan.HISTORY["items"][helper_plan.kind(pool)] = [per_item]
    helper_plan.HISTORY["start"][pool] = [start]


def test_fixed_keeps_the_floor(monkeypatch):
    monkeypatch.setenv("RW_HELPERS", "fixed")
    history(0.01, 100)  # would be "no helpers" by work; fixed ignores it
    assert helper_plan.count("club builds", 39, 40) == 1
    assert helper_plan.count("club builds", 40, 40) == 4
    assert helper_plan.CHOSEN["club builds"].reason == "4 cores"
    assert helper_plan.CHOSEN["club builds"].other == 1  # what dynamic would have used


@pytest.mark.parametrize("items, per_item, start, expected", [
    (45, 0.3, 6.0, 2),     # 13.5 s work ÷ 6 s start
    (45, 0.3, 9.0, 1),     # 1.5 helpers: none
    (100, 0.3, 3.0, 4),    # 10, capped at the cores
    (450, 0.3, 3.0, 4),
])
def test_dynamic_divides_the_work_by_the_start_cost(monkeypatch, items, per_item, start, expected):
    monkeypatch.setenv("RW_HELPERS", "dynamic")
    history(per_item, start)
    assert helper_plan.count("club builds", items, 40) == expected
    assert helper_plan.CHOSEN["club builds"].other == 4


def test_dynamic_never_goes_below_the_floor_nor_helps_on_two_cores(monkeypatch):
    monkeypatch.setenv("RW_HELPERS", "dynamic")
    history(10.0, 0.1)
    assert helper_plan.count("club builds", 39, 40) == 1
    monkeypatch.setattr(cores.os, "process_cpu_count", lambda: 2)
    assert helper_plan.count("club builds", 400, 40) == 1


def test_dynamic_without_history_uses_the_fixed_table(monkeypatch, capsys):
    monkeypatch.setenv("RW_HELPERS", "dynamic")
    history(0.3, 3.0, pool="lake views")  # another pool's history does not count
    assert helper_plan.count("club builds", 100, 40) == 4
    assert "  helpers: club builds 4 dynamic, fixed 4 (no history yet, fixed table)" in capsys.readouterr().out


def test_history_is_kept_by_run_kind(monkeypatch):
    monkeypatch.setenv("RW_HELPERS", "dynamic")
    history(0.3, 6.0)
    assert helper_plan.count("club builds", 45, 40) == 2
    monkeypatch.setattr(helper_plan, "RUN_KIND", "all clubs · ladder off")
    assert helper_plan.CHOSEN["club builds"].reason.startswith("13.5 s work")
    assert helper_plan.count("club builds", 45, 40) == 4  # no history for this kind yet


@pytest.mark.parametrize("value, expected", [
    (None, "dynamic"),         # the default since the Pi trial (decision 0132)
    ("fixed", "fixed"),
    (" Fixed ", "fixed"),
    ("dynamic", "dynamic"),
    ("alternate", "dynamic"),  # the trial's old setting, still in the Pi's env until removed
])
def test_dynamic_is_the_default(monkeypatch, value, expected):
    if value is not None:
        monkeypatch.setenv("RW_HELPERS", value)
    assert helper_plan.mode() == expected


def test_the_pool_setting_still_wins(monkeypatch, capsys):
    monkeypatch.setenv("CLUB_WORKERS", "2")
    assert helper_plan.count("club builds", 100, 40, "CLUB_WORKERS") == 2
    assert helper_plan.count("club builds", 10, 40, "CLUB_WORKERS") == 1  # the floor stays
    assert "  helpers: club builds 2 dynamic, fixed 4 (CLUB_WORKERS set)" in capsys.readouterr().out


def test_measured_keeps_the_last_ten_medians():
    for n in range(12):
        helper_plan.measured("map steps", [n, n + 1.0, n + 2.0], [3.0, 5.0])
    kept = helper_plan.HISTORY["items"][helper_plan.kind("map steps")]
    assert kept == [float(n + 1) for n in range(2, 12)]
    assert helper_plan.HISTORY["start"]["map steps"] == [4.0] * 10
    helper_plan.measured("lake views", [], [])
    assert helper_plan.kind("lake views") not in helper_plan.HISTORY["items"]


def test_a_helper_reports_its_start_once(monkeypatch):
    monkeypatch.setattr(helper_plan, "_started_reported", False)
    first = helper_plan.in_helper(lambda x: x * 2, 3)
    assert first[0] == 6 and first[1] is not None and first[1] >= 0
    assert helper_plan.in_helper(lambda x: x * 2, 4) == (8, None)


@pytest.mark.parametrize("saved", [None, {}, {"items": []}, "old"])
def test_an_old_state_starts_without_history(saved):
    helper_plan.load(saved)
    assert helper_plan.HISTORY == {"items": {}, "start": {}}
    helper_plan.load({"items": {"a": [1.0]}, "start": {"b": [2.0]}})
    assert helper_plan.HISTORY == {"items": {"a": [1.0]}, "start": {"b": [2.0]}}


def test_every_run_writes_the_same_columns(monkeypatch):
    monkeypatch.setattr(timing, "TIMING", timing.Timing("publish", None))
    helper_plan.count("map steps", 33, 10)
    helper_plan.to_timing()
    assert timing.TIMING.values == {
        "helpers_dynamic": 1, "club_builds_helpers": 0, "club_builds_helpers_other": 0,
        "lake_views_helpers": 0, "lake_views_helpers_other": 0, "map_steps_helpers": 4, "map_steps_helpers_other": 4,
    }
