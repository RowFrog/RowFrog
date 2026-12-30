"""One TLS setup per process, shared by the short-lived httpx clients of a run.

httpx builds a new SSL context for every client it creates and loads the whole CA bundle into it
(about 6 ms of CPU on a cloud core). A run opens a client per club and per lake view, so that was
done about 2,000 times per all-clubs run. The context is the same every time (httpx's defaults:
verify on, no client certificate, SSL_CERT_FILE/SSL_CERT_DIR honoured), and an SSL context may be
shared by many connections and threads, so it is built once and handed to each client."""

from __future__ import annotations

import functools
import ssl

import httpx


@functools.cache
def context() -> ssl.SSLContext:
    """The SSL context httpx.AsyncClient() would build by itself, built once per process."""
    return httpx.create_ssl_context()

