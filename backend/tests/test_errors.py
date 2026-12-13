from fastapi.testclient import TestClient

from rowfrog import api
from rowfrog.errors import Unavailable


def test_unavailable_carries_its_status_and_reason():
    e = Unavailable(status_code=503, detail="weather service unavailable, try again shortly")
    assert (e.status_code, e.detail, str(e)) == (503, "weather service unavailable, try again shortly",
                                                  "weather service unavailable, try again shortly")


def test_the_api_answers_unavailable_as_the_framework_did():
    # Starlette's own HTTPException answer: the status and {"detail": why}.
    r = TestClient(api.app).get("/clubs/nope/forecast")
    assert r.status_code == 404
    assert r.json() == {"detail": "unknown club"}
    r = TestClient(api.app).get("/countries/fr/lakes")
    assert (r.status_code, r.json()) == (404, {"detail": "unknown country"})
