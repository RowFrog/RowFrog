"""Two supported hooks for offline runs of the publisher: a fake network and a frozen clock.

The Pi simulator (the Pi project's harness) and the tests run scripts/publish_static.py with
sample data instead of the real services, and with a fixed "now" so two runs build the very same
files (decision 0086). They used to patch RowFrog's internals (httpx's clients, the datetime name in
two modules, the Open-Meteo pacing); those names can change unseen. These two environment variables
are the supported way instead, and backend/tests/test_offline_hooks.py keeps them working:

RW_TRANSPORT=<module or file.py>:<function>
    Every request any httpx client makes is answered by that function: it gets the
    httpx.Request and returns an httpx.Response, or a coroutine of one (also for sync clients). Nothing reaches the
    network. Waits that only make sense against real services are skipped: retry pauses
    (asyncio.sleep) and the Open-Meteo pacing. An async handler that wants to take as long as a
    real answer (replaying the waits of a traced run) awaits offline.real_sleep(seconds).
    Refused together with PUBLISH_UPLOAD, so a run on sample data can never upload to R2.
RW_FROZEN_NOW=<ISO time with offset, e.g. 2026-11-22T04:05:00+00:00>
    datetime.now() in RowFrog's modules and in the publisher returns that time.

Neither is set in normal runs; install() then does nothing. The publisher calls install() right
after its imports, so worker processes (started with "spawn") install the hooks too.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import datetime as _dt
import importlib
import importlib.util
import inspect
import os
import pkgutil
import sys
from pathlib import Path

TRANSPORT = "RW_TRANSPORT"
FROZEN_NOW = "RW_FROZEN_NOW"

_installed = False
real_sleep = asyncio.sleep  # asyncio's own, kept before RW_TRANSPORT makes asyncio.sleep return at once


class FrozenDatetime(_dt.datetime):
    """A datetime whose now() is the frozen time; everything else is datetime's own."""

    frozen: _dt.datetime

    @classmethod
    def now(cls, tz=None):  # noqa: D102 - same as datetime.now
        return cls.frozen.astimezone(tz) if tz else cls.frozen.replace(tzinfo=None)

    @classmethod
    def utcnow(cls):  # noqa: D102 - same as datetime.utcnow
        return cls.frozen.astimezone(_dt.timezone.utc).replace(tzinfo=None)


def load_handler(spec: str):
    """The function a RW_TRANSPORT value names: "package.module:function" or "/path/file.py:function"."""
    where, sep, name = spec.rpartition(":")
    if not sep or not where or not name:
        raise SystemExit(f"{TRANSPORT}={spec!r}: expected <module or file.py>:<function>")
    if where.endswith(".py"):
        path = Path(where).resolve()
        module_spec = importlib.util.spec_from_file_location(f"_rw_transport_{path.stem}", path)
        if module_spec is None or module_spec.loader is None:
            raise SystemExit(f"{TRANSPORT}: cannot load {path}")
        module = importlib.util.module_from_spec(module_spec)
        module_spec.loader.exec_module(module)
    else:
        module = importlib.import_module(where)
    return getattr(module, name)


async def _awaited(response):
    return await response


def _install_transport(handler) -> None:
    import httpx

    def handle_request(self, request):
        request.read()
        response = handler(request)
        if inspect.isawaitable(response):
            # An async handler and a sync httpx.Client: run it in a thread of its own, which works
            # whether or not this thread is inside an event loop.
            with concurrent.futures.ThreadPoolExecutor(1) as one:
                response = one.submit(asyncio.run, _awaited(response)).result()
        return response

    async def handle_async_request(self, request):
        await request.aread()
        response = handler(request)
        if inspect.isawaitable(response):
            response = await response
        return response

    # Replaced on the real transports, below source_status' counting hook, so the call log and the
    # sources status count the sample answers as they count real ones.
    httpx.HTTPTransport.handle_request = handle_request
    httpx.AsyncHTTPTransport.handle_async_request = handle_async_request

    def no_wait(delay, *args, **kwargs):
        return real_sleep(0, *args, **kwargs)

    asyncio.sleep = no_wait
    from rowfrog.sources import open_meteo

    async def no_pace(weight: float) -> None:
        return None

    open_meteo._pace = no_pace


def _freeze(when: _dt.datetime) -> None:
    FrozenDatetime.frozen = when
    import rowfrog

    # Every RowFrog module, also those the publisher imports only when needed (icon_d2_maps);
    # one that can't be imported here (a missing extra) can't run either.
    for info in pkgutil.walk_packages(rowfrog.__path__, "rowfrog."):
        if info.name == __name__:
            continue
        try:
            importlib.import_module(info.name)
        except Exception:  # noqa: BLE001 - optional extras (numpy, eccodes) may be missing
            continue
    for name, module in list(sys.modules.items()):
        if module is None or not (name.startswith("rowfrog.") or name in ("publish_static", "__main__", "__mp_main__")):
            continue
        if getattr(module, "datetime", None) is _dt.datetime:
            module.datetime = FrozenDatetime


def install() -> bool:
    """Installs the hooks the environment asks for (once); True when any is on."""
    global _installed
    transport, frozen = os.environ.get(TRANSPORT), os.environ.get(FROZEN_NOW)
    if not transport and not frozen:
        return False
    if _installed:
        return True
    if transport:
        if os.environ.get("PUBLISH_UPLOAD"):
            raise SystemExit(f"{TRANSPORT} answers with sample data: refusing to run with PUBLISH_UPLOAD set")
        _install_transport(load_handler(transport))
    if frozen:
        when = _dt.datetime.fromisoformat(frozen)
        if when.tzinfo is None:
            raise SystemExit(f"{FROZEN_NOW}={frozen!r}: give the offset, e.g. +00:00")
        _freeze(when)
    _installed = True
    return True
