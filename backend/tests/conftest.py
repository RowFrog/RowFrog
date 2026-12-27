"""Shared test setup.

The tests judge the code, not the machine they run on: a Pi or Mac that sets run settings (for
example GKD_AT_ONCE=2 for a trial, or the usage counter's address) in its environment gets the
same result as GitHub CI, where none are set. MACHINE_SETTINGS are removed here, at import, so
module constants read at import time (usage.BASE_URL, publish_static.STATE_PACK) see the defaults
too. Tests that need a setting set it with monkeypatch. test_machine_settings.py fails when the
code reads a new environment variable that is in neither list.
"""

import os

# Run settings, folders, keys and trial switches the publisher, the Pi jobs and the scripts read.
MACHINE_SETTINGS = (
    "ACCEPT_AT", "CALL_LOG_ARCHIVE", "CALL_LOG_DIR",
    "CDSE_CLIENT_ID", "CDSE_CLIENT_SECRET", "CDSE_PASSWORD", "CDSE_USERNAME",
    "CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ZONE_ID",
    "CLUB_INPUTS_AT_ONCE", "CLUB_WORKERS", "GKD_AT_ONCE", "LAKE_INPUTS_AT_ONCE", "LAKE_VIEW_WORKERS", "MAP_WORKERS",
    "PICTURES_AT_ONCE",
    "PUBLISHED_DIR", "PUBLISH_UPLOAD", "PUBLISH_UPLOAD_EVERY",
    "RADAR_SOURCE", "ROWFROG_BUILD", "ROWFROG_COMMIT", "ROWFROG_ICE_MASK",
    "RW_APP_DIR", "RW_CONNECTION_STATE", "RW_DWD_DECODE_THREADS", "RW_DWD_DOWNLOAD_BUDGET_S", "RW_DWD_LADDER",
    "RW_DWD_LADDER_BUDGET_S", "RW_DWD_LAKES", "RW_DWD_LAKES_LIGHTS", "RW_DWD_PUBLISH_DOWNLOADS", "RW_DWD_STORE",
    "RW_DWD_STORE_DIR", "RW_DWD_STORE_RESERVE_MB", "RW_DWD_TOP_UP_BUDGET_S",
    "RW_FOG_IFS", "RW_FOG_INPUTS", "RW_FOG_INPUTS_BUDGET_S", "RW_FOG_INPUTS_DIR", "RW_FROZEN_NOW", "RW_HELPERS", "RW_OPEN_METEO_TAPE", "RW_OPEN_METEO_TAPE_MODE",
    "RW_SAMPLE_FROST_CLUBS", "RW_SAMPLE_LAKE_WIND", "RW_SAMPLE_SATELLITE_WATER",
    "RW_SAMPLE_WARNING_CLUBS", "RW_SLEET", "RW_SLEET_MAX_C", "RW_SLEET_MIN_C", "RW_TIMING",
    "RW_TRANSPORT", "RW_USAGE_KEY", "RW_USAGE_URL", "SERVICES_STATE", "SHARD",
    "SOURCES_STATUS", "STATE_PACK", "TIMING_DIR", "WATER_LOG_ARCHIVE",
)
# Read by the code but left alone: CI step outputs, a library default, the uv path for the
# versions check, and the opt-in folder of real files for test_schema.
KEPT_SETTINGS = ("GDAL_DISABLE_READDIR_ON_OPEN", "GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY", "RW_SCHEMA_FILES", "UV")

for _name in MACHINE_SETTINGS:
    os.environ.pop(_name, None)
# Tests reach no outside service (owner rule: live services stay off in tests). Without a proxy a
# stray live call opens its own connection, which the no_live_network guard below sees.
for _name in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
    os.environ.pop(_name, None)

import socket
from datetime import UTC, datetime

import pytest

from rowfrog import api


@pytest.fixture(autouse=True)
def fixed_clock(monkeypatch):
    """The endpoints show the forecast from the current hour on; the sample forecasts start on 18 Oct 2026."""
    monkeypatch.setattr(api, "_now", lambda: datetime(2026, 10, 18, 6, tzinfo=UTC))


LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")


@pytest.fixture(autouse=True)
def no_live_network(monkeypatch):
    """A test that tries to reach an outside host fails, even when the code under test swallows the
    error: on 27 Dec 2026 two tests asked Open-Meteo and GKD for real on every Pi gate run, and in
    the cloud each such call waited about 15 s. Loopback and Unix sockets stay allowed."""
    tried = []
    real_connect, real_getaddrinfo = socket.socket.connect, socket.getaddrinfo

    def connect(sock, address):
        host = address[0] if isinstance(address, tuple) else address
        if sock.family != getattr(socket, "AF_UNIX", None) and host not in LOCAL_HOSTS and not str(host).startswith("127."):
            tried.append(str(host))
            raise OSError(f"no live network in tests: {host}")
        return real_connect(sock, address)

    def getaddrinfo(host, *args, **kwargs):
        name = host.decode() if isinstance(host, bytes) else host
        if name not in (None, *LOCAL_HOSTS) and not str(name).startswith("127."):
            tried.append(str(name))
            raise socket.gaierror(f"no live network in tests: {name}")
        return real_getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    yield
    assert not tried, f"the test tried to reach outside hosts: {sorted(set(tried))}"


@pytest.fixture(autouse=True)
def no_saved_water():
    """A water reading, lake level or warnings check kept by one test must not stand in for another's."""
    for kept in (api.prepared.last_water, api.prepared.last_levels, api.prepared.last_warnings, api.run.water, api.run.gkd_rejected_until, api.run.failed_at):
        kept.clear()
    yield
    for kept in (api.prepared.last_water, api.prepared.last_levels, api.prepared.last_warnings, api.run.water, api.run.gkd_rejected_until, api.run.failed_at):
        kept.clear()


@pytest.fixture(autouse=True)
def no_river_gauges(monkeypatch):
    """Clubs on federal waterways and Swiss rivers read PEGELONLINE and BAFU; tests stay offline."""

    async def quiet(client, station, now):
        return None, []

    monkeypatch.setattr(api.pegelonline, "fetch_recent", quiet)
    monkeypatch.setattr(api.bafu, "fetch_recent", quiet)


@pytest.fixture(autouse=True)
def no_paused_sources(monkeypatch):
    """Calls that failed in one test must not pause Open-Meteo or the daily temperatures for the next."""
    from rowfrog.sources import open_meteo

    monkeypatch.setattr(api.run, "air_days_failed", 0)
    monkeypatch.setattr(api.run, "air_days_paused_until", 0.0)
    monkeypatch.setattr(open_meteo, "_failed_in_row", 0)
    monkeypatch.setattr(open_meteo, "_down_until", 0.0)


@pytest.fixture(autouse=True)
def quick_radar_retries(monkeypatch):
    """A radar reading that fails is asked again without the real pause."""
    from rowfrog.sources import dwd_radar

    monkeypatch.setattr(dwd_radar, "RETRY_SECONDS", 0.0)


@pytest.fixture(autouse=True)
def fresh_open_meteo_hour(monkeypatch):
    """Each test starts with an empty Open-Meteo hour (decision 0128); the calls of earlier tests do not count."""
    from rowfrog.sources import open_meteo

    monkeypatch.setattr(open_meteo, "hour_before", 0.0)
    monkeypatch.setattr(open_meteo, "held_back", {"soft": 0, "hard": 0})
    monkeypatch.setattr(open_meteo, "calls_counted", 0.0)


@pytest.fixture(autouse=True)
def no_live_fog_or_ladder(monkeypatch):
    """The publisher asks Open-Meteo for ECMWF IFS visibility (fog_blend) and builds the DWD ladder (also for the
lake views' shadow, dwd_lakes); tests stay offline."""
    monkeypatch.setenv("RW_FOG_IFS", "off")
    monkeypatch.setenv("RW_DWD_LADDER", "off")
    monkeypatch.setenv("RW_DWD_LAKES", "off")


@pytest.fixture(autouse=True)
def no_dwd_store_reserve(monkeypatch):
    """No 200 MB placeholder file in every test's DWD store; the reserve tests set their own size."""
    monkeypatch.setenv("RW_DWD_STORE_RESERVE_MB", "0")
