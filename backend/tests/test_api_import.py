"""The publish script's helper processes import rowfrog.api for its functions only: FastAPI and
pydantic come in when `app` is first asked for (review of 29 Nov 2026, about 0.25 s of CPU per
helper in the cloud)."""

import subprocess
import sys


def _run(code: str) -> str:
    return subprocess.run([sys.executable, "-c", code], check=True, capture_output=True, text=True).stdout.strip()


def test_importing_the_api_leaves_fastapi_out():
    assert _run("import sys, rowfrog.api; print(sorted(m for m in ('fastapi', 'pydantic') if m in sys.modules))") == "[]"


def test_the_app_still_has_every_route():
    paths = _run("from rowfrog.api import app; print(' '.join(r.path for r in app.routes if getattr(r, 'methods', None) == {'GET'} and not r.path.startswith(('/docs', '/redoc', '/openapi'))))")
    assert paths.split() == [
        "/lakes/index", "/lakes", "/countries/index", "/countries", "/countries/{code}/lakes",
        "/clubs/{club_id}/forecast", "/clubs/{club_id}/models/{model_id}/forecast", "/lakes/{lake_id}/view",
    ]
