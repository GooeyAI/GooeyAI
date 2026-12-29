import json
from base64 import b64encode

import itsdangerous
from starlette.testclient import TestClient

from daras_ai_v2 import settings
from server import app


def test_pages_with_a_session_are_not_stored_by_the_browser(transactional_db):
    response = _client_with_session().get("/explore/")

    assert response.status_code == 200
    assert response.headers["X-GOOEY-GUI-ROUTE"] == "1"
    assert response.headers["Cache-Control"] == "no-store"


def test_static_files_stay_cacheable_with_a_session():
    response = _client_with_session().get("/static/js/login_options.js")

    assert response.status_code == 200
    assert "Cache-Control" not in response.headers


def test_logout_clears_the_session_cookie():
    client = _client_with_session()

    response = client.get("/logout/", follow_redirects=False)

    assert response.status_code == 307
    assert "session" not in client.cookies


def _client_with_session() -> TestClient:
    signer = itsdangerous.TimestampSigner(str(settings.SECRET_KEY))
    data = b64encode(json.dumps({"some-key": "some-value"}).encode())
    return TestClient(app, headers={"Cookie": f"session={signer.sign(data).decode()}"})
