"""river_gauge_compare.py: our gauge file against PEGELONLINE's station list (made-up stations here)."""
import importlib.util
import json
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
spec = importlib.util.spec_from_file_location("river_gauge_compare", SCRIPTS / "river_gauge_compare.py")
compare = importlib.util.module_from_spec(spec)
spec.loader.exec_module(compare)


def gauge(uuid, name, series, q_min=None):
    g = {"network": "pegelonline", "id": uuid, "name": name, "series": series}
    if q_min is not None:
        g["qMinCm"] = q_min
    return g


LEVEL_AT = "2026-12-17T18:45:00+01:00"


def station(uuid, w, q=None, remark=None, q_at="2026-12-17T18:30:00+01:00"):
    ts = [{"shortname": "W", "currentMeasurement": {"timestamp": LEVEL_AT, "value": w}}]
    if q is not None:
        ts.append({"shortname": "Q", "currentMeasurement": {"timestamp": q_at, "value": q}})
    s = {"uuid": uuid, "shortname": uuid, "timeseries": ts}
    if remark:
        s["remark"] = remark
    return s


OURS = {"clubs": {
    "hd-1": gauge("hd", "Heidelberg Up", ["Q", "W"], 221.0),
    "hd-2": gauge("hd", "Heidelberg Up", ["Q", "W"], 221.0),
    "fulda": gauge("gh", "Guntershausen", ["Q", "W"]),
    "main": gauge("kh", "Kleinheubach", ["W"]),
    "rhein": gauge("wesel", "Wesel", ["Q", "W"], 70.0),
    "gone": gauge("old", "Old Gauge", ["W"]),
    "swiss": {"network": "bafu", "id": "2099", "name": "Zürich", "series": ["W"]},
}}


def test_compare_finds_what_changed():
    stations = [
        station("hd", 203, remark="Abflussermittlung unter W=221cm nicht möglich"),
        station("gh", 120, q=40, q_at="2026-12-17T05:00:00+01:00"),
        station("kh", 171, q=254),
        station("wesel", 355, q=2030, remark="Abflussermittlung unter W = 70cm aktuell nicht möglich"),
    ]
    diffs, notes = compare.compare(OURS, stations)
    assert diffs == [
        "Guntershausen: newest Q 14 h older than the level (1 clubs)",
        "Kleinheubach: new series Q (1 clubs)",
        "Old Gauge: gone from PEGELONLINE (1 clubs)",
    ]
    assert notes == ["Heidelberg Up: no Q now, level 203 cm below 221 cm, as expected (2 clubs)"]


def test_compare_flags_missing_q_above_the_limit_and_a_changed_limit():
    stations = [
        station("hd", 240, remark="Abflussermittlung unter W=230cm nicht möglich"),
        station("gh", 120, q=40), station("kh", 171), station("old", 100),
        station("wesel", 355, q=2030, remark="Abflussermittlung unter W = 70cm aktuell nicht möglich"),
    ]
    diffs, notes = compare.compare(OURS, stations)
    assert "Heidelberg Up: series Q gone (2 clubs)" in diffs
    assert any(d.startswith("Heidelberg Up: discharge limit 221.0 -> 230.0 cm") for d in diffs)
    assert notes == []


def test_level_below_the_limit_with_q_still_served_is_a_note():
    stations = [
        station("hd", 215, q=30, remark="Abflussermittlung unter W=221cm nicht möglich"),
        station("gh", 120, q=40), station("kh", 171), station("old", 100),
        station("wesel", 355, q=2030, remark="Abflussermittlung unter W = 70cm aktuell nicht möglich"),
    ]
    diffs, notes = compare.compare(OURS, stations)
    assert diffs == [] and notes == ["Heidelberg Up: level 215 cm below 221 cm, Q still served"]


def test_main_reads_a_saved_station_list(tmp_path, monkeypatch, capsys):
    gauges, saved = tmp_path / "river-gauges.json", tmp_path / "stations.json"
    gauges.write_text(json.dumps(OURS), encoding="utf-8")
    saved.write_text(json.dumps([station("hd", 203, remark="Abflussermittlung unter W=221cm nicht möglich"),
                                 station("gh", 120, q=40), station("kh", 171), station("old", 100),
                                 station("wesel", 355, q=2030, remark="Abflussermittlung unter W = 70cm aktuell nicht möglich")]),
                     encoding="utf-8")
    monkeypatch.setattr(compare, "PATH", gauges)
    monkeypatch.setattr(compare.sys, "argv", ["river_gauge_compare.py", "--stations", str(saved)])
    assert compare.main() == 0
    out = capsys.readouterr().out
    assert "5 gauges compared with 5 PEGELONLINE stations" in out and "no differences" in out and "as expected" in out
    saved.write_text(json.dumps([station("hd", 203)]), encoding="utf-8")
    assert compare.main() == 1
    assert "DIFFERS: Old Gauge: gone from PEGELONLINE" in capsys.readouterr().out
