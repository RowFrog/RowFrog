"""One TLS setup per process (rowfrog/tls.py): the same one httpx builds by itself, built once,
and never changed afterwards, since every club and lake connection of a run uses it."""

import asyncio
import os
import re
import ssl
from pathlib import Path

import httpcore
import httpx
import pytest

from rowfrog import source_status, tls

BACKEND = Path(__file__).resolve().parents[1]


def test_it_checks_certificates_and_host_names():
    context = tls.context()
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname is True


def test_it_trusts_the_same_authorities_as_httpx_by_itself():
    ours, theirs = tls.context(), httpx.create_ssl_context()
    assert ours.cert_store_stats() == theirs.cert_store_stats()
    assert sorted(map(repr, ours.get_ca_certs())) == sorted(map(repr, theirs.get_ca_certs()))
    assert (ours.minimum_version, ours.options) == (theirs.minimum_version, theirs.options)


def test_it_is_built_once_per_process():
    assert tls.context() is tls.context()


def test_the_club_and_lake_clients_use_it():
    api = (BACKEND / "rowfrog" / "api.py").read_text(encoding="utf-8")
    assert api.count("httpx.AsyncClient(verify=tls.context())") == 2
    assert "httpx.AsyncClient()" not in api


def test_no_code_changes_the_shared_setup():
    """Changing it (no certificate check, other authorities, other ciphers) would change every
    connection of a run, so only tls.py may build it and nothing may set anything on it."""
    changes = re.compile(r"tls\.context\(\)\s*\.\s*(\w+)\s*(=|\()")
    found = []
    for path in [*(BACKEND / "rowfrog").rglob("*.py"), *(BACKEND.parent / "scripts").rglob("*.py")]:
        for match in changes.finditer(path.read_text(encoding="utf-8")):
            found.append(f"{path.name}: {match.group(0)}")
    assert found == []


# Key log for the map server while the Pi records its traffic (decision 0139; transition code,
# goes with tls.py's part when the capture has ended).


@pytest.fixture
def capture(tmp_path, monkeypatch):
    """A capture folder as the Pi's capture script makes it: keylog-on and a writable key file."""
    monkeypatch.setattr(tls, "CAPTURE_DIR", tmp_path)
    (tmp_path / "keylog-on").touch()
    (tmp_path / "keys").touch()
    tls.keylog_context.cache_clear()
    yield tmp_path
    tls.keylog_context.cache_clear()


def test_without_a_capture_every_request_keeps_its_transport(tmp_path, monkeypatch):
    monkeypatch.setattr(tls, "CAPTURE_DIR", tmp_path)
    tls.keylog_context.cache_clear()
    transport = httpx.AsyncHTTPTransport(verify=tls.context())
    assert tls.keylog_context() is None
    assert tls.transport_for(transport, "maps.dwd.de") is transport
    tls.keylog_context.cache_clear()


def test_a_key_file_the_run_cannot_write_logs_nothing(capture):
    (capture / "keys").chmod(0o400)
    if os.access(capture / "keys", os.W_OK):
        pytest.skip("root can write any file")
    assert tls.keylog_context() is None


def test_during_a_capture_only_the_map_server_logs_its_keys(capture):
    transport = httpx.AsyncHTTPTransport(verify=tls.context())
    assert tls.transport_for(transport, "api.open-meteo.com") is transport
    twin = tls.transport_for(transport, "maps.dwd.de")
    assert twin is not transport
    assert twin is tls.transport_for(transport, "maps.dwd.de")
    assert twin._pool._ssl_context.keylog_filename == str(capture / "keys")
    assert transport._pool._ssl_context.keylog_filename is None


def test_the_logging_twin_is_set_up_like_the_shared_one(capture):
    """Same certificate checks, authorities and pool settings, so only the key log differs."""
    limits = httpx.Limits(max_connections=7, max_keepalive_connections=3, keepalive_expiry=9.0)
    transport = httpx.AsyncHTTPTransport(verify=tls.context(), limits=limits, retries=1)
    twin = tls.transport_for(transport, "maps.dwd.de")
    ours, theirs = twin._pool, transport._pool
    for name in (
        "_max_connections",
        "_max_keepalive_connections",
        "_keepalive_expiry",
        "_http1",
        "_http2",
        "_retries",
        "_local_address",
        "_uds",
        "_socket_options",
    ):
        assert getattr(ours, name) == getattr(theirs, name), name
    logging, shared = ours._ssl_context, theirs._ssl_context
    assert (logging.verify_mode, logging.check_hostname) == (shared.verify_mode, shared.check_hostname)
    assert logging.cert_store_stats() == shared.cert_store_stats()
    assert (logging.minimum_version, logging.options) == (shared.minimum_version, shared.options)


def test_a_transport_through_a_proxy_keeps_its_own(capture):
    transport = httpx.AsyncHTTPTransport(verify=tls.context(), proxy="http://127.0.0.1:9")
    assert tls.transport_for(transport, "maps.dwd.de") is transport


def test_closing_a_transport_closes_its_twin(capture):
    source_status.hook_httpx()
    transport = httpx.AsyncHTTPTransport(verify=tls.context())
    twin = tls.transport_for(transport, "maps.dwd.de")
    closed = []
    twin._pool.aclose = lambda: closed.append(True) or asyncio.sleep(0)
    asyncio.run(transport.aclose())
    assert closed == [True]


def test_a_hooked_request_to_the_map_server_goes_through_the_twin(capture):
    source_status.hook_httpx()
    transport = httpx.AsyncHTTPTransport(verify=tls.context())
    twin = tls.transport_for(transport, "maps.dwd.de")
    asked = []

    class Pool:
        async def handle_async_request(self, request):
            asked.append(request.url.host)
            return httpcore.Response(200, content=b"{}")

    twin._pool = Pool()
    request = httpx.Request("GET", "https://maps.dwd.de/geoserver/dwd/ows")
    response = asyncio.run(transport.handle_async_request(request))
    assert response.status_code == 200
    assert asked == [b"maps.dwd.de"]
