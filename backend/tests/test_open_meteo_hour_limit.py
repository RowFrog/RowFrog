"""The hourly Open-Meteo limit (decision 0128): above 4,000 calls in 60 minutes only places in use load, 4,500 stops all."""

import asyncio
import contextlib
from collections import deque

import httpx
import pytest

from rowfrog import call_log
from rowfrog.sources import open_meteo

PARAMS = {"latitude": "48", "longitude": "11"}  # weight 1


@pytest.fixture
def hour(monkeypatch):
    """An empty minute and no outage; conftest already empties the hour."""
    monkeypatch.setattr(open_meteo, "_recent", deque())
    monkeypatch.setattr(open_meteo, "_failed_in_row", 0)
    monkeypatch.setattr(open_meteo, "_down_until", 0.0)


def ask(part: bool | None, before: float, monkeypatch) -> tuple[bool, int]:
    """One request with `before` calls already in the hour: (sent, requests that reached Open-Meteo)."""
    monkeypatch.setattr(open_meteo, "hour_before", before)
    asked = []

    def answer(request):
        asked.append(request)
        return httpx.Response(200, json={})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
            with call_log.part(part):
                await open_meteo._get(client, open_meteo.BASE_URL, PARAMS)

    try:
        asyncio.run(run())
    except open_meteo.HourLimit:
        return False, len(asked)
    return True, len(asked)


def test_below_the_soft_limit_everything_loads(hour, monkeypatch):
    assert ask(False, 3_999, monkeypatch) == (True, 1)
    assert open_meteo.hour_line() is None


def test_above_the_soft_limit_only_places_in_use_load(hour, monkeypatch):
    assert ask(False, 4_000, monkeypatch) == (False, 0), "a lake or club nobody uses waits for the next run"
    assert ask(True, 4_000, monkeypatch) == (True, 1)
    assert ask(None, 4_100, monkeypatch) == (True, 1), "a run that does not tell places apart still loads"
    assert open_meteo.held_back == {"soft": 1, "hard": 0}
    assert "1 requests for places not in use held back above 4,000" in open_meteo.hour_line()


def test_the_hard_limit_stops_every_request(hour, monkeypatch):
    assert ask(True, 4_500, monkeypatch) == (False, 0)
    assert ask(None, 4_500, monkeypatch) == (False, 0)
    assert open_meteo.held_back == {"soft": 0, "hard": 2}


def test_the_run_s_own_calls_count_into_the_hour(hour, monkeypatch):
    monkeypatch.setattr(open_meteo, "calls_counted", 3_999.0)
    assert ask(False, 0, monkeypatch) == (True, 1)
    assert ask(False, 0, monkeypatch) == (False, 0), "4,000 own calls plus this one pass the soft limit"


def test_requests_waiting_together_never_pass_the_hard_limit(hour, monkeypatch):
    monkeypatch.setattr(open_meteo, "hour_before", 4_495.0)
    asked = []

    def answer(request):
        asked.append(request)
        return httpx.Response(200, json={})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
            async def one():
                with contextlib.suppress(open_meteo.HourLimit):
                    await open_meteo._get(client, open_meteo.BASE_URL, PARAMS)
            await asyncio.gather(*(one() for _ in range(10)))

    asyncio.run(run())
    assert len(asked) == 5 and open_meteo.held_back["hard"] == 5


def test_the_minute_allows_450_calls():
    assert open_meteo.MAX_CALLS_PER_MINUTE == 450
