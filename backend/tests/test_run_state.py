"""RunState: one object holds what the API keeps within a process."""

from datetime import datetime, timezone

from rowfrog import api
from rowfrog.run_state import WATER_NETWORK_NAMES, RunState, WaterCounts


def test_a_new_run_state_starts_empty():
    run = RunState()
    assert run.forecasts == {} and run.water == {} and run.failed_at == {} and run.nearby == {}
    assert run.lake_areas is None and run.lake_areas_note is None
    assert run.air_days_failed == 0 and run.air_days_paused_until == 0.0
    assert set(run.water_counts) == set(WATER_NETWORK_NAMES)


def test_two_run_states_share_nothing():
    one, two = RunState(), RunState()
    one.forecasts["club"] = (1.0, ())
    one.water_counts["gkd"].asked.add("gkd:1")
    assert two.forecasts == {} and two.water_counts["gkd"].asked == set()


def test_reset_water_counts_gives_fresh_counts():
    run = RunState()
    run.water_counts["gkd"].asked.add("gkd:1")
    run.water_counts["other"] = WaterCounts()
    run.reset_water_counts()
    assert set(run.water_counts) == set(WATER_NETWORK_NAMES)
    assert run.water_counts["gkd"].asked == set()


def test_water_counts_line():
    counts = WaterCounts()
    counts.asked = {"gkd:1", "gkd:2"}
    counts.requests = {"gkd:1": 2, "gkd:2": 1}
    counts.readings = {"gkd:1": datetime(2026, 12, 13, 9, 5, tzinfo=timezone.utc)}
    counts.failed = {"gkd:2"}
    assert counts.line("gkd") == (
        "GKD: 2 stations asked, 3 requests (at most 2 per station), 1 with a value"
        " (newest 13 Dec 09:05 UTC, oldest 13 Dec 09:05 UTC), 0 of them the last good reading, 1 failed,"
        " 0 skipped (firewall pause), 0 skipped (recent failure)"
    )


def test_the_api_keeps_its_state_on_one_run_state():
    assert isinstance(api.run, RunState)
    api.reset_water_counts()
    assert all(not c.asked for c in api.run.water_counts.values())
