import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from model_api.route_allowlist import ALLOWED_ROUTES, close_other_routes


@pytest.fixture
def client():
    """A started app that answers on every path, as LiteLLM does on many."""
    app = FastAPI()

    @app.api_route("/{path:path}", methods=["GET", "POST"])
    async def catch_all():
        return "reached LiteLLM"

    @app.websocket("/{path:path}")
    async def catch_all_websocket():
        raise AssertionError("reached LiteLLM")

    with TestClient(app) as client:
        close_other_routes(app)
        yield client


@pytest.mark.parametrize("path", sorted(ALLOWED_ROUTES))
def test_serves_allowed_routes(client, path):
    assert client.post(path).json() == "reached LiteLLM"


@pytest.mark.parametrize(
    "path",
    [
        "/",
        "/openapi.json",
        "/public/litellm_model_cost_map",
        "/key/generate",
        "/v1/responses",
        # these start with an allowed route
        "/models/gemini-3.5-flash:streamGenerateContent",
        "/v1/models/gpt-4.1-mini",
        "/v1/chat/completions/",
        # other spellings of an allowed or a closed route
        "//v1/chat/completions",
        "/v1/models/../../openapi.json",
        "/v1/models%2F..%2F..%2Fopenapi.json",
        "/V1/MODELS",
    ],
)
def test_closes_other_routes(client, path):
    for method in ("GET", "POST"):
        r = client.request(method, f"http://testserver{path}")
        assert r.status_code == 404
        assert r.json() == {"detail": "Not Found"}


def test_query_string_does_not_open_a_route(client):
    assert client.get("/openapi.json?x=/v1/models").status_code == 404
    assert client.get("/v1/models?x=1").status_code == 200


@pytest.mark.parametrize("path", ["/v1/realtime", "/v1/chat/completions"])
def test_refuses_websockets(client, path):
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(path):
            pass
