"""The one-time move to the lower-case file names (rowfrog.file_names, decision 0099)."""

import json
from datetime import datetime, timedelta, timezone

from rowfrog import file_names

NOW = datetime(2026, 12, 7, 9, 0, tzinfo=timezone.utc)


def make(path, text="x\n"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def old_state(base):
    state = base / "state"
    make(state / "sources-status.json", "{}\n")
    make(state / "sources-status.json.lock", "")
    make(state / "call-log" / "2026-12-05.jsonl", '{"a": 1}\n')
    make(state / "call-log" / "places-2026-12-05.json", "{}\n")
    make(state / "water-log" / "satellite-water-2026-11.csv")
    make(state / "water-log" / "station-water-2026-12.csv")
    make(state / "lake-grids" / "ammersee.pickle")
    make(state / "dwd-ladder" / "compare-2026-12.jsonl")
    make(state / "copernicus-deferred.json", "{}\n")
    make(state / "site-files.txt.gz")
    make(state / "deleted-files.txt")
    make(state / "publish-weather.pickle")
    make(state / "timing" / "timing_2026-11.csv", "Date,UTC_Offset,run_utc\n2026-11-01 10:00:00,+01:00,x\n")
    make(state / "timing" / "timing_2026-12.2.csv", "Date,UTC_Offset,run_utc,more\n1,2,3,4\n")
    make(state / "timing" / "model-check_2026-12.csv", "Date,UTC_Offset,run_utc\n1,2,3\n")
    make(state / "timing" / "items-model-check-20261206T0440Z.csv", "kind,id\n")
    make(state / "timing" / "trace-publish-20261206T1200Z.tsv", "")
    make(base / "archive" / "2026" / "call-log-2026-11.jsonl.gz", "")
    return state


def test_every_old_name_moves_once_and_headers_go_lower_case(tmp_path):
    state = old_state(tmp_path)
    lines = file_names.migrate_state(state, state / "sources_status.json", NOW)
    assert lines and "headers in lower case" in lines[0]
    names = {p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*") if p.is_file() and not p.is_symlink()}
    assert {
        "state/sources_status.json",
        "state/call_log/2026-12-05.jsonl",
        "state/call_log/places_2026-12-05.json",
        "state/water_log/satellite_water_2026-11.csv",
        "state/water_log/station_water_2026-12.csv",
        "state/lake_grids/ammersee.pickle",
        "state/dwd_ladder/compare_2026-12.jsonl",
        "state/copernicus_deferred.json",
        "state/site_files.txt.gz",
        "state/deleted_files.txt",
        "state/publish_weather.pickle",
        "state/timing/publish_2026-11.csv",
        "state/timing/publish_2026-12.2.csv",
        "state/timing/model_check_2026-12.csv",
        "state/timing/items_model_check_20261206T0440Z.csv",
        "state/timing/trace_publish_20261206T1200Z.tsv",
        "archive/2026/call_log_2026-11.jsonl.gz",
    } <= names
    assert not any("-" in n.split("/")[-1].split("_20")[0] for n in names if "/timing/" in n)
    assert (state / "timing" / "publish_2026-11.csv").read_text().startswith("date,utc_offset,run_utc\n2026-11-01")
    assert (state / "timing" / "publish_2026-12.2.csv").read_text() == "date,utc_offset,run_utc,more\n1,2,3,4\n"
    assert not (state / "sources-status.json.lock").exists()
    # Links under the old names where something outside RowFrog may read them; none for the rest.
    assert (state / "sources-status.json").is_symlink() and (state / "sources-status.json").read_text() == "{}\n"
    assert (state / "call-log").is_symlink() and (state / "water-log").is_symlink() and (state / "dwd-ladder").is_symlink()
    assert not (state / "lake-grids").exists() and not (state / "copernicus-deferred.json").exists()
    # A second run finds nothing to do.
    assert file_names.migrate_state(state, state / "sources_status.json", NOW) == []


def test_the_links_go_after_30_days(tmp_path):
    state = old_state(tmp_path)
    file_names.migrate_state(state, state / "sources_status.json", NOW)
    assert json.loads((state / file_names.RECORD).read_text())
    assert file_names.migrate_state(state, state / "sources_status.json", NOW + timedelta(days=29)) == []
    lines = file_names.migrate_state(state, state / "sources_status.json", NOW + timedelta(days=30))
    assert lines == ["  file names: 5 links under the old names removed after 30 days"]
    assert not (state / "call-log").exists() and (state / "call_log" / "2026-12-05.jsonl").exists()
    assert not (state / file_names.RECORD).exists()


def test_an_old_status_file_named_by_sources_status_stays(tmp_path):
    state = old_state(tmp_path)
    file_names.migrate_state(state, state / "sources-status.json", NOW)  # SOURCES_STATUS still names the old file
    assert (state / "sources-status.json").is_file() and not (state / "sources-status.json").is_symlink()
    assert not (state / "sources_status.json").exists()


def test_a_folder_already_started_under_the_new_name_is_joined(tmp_path):
    state = old_state(tmp_path)
    make(state / "call_log" / "2026-12-06.jsonl")
    file_names.migrate_state(state, state / "sources_status.json", NOW)
    assert sorted(p.name for p in (state / "call_log").iterdir()) == ["2026-12-05.jsonl", "2026-12-06.jsonl",
                                                                     "places_2026-12-05.json"]
    assert (state / "call-log").is_symlink()


def test_the_model_check_store(tmp_path):
    # The store is a git clone that commits all it holds: no link, no lock or record file in it.
    tmp_path = tmp_path / "model_check_store"
    make(tmp_path / "summary-history.jsonl", "{}\n")
    make(tmp_path / "measured" / "gkd" / "water-16005701.csv")
    make(tmp_path / "measured" / "gkd" / "wind_200057.csv")
    make(tmp_path / "forecasts" / "2026" / "12" / "06-04-app.csv.gz")
    make(tmp_path / "forecasts" / "2026" / "12" / "06-04.csv.gz")
    file_names.migrate_store(tmp_path, NOW)
    assert (tmp_path / "summary_history.jsonl").is_file() and not (tmp_path / "summary-history.jsonl").exists()
    assert sorted(p.name for p in (tmp_path / "measured" / "gkd").iterdir()) == ["water_16005701.csv", "wind_200057.csv"]
    assert sorted(p.name for p in (tmp_path / "forecasts" / "2026" / "12").iterdir()) == ["06-04.csv.gz", "06-04_app.csv.gz"]
    assert not [p for p in tmp_path.iterdir() if p.name.startswith(".")]


def test_a_missing_folder_is_left_alone(tmp_path):
    assert file_names.migrate_state(tmp_path / "nothing", None, NOW) == []
