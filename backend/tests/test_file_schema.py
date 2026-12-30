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


# ---- the quick check (fits files without problem lines; problems() runs only for a file that doesn't fit)

LAKE = json.loads((ROOT / "testdata" / "api" / "v1" / "lakes" / "starnberger-see" / "view").read_text())
WRONG = [None, "x", 1.5, 7, True, [1], {}]


def _leaves(value, path=()):
    if isinstance(value, dict):
        for k, v in value.items():
            yield from _leaves(v, path + (k,))
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from _leaves(v, path + (i,))
    if path:
        yield path


def _broken_copies(body, count, seed):
    """`count` copies of `body`, each with one value somewhere replaced by a wrong one or dropped.
    Only the containers on the way to that value are copied; the rest is shared with `body`, which
    stays as it is (a deep copy of the lake view took about 15 ms, 300 times per run)."""
    import copy
    import random
    rng = random.Random(seed)
    places = list(_leaves(body))
    for _ in range(count):
        *parents, last = rng.choice(places)
        broken = holder = copy.copy(body)
        for k in parents:
            holder[k] = copy.copy(holder[k])
            holder = holder[k]
        if isinstance(holder, dict) and rng.random() < 0.2:
            del holder[last]
        else:
            holder[last] = rng.choice(WRONG)
        yield broken


def _slow(checker, monkeypatch):
    monkeypatch.setattr(checker, "_fits_quickly", lambda name, body: False)
    return checker


def _summary(checker):
    return checker.checked, checker.bad, checker.result(), checker.nulls


@pytest.mark.parametrize(("relative", "body"), [("clubs/mrc-1880/forecast", SAMPLE), ("lakes/starnberger-see/view", LAKE)])
def test_the_quick_check_gives_the_same_results_as_problems(relative, body, monkeypatch):
    before = json.dumps(body)
    files = [body, *_broken_copies(body, 300, seed=len(relative))]
    quick = file_schema.Checker(file_schema.load())
    slow = _slow(file_schema.Checker(file_schema.load()), monkeypatch)
    assert [quick.check(relative, f) for f in files] == [slow.check(relative, f) for f in files]
    assert _summary(quick) == _summary(slow)
    assert 0 < quick.bad < len(files)
    assert json.dumps(body) == before, "the broken copies share parts of body but never change it"


def test_a_file_that_does_not_fit_counts_its_nulls_once():
    """The quick check counts nulls as it goes; when the file doesn't fit, problems() counts them
    again, so the quick counts of that file are dropped."""
    import copy
    body = copy.deepcopy(SAMPLE)
    body["hours"][0]["visibilityM"] = None
    del body["clubId"]
    checker = file_schema.Checker(file_schema.load())
    assert checker.check("clubs/mrc-1880/forecast", body) == ["$.clubId: missing"]
    assert checker.nulls["$.hours[].visibilityM"][1] == len(body["hours"])


@pytest.mark.parametrize("types", [["number"], ["integer"], ["string"], ["boolean"], ["number", "null"], ["integer", "null"],
                                   ["string", "null"], ["number", "string"]])
def test_plain_arrays_are_judged_as_value_by_value(types):
    import numpy as np
    values = [1, 2.5, -0.0, True, False, None, "x", "", np.float64(1.5), np.int64(3), [1], {}]
    schema = {"type": "array", "items": {"type": types}}
    for v in values:
        array = [1, 2] if "number" in types or "integer" in types else ["a", None] if "null" in types else ["a"]
        array = [*array, v]
        assert file_schema._quick(schema)(array, {}, None) == (file_schema.problems(schema, array) == []), (types, v)
        assert file_schema._quick(schema)(tuple(array), {}, None) == (file_schema.problems(schema, tuple(array)) == [])


def test_a_map_counts_nulls_by_key_and_checks_every_other_key():
    schema = {"type": "object", "properties": {"n": {"type": "integer"}},
              "additionalProperties": {"type": ["number", "null"], "x-count-null": True}}
    checker = file_schema.Checker([(file_schema._pattern("/v1/m/{id}"), "m.schema.json", schema)])
    assert checker.check("m/1", {"n": 1, "a": None, "b[2]": 2.0}) == []
    assert checker.nulls == {"$.a": [1, 1], "$.b[]": [0, 1]}
    assert checker.check("m/2", {"n": 1, "a": "x"}) == ["$.a: str where the schema says number/null"]
    assert checker.check("m/3", {"n": "1"}) == ["$.n: str where the schema says integer"]


def test_an_enum_and_a_type_list_in_the_quick_check():
    schema = {"type": "object", "required": ["k"], "properties": {"k": {"type": ["string", "integer", "boolean"], "enum": ["a", 1]}}}
    quick = file_schema._quick(schema)
    assert quick({"k": "a"}, {}, None) and quick({"k": 1}, {}, None)
    assert not quick({"k": "b"}, {}, None) and not quick({"k": 1.5}, {}, None) and not quick({}, {}, None)
    assert quick("a string where an object belongs", {}, None) is False
    assert file_schema._quick({"properties": {}})("anything", {}, None)
