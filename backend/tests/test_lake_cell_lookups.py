"""Lake warn cell lookups (decision 0140): several lakes at once, a time limit per run, every lookup error caught."""

import asyncio
import importlib.util
import ssl
import sys
import types
from datetime import UTC, datetime
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "publish_static_lake_cells", Path(__file__).resolve().parents[2] / "scripts" / "publish_static.py"
)
publish = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = publish
_spec.loader.exec_module(publish)

NOW = datetime(2026, 12, 26, 17, 0, tzinfo=UTC)
GRID = types.SimpleNamespace(samples=[(11.33, 47.9)])


@pytest.fixture
def lakes(monkeypatch):
    monkeypatch.setattr(publish.lake_view, "shore_runs", lambda grid: [])

    async def no_warnings(client, cells):
        return {}

    monkeypatch.setattr(publish.dwd_warnings, "fetch_local_warnings_for_cells", no_warnings)
    return {f"lake-{n}": (GRID, "key") for n in range(10)}


def look_up(monkeypatch, lakes, answer):
    monkeypatch.setattr(publish.dwd_warnings, "fetch_lake_cells", answer)
    state = publish.State(None)
    asyncio.run(publish._load_lake_cells(state, lakes, list(lakes), NOW))
    return state


def test_lakes_are_looked_up_several_at_once(monkeypatch, lakes):
    running, most = 0, 0

    async def answer(client, samples, shores):
        nonlocal running, most
        running += 1
        most = max(most, running)
        await asyncio.sleep(0.01)
        running -= 1
        return publish.dwd_warnings.LakeCells(809184000, [])

    state = look_up(monkeypatch, lakes, answer)
    assert most == publish.WARN_CELL_LOOKUPS
    assert sorted(state.lake_cells) == sorted(lakes)


def test_a_raw_tls_error_skips_that_lake_and_the_run_goes_on(monkeypatch, lakes, capsys):
    async def answer(client, samples, shores):
        raise ssl.SSLError(1, "[SSL: RECORD_LAYER_FAILURE] record layer failure (_ssl.c:3042)")

    state = look_up(monkeypatch, lakes, answer)
    assert state.lake_cells == {}
    assert "lake warn cells for lake-0 failed: SSLError" in capsys.readouterr().out


def test_lakes_not_done_within_the_time_limit_wait_for_the_next_run(monkeypatch, lakes, capsys):
    monkeypatch.setattr(publish, "LAKE_CELL_BUDGET_S", 0.05)

    async def answer(client, samples, shores):
        if samples is GRID.samples and answer.calls >= publish.WARN_CELL_LOOKUPS:
            await asyncio.sleep(1)
        answer.calls += 1
        return publish.dwd_warnings.LakeCells(809184000, [])

    answer.calls = 0
    state = look_up(monkeypatch, lakes, answer)
    assert len(state.lake_cells) == publish.WARN_CELL_LOOKUPS
    assert "lake warn cells: 2 of 10 lakes not looked up within 0.05 s, next run" in capsys.readouterr().out
