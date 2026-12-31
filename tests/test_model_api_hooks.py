import asyncio

import pytest
from fastapi import HTTPException
from litellm.exceptions import APIError
from litellm.proxy._types import ProxyException, UserAPIKeyAuth
from litellm.types.router import Deployment, LiteLLM_Params

from bots.models import AppUser
from model_api import hooks
from workspaces.models import Workspace


@pytest.fixture(autouse=True)
def served_models(monkeypatch):
    params = LiteLLM_Params(model="openai/gpt-4.1-mini", litellm_credential_name="1")
    deployment = Deployment(model_name="gpt-4.1-mini", litellm_params=params)
    monkeypatch.setattr(hooks.catalog, "deployments", {"gpt-4.1-mini": deployment})


def test_pre_call_hook_serves_paying_workspace(transactional_db):
    key = make_key(balance=100, is_paying=True)
    data = {"model": "gpt-4.1-mini"}
    assert run_pre_call_hook(key, data) is data


def test_pre_call_hook_ignores_client_chosen_endpoint(transactional_db):
    key = make_key(balance=100, is_paying=True)
    other_endpoint = {"model": "gpt-4.1-mini", "litellm_credential_name": "7"}
    data = run_pre_call_hook(
        key,
        {
            **other_endpoint,
            "fallbacks": [
                {**other_endpoint, "fallbacks": [{**other_endpoint}]},
            ],
            "context_window_fallbacks": [{"gpt-4.1-mini": [{**other_endpoint}]}],
            "content_policy_fallbacks": ["gpt-4.1-mini", {**other_endpoint}],
            "router_settings_override": {"fallbacks": [{**other_endpoint}]},
        },
    )
    assert "litellm_credential_name" not in str(data)
    assert data["fallbacks"][0]["model"] == "gpt-4.1-mini"


def test_pre_call_hook_refuses_unknown_model():
    with pytest.raises(ProxyException) as e:
        run_pre_call_hook(UserAPIKeyAuth(), {"model": "not-a-real-model"})
    assert e.value.code == "400"


def test_pre_call_hook_refuses_free_workspace_with_free_credits(transactional_db):
    key = make_key(balance=1000, is_paying=False)
    with pytest.raises(ProxyException) as e:
        run_pre_call_hook(key, {"model": "gpt-4.1-mini"})
    assert e.value.code == "402"
    assert e.value.type == "payment_required"


def test_pre_call_hook_refuses_paying_workspace_without_credits(transactional_db):
    key = make_key(balance=0, is_paying=True)
    with pytest.raises(ProxyException) as e:
        run_pre_call_hook(key, {"model": "gpt-4.1-mini"})
    assert e.value.code == "402"
    assert e.value.type == "insufficient_credits"


def test_openrouter_in_flight_credits_error_is_retryable():
    exc = provider_402(
        "This request would exceed your available credits given your current in-flight "
        "requests. Retry after in-flight requests settle, or add credits."
    )
    error = run_failure_hook(exc)
    assert error.status_code == 429
    assert error.headers == {"retry-after": "120"}

    exc.litellm_response_headers = {"retry-after": "30"}
    assert run_failure_hook(exc).headers == {"retry-after": "30"}


def test_other_credits_errors_are_unchanged():
    assert run_failure_hook(provider_402("This request requires more credits.")) is None
    ours = hooks.proxy_error(402, "insufficient_credits", "Insufficient credits.")
    assert run_failure_hook(ours) is None


def run_failure_hook(exc: Exception) -> HTTPException | None:
    return asyncio.run(
        hooks.gooey_model_api.async_post_call_failure_hook({}, exc, UserAPIKeyAuth())
    )


def provider_402(message: str) -> APIError:
    return APIError(402, message, llm_provider="openrouter", model="gpt-4.1-mini")


def run_pre_call_hook(key: UserAPIKeyAuth, data: dict) -> dict:
    return asyncio.run(
        hooks.gooey_model_api.async_pre_call_hook(key, None, data, "acompletion")
    )


def make_key(balance: int, is_paying: bool) -> UserAPIKeyAuth:
    user = AppUser.objects.create(uid="test_user", is_anonymous=False)
    workspace = Workspace(
        name="myteam",
        created_by=user,
        is_personal=True,
        balance=balance,
        is_paying=is_paying,
    )
    workspace.create_with_owner()
    return UserAPIKeyAuth(
        metadata={"gooey_workspace_id": workspace.id, "gooey_user_id": user.id}
    )


def test_health_check_waits_for_the_models(monkeypatch):
    monkeypatch.setattr(hooks.catalog, "deployments", {})
    with pytest.raises(HTTPException) as exc:
        asyncio.run(hooks.health_models())
    assert exc.value.status_code == 503

    monkeypatch.setattr(hooks.catalog, "deployments", {"a": None})
    assert asyncio.run(hooks.health_models()) == "ok"
