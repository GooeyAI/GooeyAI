from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from ai_models.llm_endpoints import get_llm_endpoint
from ai_models.models import AIModelEndpoint, AIModelSpec, ModelProvider
from app_users.models import AppUser
from daras_ai_v2.exceptions import UserError
from managed_secrets.models import ManagedSecret
from workspaces.models import Workspace


pytestmark = pytest.mark.django_db
URL = "https://gateway.example.org/v1"
KEY = "synthetic-credential-for-testing-only"


def test_workspace_key_rotation(vault):
    endpoint = make_endpoint()
    assert endpoint.get_api_key() == KEY
    assert endpoint.get_api_key() == KEY
    assert vault.get_secret.call_count == 1
    secret = endpoint.api_key
    secret.value = "rotated"
    secret.save()
    assert endpoint.get_api_key() == "rotated"


def test_unmigrated_spec_and_missing_default_fail_closed(vault, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "ignored")
    with pytest.raises(UserError):
        get_llm_endpoint(make_spec("missing"))
    with pytest.raises(UserError):
        get_llm_endpoint(make_spec("partial", base_url=URL))
    with pytest.raises(UserError):
        get_llm_endpoint(make_spec("vertex", model_id="google/gemini-test"))


def test_realtime_uses_the_linked_url_and_key(vault, monkeypatch):
    from daras_ai_v2 import language_model_openai_audio

    spec = make_spec("realtime", endpoint=make_endpoint())
    connect = MagicMock()
    monkeypatch.setattr(language_model_openai_audio, "connect", connect)
    language_model_openai_audio.get_or_create_ws(spec)
    assert (
        connect.call_args.args[0]
        == "wss://gateway.example.org/v1/realtime?model=gpt-4.1-mini"
    )
    assert connect.call_args.kwargs["additional_headers"] == {
        "Authorization": f"Bearer {KEY}"
    }


@pytest.mark.parametrize(
    "endpoint_url, expected_model",
    [
        (
            "https://generativelanguage.googleapis.com/v1beta/openai/",
            "gemini-3.5-flash",
        ),
        ("https://openrouter.ai/api/v1", "google/gemini-3.5-flash"),
    ],
)
def test_chat_preserves_billing_id_and_gateway_prefix(
    vault, monkeypatch, endpoint_url, expected_model
):
    import json

    import httpx
    from daras_ai_v2.language_model import _get_chat_completions_create

    send = MagicMock(
        return_value=httpx.Response(200, json={"model": expected_model, "choices": []})
    )
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", send)
    spec = make_spec(
        "chat", endpoint=make_endpoint(endpoint_url), model_id="google/gemini-3.5-flash"
    )
    completion, billed_id = _get_chat_completions_create(
        spec=spec, model=spec.model_id, messages=[{"role": "user", "content": "OK"}]
    )()
    request = send.call_args.args[0]
    assert str(request.url) == endpoint_url.rstrip("/") + "/chat/completions"
    assert request.headers["authorization"] == f"Bearer {KEY}"
    assert json.loads(request.content)["model"] == expected_model
    assert completion.model == expected_model
    assert billed_id == "google/gemini-3.5-flash"


def test_gemini_live_and_chat_share_a_native_api_base():
    host = "https://generativelanguage.googleapis.com"
    for url in [host, host + "/v1beta/openai/", host + "/v1beta"]:
        assert AIModelEndpoint(base_url=url).gemini_api_base == host + "/v1beta"


def test_litellm_responses_uses_the_linked_url_and_key(vault, monkeypatch):
    import litellm
    from daras_ai_v2.language_model import _get_responses_create

    spec = make_spec("responses", endpoint=make_endpoint())
    spec.provider = ModelProvider.litellm_responses
    create = MagicMock()
    monkeypatch.setattr(litellm, "responses", create)
    _get_responses_create(spec=spec, model=spec.model_id, stream=False)()
    assert create.call_args.kwargs["api_base"] == URL
    assert create.call_args.kwargs["api_key"] == KEY


def make_spec(name, **kwargs):
    return AIModelSpec.objects.create(
        name=name,
        label=name,
        category=kwargs.pop("category", AIModelSpec.Categories.llm),
        provider=ModelProvider.openai,
        model_id=kwargs.pop("model_id", "gpt-4.1-mini"),
        **kwargs,
    )


def make_endpoint(base_url=URL):
    user = AppUser.objects.create(uid="endpoint", is_anonymous=False)
    team = Workspace.objects.create(name="Keys", created_by=user)
    secret = ManagedSecret.objects.create(
        workspace=team, created_by=user, name="KEY", value=KEY
    )
    return AIModelEndpoint.objects.create(
        name="gateway", base_url=base_url, api_key=secret
    )


@pytest.fixture
def vault(monkeypatch):
    values = {}
    client = MagicMock()
    client.set_secret.side_effect = values.__setitem__
    client.get_secret.side_effect = lambda name: SimpleNamespace(value=values[name])
    monkeypatch.setattr("managed_secrets.models._get_az_secret_client", lambda: client)
    return client
