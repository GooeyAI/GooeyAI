import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import litellm
import litellm.proxy
import pytest
from litellm.litellm_core_utils.credential_accessor import CredentialAccessor
from litellm.litellm_core_utils.get_model_cost_map import (
    adopt_model_cost_map,
    refetch_model_cost_map,
)
from litellm.llms.openai_like.model_info import MODEL_INFO_DISCOVERY_PROVIDERS
from litellm.types.router import Deployment, LiteLLM_Params

from ai_models.models import AIModelEndpoint, AIModelSpec, ModelProvider
from bots.models import AppUser
from managed_secrets.models import ManagedSecret
from model_api import catalog as catalog_module
from model_api.catalog import ModelCatalog
from usage_costs.models import ModelCategory, ModelPricing, ModelSku
from workspaces.models import Workspace


@pytest.fixture(autouse=True)
def api_keys(transactional_db, monkeypatch):
    """Fake API keys by endpoint name. A missing one fails to load."""
    monkeypatch.setenv("LITELLM_LOCAL_MODEL_COST_MAP", "true")
    monkeypatch.setattr(litellm, "credential_list", [])
    keys = {}
    monkeypatch.setattr(AIModelEndpoint, "get_api_key", lambda self: keys[self.name])
    return keys


@pytest.fixture(autouse=True)
def cost_map(monkeypatch):
    """When LiteLLM's models and prices were loaded, and how often they were reloaded."""
    state = SimpleNamespace(loaded_at=datetime.now(timezone.utc), reloads=0)

    async def refetch(url):
        # the Proxy's LiteLLM also installs what it fetched, unlike the main app's
        result = await refetch_model_cost_map(url=url)
        adopt_model_cost_map(result.model_cost_map)
        state.loaded_at = datetime.now(timezone.utc)
        state.reloads += 1

    monkeypatch.setattr(catalog_module, "refetch_model_cost_map", refetch)
    monkeypatch.setattr(
        catalog_module, "get_model_cost_map_loaded_at", lambda: state.loaded_at
    )
    return state


def test_gooey_models(api_keys):
    api_keys.update(a="sk-a", b="sk-b")
    make_spec("old", "shared", make_endpoint("a", "https://a.com/v1"))
    make_spec("new", "shared", make_endpoint("b", "https://b.com/v1"))
    make_spec("unpriced", "unpriced", AIModelEndpoint.objects.first(), priced=False)
    make_spec("no_key", "no-key", make_endpoint("c", "https://c.com/v1"))
    catalog, _ = load_catalog()

    assert catalog.gooey_names == ["new", "old"]
    assert set(catalog.deployments) == {"new", "old", "shared"}
    assert get_credentials(catalog, "old")["api_base"] == "https://a.com/v1"
    assert get_credentials(catalog, "new") == {
        "api_base": "https://b.com/v1",
        "api_key": "sk-b",
    }
    # /v1/model/info shows these, so no URL or key
    params = LiteLLM_Params(
        model="openai/shared",
        litellm_credential_name=str(AIModelEndpoint.objects.get(name="b").id),
        input_cost_per_token=2e-6,
        output_cost_per_token=4e-6,
        cache_read_input_token_cost=2e-6,
        cache_creation_input_token_cost=2e-6,
    )
    for name in ("new", "shared"):
        assert catalog.deployments[name] == Deployment(
            model_name=name,
            litellm_params=params,
            model_info={"id": f"gooey:{name}"},
        )


def test_modal_endpoints_are_not_polled(api_keys):
    api_keys.update(a="sk-a", b="sk-b")
    make_spec("agri", "ai71/agri", make_endpoint("a", "https://x--serve.modal.run/v1"))
    make_spec("other", "other", make_endpoint("b", "https://b.com/v1"))
    catalog, _ = load_catalog()

    for name in ("agri", "ai71/agri"):
        params = catalog.deployments[name].litellm_params
        assert params.model == "custom_openai/ai71/agri"
    assert catalog.deployments["other"].litellm_params.model == "openai/other"
    assert "openai" in MODEL_INFO_DISCOVERY_PROVIDERS
    assert "custom_openai" not in MODEL_INFO_DISCOVERY_PROVIDERS


def test_litellm_models_are_served_but_not_listed(api_keys):
    api_keys.update(a="sk-a", b="sk-b", c="sk-c")
    make_endpoint("a", "https://api.anthropic.com/v1", "anthropic")
    make_endpoint(
        "b", "https://generativelanguage.googleapis.com/v1beta/openai/", "gemini"
    )
    # blank, so none of LiteLLM's OpenAI models
    make_endpoint("c", "https://api.openai.com/v1")
    catalog, _ = load_catalog()

    assert catalog.gooey_names == []
    assert (
        catalog.deployments["claude-haiku-4-5"].litellm_params.model
        == "anthropic/claude-haiku-4-5"
    )
    assert catalog.deployments["claude-haiku-4-5"].litellm_params[
        "cache_control_injection_points"
    ]
    assert get_credentials(catalog, "claude-haiku-4-5") == {
        "api_base": None,
        "api_key": "sk-a",
    }
    assert (
        catalog.deployments["gemini-3.5-flash"].litellm_params.model
        == "gemini/gemini-3.5-flash"
    )
    assert "gpt-4.1-mini" not in catalog.deployments


def test_refresh(api_keys, cost_map):
    api_keys.update(a="old", b="old")
    make_spec("one", "one", make_endpoint("a", "https://api.openai.com/v1", "openai"))
    make_spec("two", "two", make_endpoint("b", "https://b.com/v1"))
    gone = make_spec("gone", "gone", AIModelEndpoint.objects.first())
    catalog, router = load_catalog()
    names = set(catalog.deployments)
    assert set(router.get_model_names()) == names

    api_keys["a"] = "new"
    del api_keys["b"]  # keeps its last key
    for secret in ManagedSecret.objects.all():
        secret.save()
    gone.delete()
    refresh(catalog, router)
    assert set(router.get_model_names()) == names - {"gone"}
    assert get_credentials(catalog, "one")["api_key"] == "new"
    assert get_credentials(catalog, "two")["api_key"] == "old"

    # our prices survive a reload of LiteLLM's catalog, and a key is only loaded again
    # when its secret changes
    api_keys["a"] = "not loaded"
    cost_map.loaded_at -= timedelta(hours=7)
    reloads = cost_map.reloads
    refresh(catalog, router)
    assert cost_map.reloads == reloads + 1
    assert get_credentials(catalog, "one")["api_key"] == "new"
    assert litellm.model_cost["gooey:one"]["input_cost_per_token"] == 2e-6


def test_cost_map_reloads_when_models_change_or_after_6_hours(api_keys, cost_map):
    api_keys.update(a="sk-a")
    endpoint = make_endpoint("a", "https://a.com/v1")
    make_spec("one", "one", endpoint)
    catalog, router = load_catalog()
    assert cost_map.reloads == 1
    refresh(catalog, router)
    assert cost_map.reloads == 1

    make_spec("two", "two", endpoint)
    refresh(catalog, router)
    refresh(catalog, router)
    assert cost_map.reloads == 2

    cost_map.loaded_at -= timedelta(hours=5)
    refresh(catalog, router)
    assert cost_map.reloads == 2
    cost_map.loaded_at -= timedelta(hours=2)
    refresh(catalog, router)
    refresh(catalog, router)
    assert cost_map.reloads == 3


def test_background_refresh(monkeypatch):
    monkeypatch.setattr(catalog_module, "REFRESH_INTERVAL_SEC", 0.01)
    # the real one needs litellm[proxy], which the main app doesn't install
    proxy_server = SimpleNamespace(llm_router=None)
    monkeypatch.setattr(litellm.proxy, "proxy_server", proxy_server, raising=False)
    calls = []

    async def refresh(self, router):
        calls.append(router)
        self.deployments = {"a": None}
        # a failure doesn't stop the next refresh
        if len(calls) == 2:
            raise RuntimeError

    monkeypatch.setattr(ModelCatalog, "refresh", refresh)

    async def run():
        task = asyncio.create_task(ModelCatalog().refresh_periodically())
        await asyncio.sleep(0.2)
        assert not calls  # the Proxy is still starting
        proxy_server.llm_router = "router"
        await asyncio.sleep(0.5)
        task.cancel()

    asyncio.run(run())
    assert len(calls) > 3 and set(calls) == {"router"}


def get_credentials(catalog: ModelCatalog, model: str) -> dict:
    name = catalog.deployments[model].litellm_params.litellm_credential_name
    return CredentialAccessor.get_credential_values(name)


def load_catalog() -> tuple[ModelCatalog, litellm.Router]:
    catalog, router = ModelCatalog(), litellm.Router(model_list=[])
    refresh(catalog, router)
    return catalog, router


def refresh(catalog: ModelCatalog, router: litellm.Router):
    asyncio.run(catalog.refresh(router))


def make_spec(name, model_id, endpoint, priced=True) -> AIModelSpec:
    for sku, cost in [(ModelSku.llm_prompt, 2), (ModelSku.llm_completion, 4)]:
        if priced:
            ModelPricing.objects.get_or_create(
                model_id=model_id,
                sku=sku,
                defaults=dict(
                    model_name=name,
                    unit_cost=cost,
                    unit_quantity=1_000_000,
                    category=ModelCategory.LLM,
                ),
            )
    return AIModelSpec.objects.create(
        category=AIModelSpec.Categories.llm,
        name=name,
        label=name,
        model_id=model_id,
        provider=ModelProvider.openai_chat,
        endpoint=endpoint,
    )


def make_endpoint(
    name: str, base_url: str, litellm_provider: str = ""
) -> AIModelEndpoint:
    user, _ = AppUser.objects.get_or_create(uid="test_user", is_anonymous=False)
    workspace = Workspace.objects.filter(created_by=user).first()
    if not workspace:
        workspace = Workspace(name="myteam", created_by=user, is_personal=True)
        workspace.create_with_owner()
    # skip the custom create(), which writes the value to Key Vault
    secret = ManagedSecret(workspace=workspace, name=name)
    secret.save()
    return AIModelEndpoint.objects.create(
        name=name,
        base_url=base_url,
        api_key=secret,
        litellm_provider=litellm_provider,
    )
