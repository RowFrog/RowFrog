"""Timing logs (timing.py): steps, waits, items and the run's CSV row."""

import csv
import functools
import time

import pytest

from rowfrog import timing


@pytest.fixture
def clock(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(timing.time, "monotonic", lambda: now[0])
    return now


@pytest.fixture
def run(tmp_path, monkeypatch):
    monkeypatch.delenv("TIMING_DIR", raising=False)
    monkeypatch.setenv("RW_TIMING", "detail")
    t = timing.start("publish", tmp_path / "timing")
    yield t
    timing.TIMING = None


def test_lines_name_steps_waits_items_and_requests(run, capsys):
    with timing.step("club weather"):
        timing.wait("open-meteo pacing", 1.5)
        run.request("openmeteo", time.monotonic() - 0.4, time.monotonic(), "ok")
        run.request("openmeteo", time.monotonic() - 0.2, time.monotonic(), "http-503")
    with timing.step("club builds"):
        for i, s in enumerate((0.5, 3.0, 1.0)):
            timing.item("club builds", f"club-{i}", s, s)
    lines = timing.finish("all")
    text = "\n".join(lines)
    assert lines[0].startswith("  times: run ")
    assert "club weather" in text and "wait 1.5 (open-meteo pacing 1.5) · cpu" in text
    assert " = net" not in text and "idle" not in text  # side by side: net, wait and CPU overlap
    assert "  net: openmeteo 2 req" in text and "(http-503×1)" in text
    assert "  net answers: openmeteo p50" in text
    assert "  wait: open-meteo pacing 1× 1.5 s" in text
    assert "  slowest club builds: club-1 3.0, club-2 1.0, club-0 0.5 s (3 in 4.5 s)" in text
    assert capsys.readouterr().out.count("times:") == 1


def test_one_csv_row_per_run_and_an_items_file(run, tmp_path):
    with timing.step("pictures"):
        timing.item("pictures", "bodensee", 12.0, None, 129.0)
    timing.finish("confirmed")
    timing.start("publish", tmp_path / "timing")
    timing.finish("confirmed")
    files = sorted((tmp_path / "timing").glob("publish_*.csv"))
    assert len(files) == 1
    rows = list(csv.DictReader(files[0].open()))
    assert len(rows) == 2
    assert rows[0]["date"] and rows[0]["utc_offset"].count(":") == 1
    assert rows[0]["pictures_s"] != "" and rows[0]["club_builds_s"] == ""
    items = list((tmp_path / "timing").glob("items_publish_*.csv"))
    assert items
    assert "bodensee,12.000,,129.000" in items[0].read_text()


def test_a_new_column_set_starts_a_new_file(run, tmp_path):
    timing.finish()
    month = next((tmp_path / "timing").glob("publish_*.csv"))
    month.write_text("Date,other\n1,2\n")
    timing.start("publish", tmp_path / "timing")
    timing.finish()
    assert len(list((tmp_path / "timing").glob("publish_*.csv"))) == 2


def test_net_counts_wall_time_with_a_request_open_once(run):
    t0 = time.monotonic()
    run.request("dwd", t0, t0 + 2, "ok")
    run.request("dwd", t0 + 1, t0 + 3, "ok")  # overlaps: 3 s open, 4 s in flight
    run.request("gkd", t0 + 5, t0 + 6, "ok")
    assert run._net_wall([(t0, t0 + 10)]) == pytest.approx(4.0)
    assert run._net_wall([(t0 + 2.5, t0 + 5.5)]) == pytest.approx(1.0)


def test_timed_gives_seconds_and_cpu_for_helper_processes():
    result, seconds, cpu = functools.partial(timing.timed, sum)([1, 2, 3])
    assert result == 6 and seconds >= 0 and cpu >= 0


def test_level_from_rw_timing(monkeypatch):
    monkeypatch.setenv("RW_TIMING", "trace")
    assert timing.level() == 3
    monkeypatch.setenv("RW_TIMING", "summary")
    assert timing.level() == 1
    monkeypatch.delenv("RW_TIMING")
    assert timing.level() == 2  # detail is the default (owner, 29 Nov 2026)


def test_nothing_recorded_without_start():
    timing.TIMING = None
    with timing.step("x"):
        timing.wait("y", 1)
        timing.item("z", "a", 1)
    assert timing.finish() == []


def test_trace_items_carry_their_start_so_requests_can_be_matched_to_a_club(tmp_path, monkeypatch, clock):
    """Club inputs are loaded one club after another: a request belongs to the club whose
    item spans it (29 Nov 2026: which requests make up the 127 s of club inputs?)."""
    monkeypatch.delenv("TIMING_DIR", raising=False)
    monkeypatch.setenv("RW_TIMING", "trace")
    t = timing.start("publish", tmp_path / "timing")
    try:
        clock[0] += 10
        t.request("pegelonline", clock[0] + 1, clock[0] + 3, "ok", "/stations/x")
        clock[0] += 5
        timing.item("club inputs", "club-a", 5.0, 0.1)
        timing.finish("all")
    finally:
        timing.TIMING = None
    rows = [r.split("\t") for r in next((tmp_path / "timing").glob("trace_publish_*.tsv")).read_text().splitlines()]
    request = next(r for r in rows if r[0] == "request")
    item = next(r for r in rows if r[0] == "item")
    assert item[1:3] == ["club inputs", "club-a"] and float(item[3]) == pytest.approx(10.0)
    assert float(item[3]) <= float(request[3]) <= float(item[3]) + float(item[4])


def test_a_step_line_names_helper_cpu_disk_writes_parts_and_bytes(run, monkeypatch):
    """A step entered twice shows its parts; helper CPU, bytes written and the bytes a source
    received appear once they are worth naming."""
    from types import SimpleNamespace

    from rowfrog import source_status

    for _ in range(2):
        with timing.step("lake views"):
            pass
    step = run.steps["lake views"]
    step.cpu_helpers, step.write_bytes = 2.25, 3_400_000
    run.request("openmeteo", time.monotonic() - 0.4, time.monotonic(), "ok")
    monkeypatch.setattr(source_status, "RECORDER",
                        SimpleNamespace(tallies={"openmeteo": SimpleNamespace(bytes_in=2_500_000, bytes_out=10)}))
    text = "\n".join(timing.finish("all"))
    assert " · helpers cpu 2.2 · wrote 3.4 MB (parts " in text
    assert "  net: openmeteo 1 req 0.4 s 2.5 MB" in text
