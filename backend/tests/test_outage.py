"""The outage rule (outage.py): sources and the network that are down are not waited for."""

import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from rowfrog import outage


def req(url="https://maps.dwd.de/geoserver/x", method="GET"):
    return httpx.Request(method, url)


def ok():
    return httpx.Response(200)


@pytest.fixture
def clock(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(outage.time, "monotonic", lambda: now[0])
    return now


def guard(**kw):
    return outage.Guard(checker=lambda: (True, "router ok, DNS ok, tcp ok"), **kw)


def test_connect_timeout_is_capped_at_10_s(clock):
    g = guard()
    r = httpx.Request("GET", "https://maps.dwd.de/x", extensions={"timeout": {"connect": 30, "read": 30, "write": 30, "pool": 30}})
    g.before("dwd", r)
    assert r.extensions["timeout"]["connect"] == 10.0
    assert r.extensions["timeout"]["read"] == 30


def test_down_after_three_failed_connects_and_test_calls_after_30_60_120_s(clock):
    g = guard()
    for _ in range(2):  # 29 Nov 2026: two slow connects in DWD's radar burst were a false alarm
        g.after("dwd", req(), None, httpx.ConnectError("no"))
        g.before("dwd", req())  # still sent
    g.after("dwd", req(), None, httpx.ConnectError("no"))
    with pytest.raises(outage.SourceDown):
        g.before("dwd", req())
    assert g.sources["dwd"].skipped == 1
    for wait in (30, 60, 120, 120):
        clock[0] += wait - 1
        with pytest.raises(outage.SourceDown):
            g.before("dwd", req())
        clock[0] += 1
        g.before("dwd", req())  # the test call goes out
        with pytest.raises(outage.SourceDown):
            g.before("dwd", req())  # only one at a time
        g.after("dwd", req(), None, httpx.ConnectTimeout("no"))
    clock[0] += 120
    g.before("dwd", req())
    g.after("dwd", req(), ok(), None)
    g.before("dwd", req())  # up again
    assert "dwd down" in g.line() and "3 failed connects" in g.line() and "5 test calls" in g.line()


def test_three_timeouts_or_5xx_take_a_source_down_but_4xx_and_429_never(clock):
    g = guard()
    for _ in range(10):
        g.after("openmeteo", req(), httpx.Response(429), None)
        g.after("openmeteo", req(), httpx.Response(404), None)
    g.before("openmeteo", req())
    g.after("openmeteo", req(), httpx.Response(502), None)
    g.after("openmeteo", req(), None, httpx.ReadTimeout("slow"))
    g.before("openmeteo", req())
    g.after("openmeteo", req(), httpx.Response(503), None)
    with pytest.raises(outage.SourceDown):
        g.before("openmeteo", req())


def test_a_success_resets_the_count(clock):
    g = guard()
    for _ in range(5):
        g.after("gkd", req(), None, httpx.ReadTimeout("slow"))
        g.after("gkd", req(), None, httpx.ReadTimeout("slow"))
        g.after("gkd", req(), ok(), None)
    g.before("gkd", req())
    assert g.line() == "  outage: none"


def test_a_source_that_failed_last_run_goes_down_at_its_first_failure(clock, tmp_path):
    status = tmp_path / "sources_status.json"
    status.write_text(json.dumps({"version": 1, "sources": {
        "dwd": {"last_ok": "2026-11-24T06:40:00Z", "last_fail": "2026-11-24T07:55:00Z"},
        "gkd": {"last_ok": "2026-11-24T08:00:00Z", "last_fail": "2026-11-24T07:00:00Z"},
    }}))
    assert outage.on_trial_from(status) == {"dwd"}
    g = guard(on_trial={"dwd"})
    g.after("dwd", req(), None, httpx.ReadTimeout("slow"))
    with pytest.raises(outage.SourceDown):
        g.before("dwd", req())
    assert "failed in the last run" in g.line()


def test_network_down_stops_every_source_until_a_check_passes(clock):
    results = [(False, "router ok, DNS failed, tcp failed")]
    g = outage.Guard(checker=lambda: results[0])
    g.after("github", req("https://github.com/x"), None, httpx.ConnectError("no"))
    for source in ("dwd", "openmeteo", "r2"):
        with pytest.raises(outage.SourceDown):
            g.before(source, req())
    clock[0] += 30
    with pytest.raises(outage.SourceDown):  # the check fails again: next one after 60 s
        g.before("dwd", req())
    clock[0] += 59
    with pytest.raises(outage.SourceDown):
        g.before("dwd", req())
    results[0] = (True, "router ok, DNS ok, tcp ok")
    clock[0] += 1
    g.before("dwd", req())
    assert "network down" in g.line() and "DNS failed" in g.line()


def test_network_is_checked_at_most_every_30_s(clock):
    calls = []
    g = outage.Guard(checker=lambda: calls.append(1) or (True, "ok"))
    g.after("dwd", req(), None, httpx.ConnectError("no"))
    g.after("gkd", req(), None, httpx.ConnectError("no"))
    clock[0] += 31
    g.after("bafu", req(), None, httpx.ConnectError("no"))
    assert len(calls) == 2


def test_only_a_dropped_get_is_retried():
    g = guard()
    assert g.retry("dwd", req(), httpx.RemoteProtocolError("closed"))
    assert not g.retry("dwd", req(method="POST"), httpx.RemoteProtocolError("closed"))
    assert not g.retry("dwd", req(), httpx.ReadTimeout("slow"))
    assert not g.retry("dwd", req(), httpx.ConnectError("no"))


def test_monitor_hint_counts_only_down_or_lan_under_6_minutes(tmp_path):
    path = tmp_path / "services_state.json"
    now = datetime(2026, 11, 24, 7, 50, tzinfo=UTC)

    def put(state, age_min):
        t = (now - timedelta(minutes=age_min)).strftime("%Y-%m-%dT%H:%M:%SZ")
        path.write_text(json.dumps({"state": state, "time": t, "failed": [], "router_loss": 0.0}))
        return outage.monitor_hint(path, now)

    assert put("down", 2) == "down"
    assert put("lan", 5.9) == "lan"
    assert put("down", 7) is None
    assert put("partial", 1) is None  # 24 Nov 2026: partial, never down
    assert put("ok", 1) is None
    path.write_text("not json")
    assert outage.monitor_hint(path, now) is None
    assert outage.monitor_hint(tmp_path / "missing.json", now) is None


def test_own_retry_only_without_the_rule_or_for_answers_that_are_not_errors(monkeypatch):
    monkeypatch.setattr(outage, "GUARD", None)
    assert outage.own_retry(httpx.ReadTimeout("slow"))
    assert not outage.own_retry(outage.SourceDown("down"))
    monkeypatch.setattr(outage, "GUARD", guard())
    assert not outage.own_retry(httpx.ReadTimeout("slow"))
    assert not outage.own_retry(status=503)
    assert outage.own_retry(ValueError("XML instead of JSON"))
    assert outage.own_retry(status=404)


def test_the_request_hook_skips_a_down_source_without_sending(monkeypatch):
    """Through source_status's hook on httpx's real transport: a closed local port as the source."""
    import socket

    from rowfrog import source_status

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]  # closed again: connects are refused
    source_status.hook_httpx()
    g = guard()
    monkeypatch.setattr(source_status, "GUARD", g)
    monkeypatch.setattr(source_status, "source_for", lambda host: "dwd" if host == "127.0.0.1" else None)
    seen = []
    monkeypatch.setattr(source_status, "TIMERS", [lambda exchange: seen.append(exchange.error)])
    with httpx.Client() as client:
        for _ in range(3):
            with pytest.raises(httpx.ConnectError) as e:
                client.get(f"http://127.0.0.1:{port}/x")
            assert not isinstance(e.value, outage.SourceDown)
        with pytest.raises(outage.SourceDown):
            client.get(f"http://127.0.0.1:{port}/x")
    assert len(seen) == 3  # the fourth was never sent
    assert isinstance(outage.SourceDown("x"), httpx.ConnectError)  # callers handle it as a failed connect


def test_dropped_and_other_errors_are_not_counted_outside_a_test_call(clock):
    g = guard()
    for _ in range(5):
        g.after("gkd", req(), None, httpx.ReadError("dropped"))
        g.after("gkd", req(), None, ValueError("bad body"))
    g.before("gkd", req())  # still sent
    assert g.line() == "  outage: none"


def test_a_busy_answer_while_down_only_moves_the_next_test_call(clock):
    g = guard()
    for _ in range(3):
        g.after("dwd", req(), None, httpx.ConnectError("no"))
    clock[0] += 30
    busy = httpx.Request("GET", "https://maps.dwd.de/x", extensions={outage.BUSY_IS_NOT_DOWN: True})
    g.before("dwd", busy)  # the test call goes out
    g.after("dwd", busy, httpx.Response(503), None)
    assert g.sources["dwd"].timeouts == 0
    clock[0] += 59
    with pytest.raises(outage.SourceDown):
        g.before("dwd", req())  # the next test waits 60 s from the busy answer
    clock[0] += 1
    g.before("dwd", req())
