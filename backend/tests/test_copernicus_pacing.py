"""Copernicus pacing (sentinel2._post): 275 requests and 275 units a minute, smarter 429s (owner, 27 Nov 2026)."""

import httpx
import pytest

from rowfrog.sources import sentinel2


class Clock:
    def __init__(self):
        self.now = 0.0
        self.slept = []

    def monotonic(self):
        return self.now

    def sleep(self, s):
        self.slept.append(s)
        self.now += s


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    monkeypatch.setattr(sentinel2.time, "monotonic", c.monotonic)
    monkeypatch.setattr(sentinel2, "PACER", sentinel2.Pacer())
    monkeypatch.setattr(sentinel2, "units_spent", 0.0)
    return c


def client(answers):
    """A client whose answers come from `answers` (status, headers) in turn."""
    seen = []

    def handler(request):
        seen.append(request)
        status, headers = answers.pop(0) if answers else (200, {})
        return httpx.Response(status, headers=headers, content=b"{}")

    c = httpx.Client(transport=httpx.MockTransport(handler))
    c.seen = seen
    return c


PICTURE = {"output": {"width": 512, "height": 512}, "evalscript": sentinel2.PICTURE_SCRIPT}


def test_no_fixed_pause_below_the_limits(clock):
    c = client([])
    for _ in range(275):
        sentinel2._post(c, f"{sentinel2.SH}/api/v1/process", sleep=clock.sleep, json={"output": {"width": 100, "height": 100}})
    assert clock.slept == []
    sentinel2._post(c, f"{sentinel2.SH}/api/v1/process", sleep=clock.sleep, json={"output": {"width": 100, "height": 100}})
    assert len(clock.slept) == 1 and 60 <= clock.slept[0] < 61  # the 276th waits for the oldest to leave the window


def test_units_count_toward_the_limit(clock):
    c = client([])
    big = {"output": {"width": 2500, "height": 2500}, "evalscript": sentinel2.PICTURE_SCRIPT}  # ~31.8 units
    for _ in range(8):
        sentinel2._post(c, f"{sentinel2.SH}/api/v1/process", sleep=clock.sleep, json=big)
    assert clock.slept == []  # 8 x 31.8 = 254 units
    sentinel2._post(c, f"{sentinel2.SH}/api/v1/process", sleep=clock.sleep, json=big)
    assert len(clock.slept) == 1


def test_estimates():
    assert sentinel2.estimate_units("x/process", PICTURE) == pytest.approx(4 / 3)
    assert sentinel2.estimate_units("x/process", {"output": {"width": 1024, "height": 1024}}) == pytest.approx(4)
    stats = {"input": {"bounds": {"geometry": {"coordinates": [[[11.0, 47.0], [11.0512, 47.0], [11.0512, 47.0512]]]}}},
             "aggregation": {"resx": 0.0001, "resy": 0.0001, "timeRange": {"from": "2026-11-01T00:00:00Z", "to": "2026-11-03T00:00:00Z"}}}
    assert sentinel2.estimate_units("x/statistics", stats) == pytest.approx(2 * 2)  # 512 x 512 px, 2 days, FLOAT32


def test_reported_units_win_over_the_estimate(clock):
    c = client([(200, {"x-processingunits-spent": "0.9"}), (200, {})])
    sentinel2._post(c, f"{sentinel2.SH}/api/v1/process", sleep=clock.sleep, json=PICTURE)
    sentinel2._post(c, f"{sentinel2.SH}/api/v1/process", sleep=clock.sleep, json=PICTURE)
    assert sentinel2.units_spent == pytest.approx(0.9 + 4 / 3)
    line = sentinel2.PACER.line()
    assert "2 req" in line and "reported 0.9 (×0.68)" in line and "429 ×0" in line


def test_a_429_waits_for_retry_after_then_asks_once_more(clock):
    c = client([(429, {"retry-after": "7"}), (200, {})])
    sentinel2._post(c, f"{sentinel2.SH}/api/v1/process", sleep=clock.sleep, json=PICTURE)
    assert clock.slept == [7.0] and len(c.seen) == 2


def test_a_429_without_retry_after_waits_until_the_window_frees(clock):
    c = client([(429, {}), (200, {})])
    clock.now = 100.0
    sentinel2._post(c, f"{sentinel2.SH}/api/v1/process", sleep=clock.sleep, json=PICTURE)
    assert clock.slept == [pytest.approx(60.0)]


def test_a_second_429_defers_the_request_and_lowers_the_limits(clock):
    c = client([(429, {"retry-after": "2"}), (429, {})])
    with pytest.raises(sentinel2.Deferred):
        sentinel2._post(c, f"{sentinel2.SH}/api/v1/process", sleep=clock.sleep, json=PICTURE)
    assert clock.slept == [2.0, 60.0]
    assert sentinel2.PACER.cap == pytest.approx(0.9) and sentinel2.PACER.deferred == 1
    assert isinstance(sentinel2.Deferred("x"), httpx.HTTPError)


def test_other_errors_raise_as_before(clock):
    c = client([(500, {})])
    with pytest.raises(httpx.HTTPStatusError):
        sentinel2._post(c, f"{sentinel2.SH}/api/v1/process", sleep=clock.sleep, json=PICTURE)
