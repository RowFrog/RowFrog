"""Connection trouble with outside services, handled the same way for every service (owner, 26 Dec 2026).

The outage rule (outage.py) decides when a service counts as down and tries a dropped
connection once more; source_status.py's request hook sees every request of a job. This
module holds what all services share about the errors themselves.

First part: errors that slip past httpx's own error types. On 26 Dec 2026 the 10:00 CET
forecast run ended on a DWD warnings request with a raw
"ssl.SSLError: [SSL: RECORD_LAYER_FAILURE] record layer failure" while reading the answer.
anyio (async clients) passes every TLS error except an unexpected end on raw, and httpcore
maps only anyio's own errors, so the raw error got past every caller's
`except httpx.HTTPError` and ended the run.
"""

from __future__ import annotations

import ssl
import sys

import httpx


def as_httpx_error(error: BaseException, request: httpx.Request | None = None) -> BaseException:
    """httpx's own error for a connection that broke in a way httpx lets through raw, else `error` itself.

    A TLS error on a connection that is already open is a dropped connection (httpx.ReadError):
    the outage rule tries a GET once more, and every caller handles it as any other drop.
    A TLS error while connecting is already an httpx.ConnectError (httpcore maps it)."""
    if isinstance(error, ssl.SSLError):
        dropped = httpx.ReadError(f"TLS: {error}", request=request)
        dropped.__cause__ = error
        return dropped
    return error


async def send_async(send, transport: httpx.AsyncBaseTransport, request: httpx.Request) -> httpx.Response:
    """`send(transport, request)` (httpx's own async transport call), with raw TLS errors as
    httpx errors (as_httpx_error), while waiting for the answer and while reading its body."""
    try:
        response = await send(transport, request)
    except ssl.SSLError as e:
        raise as_httpx_error(e, request) from e
    response.stream = ReadErrorsAsHttpx(response.stream, request)
    return response


class ReadErrorsAsHttpx(httpx.AsyncByteStream):
    """An answer's body stream whose raw TLS errors arrive as httpx.ReadError (as_httpx_error).

    The request hook has already counted the try as answered when the headers arrived, so a TLS
    error here would show nowhere unless the caller prints it: one journal line names the host and
    the raw error text (the Pi project's capture script looks for "[SSL: ...]", 26 Dec 2026)."""

    def __init__(self, inner, request: httpx.Request) -> None:
        self.inner, self.request = inner, request

    async def __aiter__(self):
        try:
            async for chunk in self.inner:
                yield chunk
        except ssl.SSLError as e:
            print(f"  tls: {self.request.url.host} broke off while sending the answer: {e}", file=sys.stderr)
            raise as_httpx_error(e, self.request) from e

    async def aclose(self) -> None:
        if hasattr(self.inner, "aclose"):
            await self.inner.aclose()
