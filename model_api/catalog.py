"""
Load Gooey's chat models, with their endpoint's URL and key, into LiteLLM's router.
They can be called by Gooey name or by their provider's model ID. The other models in
LiteLLM's catalog can be called by model ID, for endpoints with a litellm_provider.
"""

import asyncio
from collections import defaultdict
from datetime import datetime, timedelta, timezone

import litellm
from asgiref.sync import sync_to_async
from litellm.litellm_core_utils.get_model_cost_map import (
    get_model_cost_map_loaded_at,
    refetch_model_cost_map,
)
from litellm.types.router import Deployment, LiteLLM_Params
from litellm.types.utils import CredentialItem
from loguru import logger

from ai_models.models import AIModelEndpoint, AIModelSpec
from gooeysite.bg_db_conn import db_middleware
from usage_costs.models import ModelPricing, ModelSku

REFRESH_INTERVAL_SEC = 5 * 60
COST_MAP_MAX_AGE = timedelta(hours=6)

TOKEN_RATES = {
    ModelSku.llm_prompt: "input_cost_per_token",
    ModelSku.llm_completion: "output_cost_per_token",
    ModelSku.llm_cached_prompt: "cache_read_input_token_cost",
    ModelSku.llm_cache_write: "cache_creation_input_token_cost",
}


class ModelCatalog:
    def __init__(self):
        # by model_name, which is what clients send
        self.deployments: dict[str, Deployment] = {}
        # the names that /v1/models lists
        self.gooey_names: list[str] = []
        # the URL and key of each endpoint, by its id. Kept out of the deployments because
        # /v1/model/info shows them. If a key fails to load, the last one stays.
        self.credentials: dict[str, CredentialItem] = {}

    async def refresh_periodically(self):
        # not at the top: the Proxy imports this module while it starts
        from litellm.proxy import proxy_server

        # there once the Proxy has read its config
        while not proxy_server.llm_router:
            await asyncio.sleep(0.1)
        while True:
            try:
                await self.refresh(proxy_server.llm_router)
            except Exception:
                logger.exception("Cannot refresh the Model API catalog")
            if self.deployments:
                await asyncio.sleep(REFRESH_INTERVAL_SEC)
            else:
                # the first load failed, so try again soon
                await asyncio.sleep(10)

    async def refresh(self, router: litellm.Router):
        deployments, gooey_names = await load_deployments(self.credentials)

        litellm.credential_list = list(self.credentials.values())
        for name in self.deployments.keys() - deployments.keys():
            router.delete_deployment(id=f"gooey:{name}")
        for name, deployment in deployments.items():
            current = self.deployments.get(name)
            if not current or current.litellm_params != deployment.litellm_params:
                router.upsert_deployment(deployment)

        # get LiteLLM's new prices, and its new models for the next refresh. Only when our
        # models change or every few hours, because this blocks all requests for a few seconds
        cost_map_age = datetime.now(timezone.utc) - get_model_cost_map_loaded_at()
        if gooey_names != self.gooey_names or cost_map_age > COST_MAP_MAX_AGE:
            # if it fails, LiteLLM logs why
            await refetch_model_cost_map(url=litellm.model_cost_map_url)

        self.deployments, self.gooey_names = deployments, gooey_names


@sync_to_async(thread_sensitive=False)
@db_middleware
def load_deployments(
    credentials: dict[str, CredentialItem],
) -> tuple[dict[str, Deployment], list[str]]:
    """Returns the deployments by model_name, and the names to list."""
    # where two have the same model_name, the later one stays
    deployments = {}

    # LiteLLM's models, by model ID
    for endpoint in AIModelEndpoint.objects.filter(
        api_key__isnull=False
    ).select_related("api_key"):
        credential = create_credential(endpoint, credentials.get(str(endpoint.id)))
        if credential:
            credentials[credential.credential_name] = credential
        # if the key failed to load, the last one may still be there
        if endpoint.litellm_provider and str(endpoint.id) in credentials:
            for model_id in get_catalog_model_ids(endpoint.litellm_provider):
                deployments[model_id] = make_deployment(
                    model_id, model_id, endpoint, prices={}
                )

    # Gooey's models, by model ID and then by Gooey name
    specs = (
        AIModelSpec.objects.for_model_api()
        .filter(endpoint__in=credentials)
        .select_related("endpoint")
        .order_by("created_at")
    )
    prices = load_prices()
    for field in ("model_id", "name"):
        for spec in specs:
            model_name = getattr(spec, field)
            deployments[model_name] = make_deployment(
                model_name, spec.model_id, spec.endpoint, prices[spec.model_id]
            )
    return deployments, sorted(spec.name for spec in specs)


def create_credential(
    endpoint: AIModelEndpoint, last: CredentialItem | None
) -> CredentialItem | None:
    # loading a key is slow, so only do it when its secret changes
    version = {"id": endpoint.api_key.id, "updated_at": endpoint.api_key.updated_at}
    if last and last.credential_info == version:
        api_key = last.credential_values["api_key"]
    else:
        try:
            api_key = endpoint.get_api_key().strip()
        except Exception as e:
            logger.error(f"Cannot load the API key of {endpoint}: {type(e).__name__}")
            return None
    if endpoint.litellm_provider:
        # LiteLLM knows the URLs of its own providers
        base_url = None
    else:
        base_url = endpoint.base_url
    return CredentialItem(
        credential_name=str(endpoint.id),
        credential_values={"api_base": base_url, "api_key": api_key},
        credential_info=version,
    )


def get_catalog_model_ids(provider: str) -> list[str]:
    return [
        key.removeprefix(f"{provider}/")
        for key, info in litellm.model_cost.items()
        if info.get("litellm_provider") == provider
        and info.get("mode") in ("chat", "responses")
        and info.get("input_cost_per_token")
        and info.get("output_cost_per_token")
        # LiteLLM adds the prices of our own models by their id
        and not key.startswith("gooey:")
    ]


def make_deployment(
    model_name: str,
    model_id: str,
    endpoint: AIModelEndpoint,
    prices: dict[str, float],
) -> Deployment:
    if endpoint.litellm_provider:
        provider = endpoint.litellm_provider
    elif ".modal.run" in endpoint.base_url:
        # LiteLLM polls /v1/models of "openai" endpoints for their token limits, which
        # would keep Modal's GPUs running. It doesn't poll "custom_openai", the same client
        provider = "custom_openai"
    else:
        # LiteLLM's client for any OpenAI-compatible URL, such as Requesty's
        provider = "openai"
    params = LiteLLM_Params(
        model=f"{provider}/{model_id}",
        litellm_credential_name=str(endpoint.id),
        **prices,
    )
    # Claude only caches prompts up to the messages that are marked
    if "claude" in model_id:
        params["cache_control_injection_points"] = [
            {"location": "message", "role": "system"},
            {"location": "message", "index": -1},
        ]
    return Deployment(
        model_name=model_name,
        litellm_params=params,
        model_info={"id": f"gooey:{model_name}"},
    )


def load_prices() -> dict[str, dict[str, float]]:
    prices = defaultdict(dict)
    for price in ModelPricing.objects.filter(sku__in=TOKEN_RATES, unit_quantity__gt=0):
        model_prices = prices[price.model_id]
        token_cost = float(price.unit_cost / price.unit_quantity)
        if price.sku == ModelSku.llm_prompt:
            # the default for models without cache prices
            model_prices.setdefault("cache_read_input_token_cost", token_cost)
            model_prices.setdefault("cache_creation_input_token_cost", token_cost)
        model_prices[TOKEN_RATES[price.sku]] = token_cost
    return prices


catalog = ModelCatalog()
