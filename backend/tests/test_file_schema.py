"""The forecast run checks each /v1 file it writes against its schema (rowfrog/file_schema.py,
decision 0094): report only, with the result in the run's info."""

import importlib.util
import json
from pathlib import Path

import pytest

from rowfrog import file_schema

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("publish_static", ROOT / "scripts" / "publish_static.py")
publish = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(publish)

SAMPLE = json.loads((ROOT / "testdata" / "api" / "v1" / "clubs" / "mrc-1880" / "forecast").read_text())


def test_every_schema_loads_with_its_path():
    found = {name: pattern for pattern, name, _ in file_schema.load()}
    assert found["club-forecast.schema.json"].match("clubs/mrc-1880/forecast")
    assert not found["club-forecast.schema.json"].match("clubs/mrc-1880/models/icon/forecast")
    assert found["country-lakes.schema.json"].match("countries/de/lakes")
    assert found["lakes-index.schema.json"].match("lakes/index")


def test_a_good_file_passes_and_a_file_without_a_schema_is_not_counted():
    checker = file_schema.Checker(file_schema.load())
    assert checker.check("clubs/mrc-1880/forecast", SAMPLE) == []
    assert checker.check("status/model-runs", {"anything": 1}) == []
    assert (checker.checked, checker.bad, checker.result()) == (1, 0, "ok")


def test_a_bad_file_is_counted_and_the_first_problem_kept():
    checker = file_schema.Checker(file_schema.load())
    broken = {k: v for k, v in SAMPLE.items() if k != "clubId"}
    assert checker.check("clubs/a/forecast", broken) == ["$.clubId: missing"]
    checker.check("clubs/b/forecast", "not an object")
    assert (checker.checked, checker.bad) == (2, 2)
    assert checker.result() == "DIFF clubs/a/forecast $.clubId: missing"


def test_empty_visibility_and_rain_fit_but_are_counted():
    """Null visibility (no DWD VIS since Dec 2026, humidity missing) and null rain at the outlook's
    end are real data (owner, 12 Dec 2026); the run info counts them so a bug that empties them shows."""
    import copy
    body = copy.deepcopy(SAMPLE)
    body["hours"][0]["visibilityM"] = None
    body["hours"][1]["precipitationMm"] = None
    if body["hours"][2].get("nearby"):
        body["hours"][2]["nearby"]["visM"] = None
    body["outlook"][-1]["precipitationMm"] = None
    checker = file_schema.Checker(file_schema.load())
    assert checker.check("clubs/mrc-1880/forecast", body) == []
    hours, outlook = len(body["hours"]), len(body["outlook"])
    assert checker.nulls["$.hours[].visibilityM"][0] >= 1
    assert checker.nulls["$.hours[].visibilityM"][1] == hours
    assert checker.nulls["$.hours[].precipitationMm"][0] >= 1
    assert checker.nulls["$.outlook[].precipitationMm"][1] == outlook
    assert checker.nulls["$.outlook[].precipitationMm"][0] >= 1
    if body["hours"][2].get("nearby"):
        assert checker.nulls["$.hours[].nearby.visM"][0] >= 1
    assert checker.result() == "ok"


def test_a_warning_without_instruction_fits_but_is_counted():
    """Week 2 (19 Dec 2026): a DWD warning can come without an instruction; the app reads it as optional."""
    import copy
    body = copy.deepcopy(SAMPLE)
    body["warnings"]["items"][0]["instruction"] = None
    checker = file_schema.Checker(file_schema.load())
    assert checker.check("clubs/mrc-1880/forecast", body) == []
    assert checker.nulls["$.warnings.items[].instruction"] == [1, len(body["warnings"]["items"])]
    assert checker.result() == "ok"


def test_an_empty_outlook_feels_like_is_still_a_problem():
    """Those came from empty hours at the outlook's end, now cut off (open_meteo.without_empty_end)."""
    import copy
    body = copy.deepcopy(SAMPLE)
    body["outlook"][-1]["apparentTemperatureC"] = None
    body["outlook"][-1]["weatherCode"] = None
    assert len(file_schema.Checker(file_schema.load()).check("clubs/mrc-1880/forecast", body)) == 2


def test_a_text_where_a_number_belongs_is_still_a_problem():
    import copy
    body = copy.deepcopy(SAMPLE)
    body["hours"][0]["precipitationMm"] = "0.2"
    found = file_schema.Checker(file_schema.load()).check("clubs/mrc-1880/forecast", body)
    assert found == ["$.hours[0].precipitationMm: str where the schema says number/null"]


def test_the_quick_path_for_long_plain_arrays_still_names_the_bad_item():
    schema = {"type": "object", "properties": {"cells": {"type": "array", "items": {"type": "integer"}}}}
    assert file_schema.problems(schema, {"cells": list(range(1000))}) == []
    assert file_schema.problems(schema, {"cells": [1, 2, None, 4]}) == ["$.cells[2]: NoneType where the schema says integer"]
    nested = {"type": "array", "items": {"type": "array", "items": {"type": "number"}}}
    assert file_schema.problems(nested, [[1.0, 2.5], [3, "x"]]) == ["$[1][1]: str where the schema says number"]


def test_tuples_count_as_arrays_since_bodies_are_checked_before_writing():
    schema = {"type": "array", "items": {"type": "integer"}}
    assert file_schema.problems(schema, (1, 2)) == []
    assert file_schema.problems(schema, (1, "x")) == ["$[1]: str where the schema says integer"]


def test_an_unknown_keyword_is_reported_not_raised(tmp_path):
    (tmp_path / "x.schema.json").write_text(json.dumps({"title": "/v1/x/{id}", "minimum": 3}))
    checker = file_schema.Checker(file_schema.load(tmp_path))
    assert checker.check("x/1", 5) == ["x.schema.json: $: the checker doesn't know ['minimum']"]
    with pytest.raises(file_schema.UnknownKeyword):
        file_schema.problems({"minimum": 3}, 1)


def test_no_schema_folder_says_so(tmp_path):
    checker = file_schema.Checker(file_schema.load(tmp_path / "missing"))
    assert checker.check("clubs/a/forecast", SAMPLE) == []
    assert checker.result() == "no-schemas"


def test_the_run_still_writes_a_bad_file_and_its_info_says_so(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(publish.this_run, "schema_check", file_schema.Checker(file_schema.load()))
    monkeypatch.setattr(publish.this_run, "schema_seconds", 0.0)
    monkeypatch.setattr(publish.this_run, "schema_skipped", 0)
    monkeypatch.setattr(publish.this_run, "file_prints", None)
    monkeypatch.setattr(publish.this_run, "file_prints_root", tmp_path)
    monkeypatch.setattr(publish.this_run, "uploader", None)
    for i in range(5):
        publish.write(tmp_path / "clubs" / f"c{i}" / "forecast", {"generatedAt": f"2026-12-04T1{i}:00:00Z"})
    publish.write(tmp_path / "clubs" / "good" / "forecast", SAMPLE)
    assert (tmp_path / "clubs" / "c0" / "forecast").is_file()  # report only: still published
    info = publish.schema_info()
    assert info["schema"].startswith("DIFF clubs/c0/forecast $.")
    assert (info["schema_checked"], info["schema_bad"]) == (6, 5)
    assert info["schema_s"] >= 0
    # The good file's hours: none of its visibility values is null.
    vis = info["schema_nulls"]["$.hours[].visibilityM"]
    assert vis == {"null": sum(h.get("visibilityM") is None for h in SAMPLE["hours"]), "all": len(SAMPLE["hours"])}
    # Only the first problems are printed; the rest are counted.
    assert capsys.readouterr().out.count("  schema: ") == publish.SCHEMA_LINES_MAX
    # An unchanged file is not written again, so not checked again.
    publish.write(tmp_path / "clubs" / "good" / "forecast", SAMPLE)
    assert publish.schema_info()["schema_checked"] == 6


def test_past_the_time_budget_files_are_skipped_not_checked(tmp_path, monkeypatch):
    monkeypatch.setattr(publish.this_run, "schema_check", file_schema.Checker(file_schema.load()))
    monkeypatch.setattr(publish.this_run, "file_prints", None)
    monkeypatch.setattr(publish.this_run, "file_prints_root", tmp_path)
    monkeypatch.setattr(publish.this_run, "uploader", None)
    monkeypatch.setattr(publish.this_run, "schema_seconds", publish.SCHEMA_BUDGET_S)
    monkeypatch.setattr(publish.this_run, "schema_skipped", 0)
    publish.write(tmp_path / "clubs" / "late" / "forecast", {"generatedAt": "x"})
    info = publish.schema_info()
    assert (info["schema"], info["schema_checked"], info["schema_skipped"]) == ("ok", 0, 1)
    assert (tmp_path / "clubs" / "late" / "forecast").is_file()


def test_no_checker_no_info(monkeypatch):
    monkeypatch.setattr(publish.this_run, "schema_check", None)
    assert publish.schema_info() == {}


def test_the_ladder_run_list_fits():
    """Decision 0135: the ladder's runs per model, with DWD's time where known."""
    import copy
    body = copy.deepcopy(SAMPLE)
    body["weatherRun"] = {"model": "ICON-D2-RUC", "started": "2026-12-21T13:00:00+00:00", "available": "2026-12-21T13:47:00+00:00",
                          "runs": [{"model": "ICON-D2-RUC", "started": "2026-12-21T13:00:00+00:00", "available": "2026-12-21T13:47:00+00:00",
                                    "fromHour": 0, "toHour": 27},
                                   {"model": "ICON-D2", "started": "2026-12-21T09:00:00+00:00", "fromHour": 27, "toHour": 48}]}
    checker = file_schema.Checker(file_schema.load())
    assert checker.check("clubs/mrc-1880/forecast", body) == []
    body["weatherRun"]["runs"][1]["fromHour"] = "27"
    assert checker.check("clubs/mrc-1880/forecast", body) != []
