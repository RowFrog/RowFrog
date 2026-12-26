"""One TLS setup per process, shared by the short-lived httpx clients of a run.

httpx builds a new SSL context for every client it creates and loads the whole CA bundle into it
(about 6 ms of CPU on a cloud core). A run opens a client per club and per lake view, so that was
done about 2,000 times per all-clubs run. The context is the same every time (httpx's defaults:
verify on, no client certificate, SSL_CERT_FILE/SSL_CERT_DIR honoured), and an SSL context may be
shared by many connections and threads, so it is built once and handed to each client."""

from __future__ import annotations

import functools
import os
import ssl
import weakref
from pathlib import Path

import httpcore
import httpx


@functools.cache
def context() -> ssl.SSLContext:
    """The SSL context httpx.AsyncClient() would build by itself, built once per process."""
    return httpx.create_ssl_context()


# TLS key log for the map server, only while the Pi records its traffic (decision 0139).
# Transition code: ends when the capture of maps.dwd.de traffic has ended (14 days from its start,
# or 3 kept errors) and its kept folders are copied; then this part and its tests go in the next
# release, so every connection uses context() again.
CAPTURED_HOST = "maps.dwd.de"
CAPTURE_DIR = Path("/dev/shm/dwd-capture")  # made by the capture script on the Pi
_TWINS: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()


@functools.cache
def keylog_context() -> ssl.SSLContext | None:
    """context() plus a key log, if the capture runs: it creates CAPTURE_DIR/keylog-on and a key
    file CAPTURE_DIR/keys this process may write to, and removes keylog-on when it ends. Read
    once per process, so a run started after the capture ended logs nothing."""
    keys = CAPTURE_DIR / "keys"
    if not (CAPTURE_DIR / "keylog-on").exists() or not os.access(keys, os.W_OK):
        return None
    logging = httpx.create_ssl_context()
    logging.keylog_filename = str(keys)
    return logging


def transport_for(transport: httpx.AsyncHTTPTransport, host: str) -> httpx.AsyncHTTPTransport:
    """The transport a request to `host` goes through: `transport` itself, except for the map
    server while the capture runs, which goes through a twin with the same pool settings whose
    connections log their keys. Other hosts never log keys."""
    if host != CAPTURED_HOST or keylog_context() is None:
        return transport
    twin = _TWINS.get(transport)
    if twin is None:
        twin = _twin(transport)
        if twin is None:
            return transport
        _TWINS[transport] = twin
    return twin


async def close_twin(transport: httpx.AsyncHTTPTransport) -> None:
    """Closes the twin of `transport`, if it has one (called when the transport closes)."""
    twin = _TWINS.pop(transport, None)
    if twin is not None:
        await twin.aclose()


def _twin(transport: httpx.AsyncHTTPTransport) -> httpx.AsyncHTTPTransport | None:
    """A transport like `transport` (connection limits, keep-alive, HTTP versions, retries), but
    with keylog_context(); None for a transport through a proxy (the Pi uses none)."""
    pool = transport._pool
    if type(pool) is not httpcore.AsyncConnectionPool:
        return None
    limits = httpx.Limits(
        max_connections=pool._max_connections,
        max_keepalive_connections=pool._max_keepalive_connections,
        keepalive_expiry=pool._keepalive_expiry,
    )
    return httpx.AsyncHTTPTransport(
        verify=keylog_context(),
        http1=pool._http1,
        http2=pool._http2,
        limits=limits,
        retries=pool._retries,
        local_address=pool._local_address,
        uds=pool._uds,
        socket_options=pool._socket_options,
    )
