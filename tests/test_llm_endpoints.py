from importlib import import_module
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from ai_models.models import AIModelEndpoint, AIModelSpec, ModelProvider
from app_users.models import AppUser
from managed_secrets.models import ManagedSecret
from workspaces.models import Workspace


pytestmark = pytest.mark.django_db
URL = "https://gateway.example.org/v1"
KEY = "synthetic-credential-for-testing-only"


def test_spec_without_endpoint_never_uses_the_env_key(vault, monkeypatch):
    from daras_ai_v2.language_model import get_openai_client

    monkeypatch.setenv("OPENAI_API_KEY", "ignored")
    for spec in (make_spec("missing"), make_spec("partial", base_url=URL)):
        with pytest.raises(AttributeError):
            get_openai_client(spec.model_id, spec=spec)


def test_openai_client_defaults_to_openai_but_never_sends_its_key_elsewhere(
    monkeypatch,
):
    from daras_ai_v2 import settings
    from daras_ai_v2.exceptions import UserError
    from daras_ai_v2.language_model import get_openai_client

    monkeypatch.setattr(settings, "OPENAI_API_KEY", KEY)
    client = get_openai_client("whisper-1")
    assert str(client.base_url) == "https://api.openai.com/v1/"
    assert client.api_key == KEY
    with pytest.raises(UserError):
        get_openai_client("other", base_url=URL, api_key="")


def test_realtime_uses_the_linked_url_and_key(vault, monkeypatch):
    from daras_ai_v2 import language_model_openai_audio

    spec = make_spec(
        "realtime", endpoint=make_endpoint("wss://gateway.example.org/v1/realtime")
    )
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
    "endpoint_url, model_id",
    [
        (
            "https://generativelanguage.googleapis.com/v1beta/openai/",
            "gemini-3.5-flash",
        ),
        ("https://generativelanguage.googleapis.com/custom/", "gemini-3.5-flash"),
        ("https://openrouter.ai/api/v1", "google/gemini-3.5-flash"),
    ],
)
def test_chat_sends_and_bills_the_stored_model_id(
    vault, monkeypatch, endpoint_url, model_id
):
    import json

    from openai import _base_client

    from daras_ai_v2.language_model import _get_chat_completions_create

    # httpx, or httpx2 in newer versions of openai
    httpx = import_module(_base_client.URL.__module__.split(".")[0])
    send = MagicMock(
        return_value=httpx.Response(200, json={"model": model_id, "choices": []})
    )
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", send)
    spec = make_spec("chat", endpoint=make_endpoint(endpoint_url), model_id=model_id)
    completion, billed_id = _get_chat_completions_create(
        spec=spec, model=spec.model_id, messages=[{"role": "user", "content": "OK"}]
    )()
    request = send.call_args.args[0]
    assert str(request.url) == endpoint_url.rstrip("/") + "/chat/completions"
    assert request.headers["authorization"] == f"Bearer {KEY}"
    assert json.loads(request.content)["model"] == model_id
    assert completion.model == model_id
    assert billed_id == model_id


@pytest.mark.parametrize("version", [1.0, 3.8])
def test_gemini_gets_plain_reasoning_effort(monkeypatch, version):
    from daras_ai_v2.language_model import run_openai_chat

    spec = make_spec(
        "gemini_3_5_flash",
        model_id="gemini-3.5-flash",
        version=version,
        llm_is_thinking_model=True,
    )
    create = MagicMock(side_effect=InterruptedError)
    monkeypatch.setattr(
        "daras_ai_v2.language_model._get_chat_completions_create", create
    )
    with pytest.raises(InterruptedError):
        run_openai_chat(
            model=spec,
            messages=[{"role": "user", "content": "OK"}],
            max_tokens=10,
            num_outputs=1,
            reasoning_effort="low",
            start_chunk_size=1,
            stop_chunk_size=1,
            step_chunk_size=1,
        )
    assert create.call_args.kwargs["reasoning_effort"] == "low"
    assert "google" not in (create.call_args.kwargs.get("extra_body") or {})


@pytest.mark.parametrize("provider", [ModelProvider.mistral, ModelProvider.groq])
@pytest.mark.parametrize("suffix", ["", "/"])
def test_chat_keeps_the_configured_path(vault, monkeypatch, provider, suffix):
    from daras_ai_v2.language_model import _run_groq_chat, _run_mistral_chat

    base = URL + "/custom/v2"
    spec = make_spec("chat", endpoint=make_endpoint(base + suffix))
    spec.provider = provider
    post = MagicMock()
    post.return_value.status_code = 200
    post.return_value.json.return_value = {
        "usage": {"prompt_tokens": 1, "completion_tokens": 1},
        "choices": [],
    }
    monkeypatch.setattr("daras_ai_v2.language_model.requests.post", post)
    monkeypatch.setattr("usage_costs.cost_utils.record_cost_auto", MagicMock())
    if provider == ModelProvider.mistral:
        _run_mistral_chat(spec=spec, messages=[], max_tokens=10, num_outputs=1)
        expected = base + "/v1/chat/completions"
    else:
        _run_groq_chat(
            spec=spec,
            messages=[],
            max_tokens=10,
            temperature=0,
            tools=None,
            stop=None,
            response_format_type=None,
        )
        expected = base + "/chat/completions"
    assert post.call_args.args == (expected,)
    assert post.call_args.kwargs["headers"] == {"Authorization": f"Bearer {KEY}"}


@pytest.mark.parametrize(
    "url", ["https://generativelanguage.googleapis.com", URL, URL + "/"]
)
def test_native_gemini_uses_the_configured_base(vault, monkeypatch, url):
    from daras_ai_v2.language_model import _call_gemini_api

    spec = make_spec("native", endpoint=make_endpoint(url), model_id="gemini-test")
    spec.provider = ModelProvider.gemini
    post = MagicMock()
    post.return_value.status_code = 200
    post.return_value.json.return_value = {
        "candidates": [{"content": {"parts": [{"text": "OK"}]}}]
    }
    monkeypatch.setattr("daras_ai_v2.language_model.requests.post", post)
    monkeypatch.setattr("usage_costs.cost_utils.record_cost_auto", MagicMock())
    assert (
        _call_gemini_api(spec=spec, contents=[], max_output_tokens=10, temperature=0)
        == "OK"
    )
    assert post.call_args.args == (
        url.rstrip("/") + "/v1beta/models/gemini-test:generateContent",
    )
    assert post.call_args.kwargs["headers"] == {"x-goog-api-key": KEY}


@pytest.mark.parametrize(
    "url", [URL, "https://generativelanguage.googleapis.com/v1beta/openai/"]
)
def test_litellm_responses_uses_the_linked_url_and_key(vault, monkeypatch, url):
    import litellm
    from daras_ai_v2.language_model import _get_responses_create

    spec = make_spec("responses", endpoint=make_endpoint(url))
    spec.provider = ModelProvider.litellm_responses
    create = MagicMock()
    monkeypatch.setattr(litellm, "responses", create)
    _get_responses_create(spec=spec, model=spec.model_id, stream=False)()
    assert create.call_args.kwargs["api_base"] == url
    assert create.call_args.kwargs["model"] == spec.model_id
    assert create.call_args.kwargs["api_key"] == KEY


@pytest.mark.parametrize(
    "provider,runner",
    [
        (ModelProvider.openai_chat, "language_model.run_openai_chat"),
        (ModelProvider.openai_responses, "language_model.run_openai_responses"),
        (ModelProvider.litellm_responses, "language_model.run_openai_responses"),
        (ModelProvider.openai_realtime, "language_model.run_openai_audio"),
        (
            ModelProvider.anthropic_messages,
            "language_model_anthropic.run_anthropic_chat",
        ),
        (ModelProvider.gemini, "language_model._run_gemini_pro"),
        (ModelProvider.mistral, "language_model._run_mistral_chat"),
        (ModelProvider.groq, "language_model._run_groq_chat"),
    ],
)
def test_chat_client_follows_the_provider(vault, monkeypatch, provider, runner):
    from daras_ai_v2.language_model import _run_chat_model

    spec = make_spec("chat", endpoint=make_endpoint(), provider=provider)
    monkeypatch.setattr(f"daras_ai_v2.{runner}", MagicMock(return_value="ran"))
    assert (
        _run_chat_model(
            model=spec,
            messages=[],
            max_tokens=10,
            num_outputs=1,
            temperature=0,
            stop=None,
            avoid_repetition=False,
            tools=None,
            response_format_type=None,
            reasoning_effort=None,
            start_chunk_size=1,
            stop_chunk_size=1,
            step_chunk_size=1,
        )
        == "ran"
    )


def make_spec(name, **kwargs):
    return AIModelSpec.objects.create(
        name=name,
        label=name,
        category=kwargs.pop("category", AIModelSpec.Categories.llm),
        provider=kwargs.pop("provider", ModelProvider.openai_chat),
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
