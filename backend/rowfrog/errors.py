"""Errors the forecast code raises (coding guideline, Architecture: the core owns its types).

The forecast, lake view and country code used to raise the web framework's
HTTPException, so the publish job on the Pi had to import Starlette just to
catch it. Now they raise Unavailable; the API turns it into the same HTTP
answer as before (api.py registers the handler when it builds the app).
"""


class Unavailable(Exception):
    """A forecast, view or list can't be given: the HTTP status it answers with, and why."""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail
