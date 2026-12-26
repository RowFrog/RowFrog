"""Connection trouble handled one way for every service (rowfrog/connection.py), replaying the
error that ended the 26 Dec 2026 10:00 CET forecast run: a raw ssl.SSLError RECORD_LAYER_FAILURE
while reading the answer to a DWD warnings request.

The requests go through httpx's real async transport, httpcore's real connection code and
source_status's request hook; only the network below httpcore is a stand-in, which hands
the error on raw, as anyio's TLS stream does (anyio passes every TLS error except an
unexpected end on raw, and httpcore maps only anyio's own errors)."""

import asyncio
import importlib.util
import re
import ssl
import sys
import types
from datetime import UTC, datetime
from pathlib import Path

import httpcore
import httpx
import pytest

from rowfrog import connection, outage, source_status, tls
from rowfrog.sources import dwd_warnings

_spec = importlib.util.spec_from_file_location(
    "publish_static_connection", Path(__file__).resolve().parents[2] / "scripts" / "publish_static.py"
)
publish = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = publish
_spec.loader.exec_module(publish)

# The error as the Pi's journal shows it (Python 3.15.2, 26 Dec 2026 10:02:17 CET).
ERROR_TEXT = "[SSL: RECORD_LAYER_FAILURE] record layer failure (_ssl.c:3042)"
NO_WARNINGS = b'{"type": "FeatureCollection", "features": []}'


def record_layer_failure() -> ssl.SSLError:
    return ssl.SSLError(1, ERROR_TEXT)


def answer(body: bytes) -> bytes:
    return b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: %d\r\n\r\n%s" % (len(body), body)


class Stream(httpcore.AsyncNetworkStream):
    """One connection: hands out `script` piece by piece; an exception in it is raised raw."""

    def __init__(self, script: list) -> None:
        self.script = script

    async def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
        step = self.script.pop(0) if self.script else b""
        if isinstance(step, BaseException):
            raise step
        return step

    async def write(self, buffer: bytes, timeout: float | None = None) -> None:
        pass

    async def aclose(self) -> None:
        pass

    async def start_tls(self, ssl_context, server_hostname=None, timeout=None):
        return self

    def get_extra_info(self, info: str):
        return None


class Network(httpcore.AsyncNetworkBackend):
    """Each new connection plays the next script."""

    def __init__(self, *scripts: list) -> None:
        self.scripts = list(scripts)
        self.connects = 0

    async def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        self.connects += 1
        return Stream(self.scripts.pop(0))

    async def sleep(self, seconds: float) -> None:
        pass


@pytest.fixture
def network(monkeypatch):
    """Puts the stand-in network under every new httpx async client, with the request hook on."""
    source_status.hook_httpx()
    monkeypatch.setattr(source_status, "GUARD", None)
    for name in ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY"):  # straight to the stand-in, not through a proxy
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)

    def install(*scripts: list) -> Network:
        net = Network(*scripts)
        monkeypatch.setattr(httpcore._async.connection_pool, "AutoBackend", lambda: net)
        return net

    return install


@pytest.fixture
def forecast_run(monkeypatch):
    """The outage rule as the forecast run starts it."""
    guard = outage.Guard(checker=lambda: (True, "router ok, DNS ok, tcp ok"))
    monkeypatch.setattr(outage.Guard, "RETRY_AFTER", 0.0)
    monkeypatch.setattr(source_status, "GUARD", guard)
    monkeypatch.setattr(outage, "GUARD", guard)
    return guard


def get(url: str = dwd_warnings.WFS_URL) -> httpx.Response:
    async def go():
        async with httpx.AsyncClient() as client:
            return await client.get(url)

    return asyncio.run(go())


def warnings_for(cells: list[int]) -> dict:
    async def go():
        async with httpx.AsyncClient() as client:
            return await dwd_warnings.fetch_local_warnings_for_cells(client, cells)

    return asyncio.run(go())


def test_a_raw_tls_error_while_reading_the_headers_arrives_as_a_dropped_connection(network):
    network([record_layer_failure()])
    with pytest.raises(httpx.ReadError) as e:
        get()
    assert isinstance(e.value.__cause__, ssl.SSLError)
    assert ERROR_TEXT in str(e.value)


def test_a_raw_tls_error_while_reading_the_body_arrives_as_a_dropped_connection(network):
    head = answer(NO_WARNINGS)[: -len(NO_WARNINGS)]
    network([head, record_layer_failure()])
    with pytest.raises(httpx.ReadError):
        get()


def test_a_tls_error_while_reading_the_body_leaves_a_journal_line_even_when_a_retry_succeeds(network, monkeypatch, capsys):
    """Without the guard dwd_warnings tries again by itself; the line is there all the same."""
    monkeypatch.setattr(dwd_warnings, "RETRY_DELAYS_S", (0.0,))
    head = answer(NO_WARNINGS)[: -len(NO_WARNINGS)]
    network([head, record_layer_failure()], [answer(NO_WARNINGS)])
    assert warnings_for([809184000]) == {809184000: []}
    lines = [line for line in capsys.readouterr().err.splitlines() if re.search(r"\[SSL: [A-Z_]+\]", line)]
    assert lines == [f"  tls: maps.dwd.de broke off while sending the answer: {ERROR_TEXT}"]


def test_in_the_forecast_run_the_request_is_tried_once_more_and_the_warnings_arrive(network, forecast_run):
    net = network([record_layer_failure()], [answer(NO_WARNINGS)])
    assert warnings_for([809184000]) == {809184000: []}
    assert net.connects == 2


@pytest.fixture
def key_log_on(monkeypatch, tmp_path):
    """The map server's TLS key log on, as while the Pi records its traffic (decision 0139)."""
    (tmp_path / "keylog-on").touch()
    (tmp_path / "keys").touch()
    monkeypatch.setattr(tls, "CAPTURE_DIR", tmp_path)
    tls.keylog_context.cache_clear()
    yield
    tls.keylog_context.cache_clear()


def test_with_the_key_log_on_the_request_is_tried_once_more_too(network, forecast_run, key_log_on):
    net = network([record_layer_failure()], [answer(NO_WARNINGS)])
    assert tls.keylog_context() is not None
    assert warnings_for([809184000]) == {809184000: []}
    assert net.connects == 2


def test_when_it_fails_again_the_lakes_fall_back_and_the_run_goes_on(network, forecast_run, capsys):
    """The 10:00 CET run's path: lake_cell_warnings -> _load_lake_cells -> fetch_local_warnings_for_cells."""
    network([record_layer_failure()], [record_layer_failure()])
    now = datetime(2026, 12, 26, 9, 0, tzinfo=UTC)
    state = publish.State(None)
    state.lake_cells["starnberger-see"] = (now, "key", (809184000, [[809188000]]))
    assert asyncio.run(publish._load_lake_cells(state, {"starnberger-see": (None, "key")}, [], now)) is None
    assert "lake warnings failed, each club's count for its part: ReadError" in capsys.readouterr().out


def test_when_a_lakes_warn_cell_lookup_fails_the_other_lakes_go_on(network, forecast_run, monkeypatch, capsys):
    """The 11:00 CET run's path: _load_lake_cells -> fetch_lake_cells -> query -> _get, for each due lake."""
    net = network(*[[record_layer_failure()] for _ in range(4)])  # each lake: the first try and the outage rule's second
    monkeypatch.setattr(publish.lake_view, "shore_runs", lambda grid: [])
    now = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)
    grid = types.SimpleNamespace(samples=[(11.33, 47.9)])
    lakes = {"starnberger-see": (grid, "key"), "ammersee": (grid, "key")}
    by_cell = asyncio.run(publish._load_lake_cells(publish.State(None), lakes, list(lakes), now))
    assert by_cell == {}  # no cells known yet, so no warnings query; the run goes on
    assert net.connects == 4
    out = capsys.readouterr().out
    assert "lake warn cells for starnberger-see failed: ReadError" in out
    assert "lake warn cells for ammersee failed: ReadError" in out


def test_other_errors_stay_as_they_are():
    error = ValueError("XML instead of JSON")
    assert connection.as_httpx_error(error) is error
