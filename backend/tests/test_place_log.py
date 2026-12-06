"""place_log.py: each club's and lake's share of the forecast run's calls, per UTC day (decision 0076)."""

import json
from datetime import date, datetime, timezone

import httpx

from rowfrog import place_log

NOW = datetime(2026, 11, 29, 10, 30, tzinfo=timezone.utc)
LINES = [
    {"service": "open-meteo", "category": "club-48h", "part": "used", "calls": 30.0},
    {"service": "open-meteo", "category": "sleet", "part": "used", "calls": 6.0},
    {"service": "open-meteo", "category": "lake-views", "part": "other", "calls": 100.0},
    {"service": "open-meteo", "category": "outlook", "part": "all", "calls": 50.0},
    {"service": "dwd", "category": "radar", "part": "all", "calls": 0.0},
]


def test_calls_are_split_by_weight_within_clubs_and_within_lakes():
    place_log.start()
    place_log.note("club", "a", True, 1.0)
    place_log.note("club", "b", False, 0.5)   # shares a launch point with c
    place_log.note("club", "c", False, 0.5)
    place_log.note("lake", "x", False, 30)
    place_log.note("lake", "y", True, 10)
    rows = {r["id"]: r for r in place_log.shares(LINES)}
    assert rows["a"] == {"kind": "club", "id": "a", "used": True, "fresh": 1, "points": 1.0, "calls": 18.0}
    assert rows["b"]["calls"] == rows["c"]["calls"] == 9.0
    assert rows["x"]["calls"] == 75.0 and rows["y"]["calls"] == 25.0 and rows["y"]["used"]


def test_a_day_file_adds_up_runs_and_is_sent_once_after_the_day(tmp_path, monkeypatch):
    monkeypatch.setenv("RW_USAGE_KEY", "secret")
    posts = []

    def answer(request):
        posts.append(json.loads(request.content))
        return httpx.Response(200, json={"ok": True})

    client = httpx.Client(transport=httpx.MockTransport(answer))
    row = {"kind": "club", "id": "a", "used": True, "fresh": 1, "points": 1.0, "calls": 18.0}
    place_log.add_to_day(tmp_path, date(2026, 11, 28), [row])
    place_log.add_to_day(tmp_path, date(2026, 11, 28), [row])
    place_log.add_to_day(tmp_path, date(2026, 11, 29), [row])
    assert place_log.send_finished_days(tmp_path, date(2026, 11, 29), client) == ["2026-11-28"]
    assert posts == [{"day": "2026-11-28", "places": [{**row, "fresh": 2, "points": 2.0, "calls": 36.0}]}]
    assert place_log.send_finished_days(tmp_path, date(2026, 11, 29), client) == []  # sent once
    assert len(posts) == 1


def test_an_unsent_day_waits_for_the_next_run(tmp_path, monkeypatch):
    monkeypatch.setenv("RW_USAGE_KEY", "secret")
    down = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(503)))
    up = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"ok": True})))
    place_log.add_to_day(tmp_path, date(2026, 11, 27), [])
    place_log.add_to_day(tmp_path, date(2026, 11, 28), [])
    assert place_log.send_finished_days(tmp_path, date(2026, 11, 29), down) == []
    assert place_log.send_finished_days(tmp_path, date(2026, 11, 29), up) == ["2026-11-27", "2026-11-28"]


def test_finish_never_raises_and_keeps_the_run(tmp_path, monkeypatch):
    monkeypatch.delenv("RW_USAGE_KEY", raising=False)
    place_log.start()
    place_log.note("lake", "x", False, 30)
    place_log.finish(LINES, tmp_path, NOW)
    data = json.loads((tmp_path / "places_2026-11-29.json").read_text())
    assert data["places"]["lake/x"]["calls"] == 100.0 and data["sent"] is False
    place_log.finish(LINES, None, NOW)  # no folder: nothing kept, no error


def test_report_places_posts_the_day_with_the_key(monkeypatch):
    from rowfrog import usage

    seen = []

    def answer(request):
        seen.append((request.url.path, request.headers["authorization"], json.loads(request.content)))
        return httpx.Response(200, json={"ok": True})

    monkeypatch.setenv("RW_USAGE_KEY", "secret")
    client = httpx.Client(transport=httpx.MockTransport(answer))
    assert usage.report_places({"day": "2026-11-28", "places": []}, client)
    assert seen == [("/places", "Bearer secret", {"day": "2026-11-28", "places": []})]
    monkeypatch.delenv("RW_USAGE_KEY")
    assert not usage.report_places({"day": "2026-11-28", "places": []}, client)
