__import__("gooeysite.wsgi")  # Note: this must always be at the top

import asyncio

import sentry_sdk
from asgiref.sync import sync_to_async
from fastapi import HTTPException
from litellm.integrations.custom_logger import CustomLogger
from litellm.proxy._types import ProxyException

from app_users.models import AppUser
from daras_ai_v2 import settings
from daras_ai_v2.exceptions import InsufficientCredits, PaymentRequired, UserError
from gooeysite.bg_db_conn import db_middleware
from model_api.catalog import catalog
from model_api.route_allowlist import close_other_routes
from payments import credits
from workspaces.models import Workspace

# the fields of a call that can hold fallbacks, each with its own params
FALLBACK_FIELDS = [
    "fallbacks",
    "context_window_fallbacks",
    "content_policy_fallbacks",
    "router_settings_override",
]


async def start_catalog():
    """Run by LiteLLM as the Proxy starts (see start.sh)."""
    # not at the top: the Proxy imports this module while it starts
    from litellm.proxy import proxy_server

    close_other_routes(proxy_server.app)
    proxy_server.app.add_api_route("/health/models", health_models)
    # asyncio only keeps a weak reference to a task
    catalog.refresher = asyncio.create_task(catalog.refresh_periodically())


async def health_models():
    """The Dockerfile's health check: no traffic until the models have loaded."""
    if not catalog.deployments:
        raise HTTPException(503, "The models are still loading")
    return "ok"


class GooeyBilling(CustomLogger):
    """
    LiteLLM Proxy callbacks: check the model and the workspace before each
    call, then deduct its cost once it ends.
    """

    async def async_pre_call_hook(self, user_api_key_dict, cache, data, call_type):
        model = data["model"]
        if model not in catalog.deployments:
            raise proxy_error(
                400, "invalid_request_error", f"Model {model} is not available."
            )
        # don't let the client pick another endpoint, for the call or its fallbacks
        data.pop("litellm_credential_name", None)
        for field in FALLBACK_FIELDS:
            drop_credential_names(data.get(field))

        gooey = user_api_key_dict.metadata
        try:
            await check_credits(
                gooey["gooey_workspace_id"], gooey["gooey_user_id"], model
            )
        except PaymentRequired:
            raise proxy_error(
                402,
                "payment_required",
                "The Model API is only available to workspaces that have bought "
                f"credits or a plan. Buy credits at {billing_url()}.",
            )
        except InsufficientCredits:
            raise proxy_error(
                402,
                "insufficient_credits",
                f"Insufficient credits. Add credits at {billing_url()}.",
            )
        except UserError:
            raise proxy_error(
                403,
                "permission_error",
                "This API key's creator is no longer a member of its workspace.",
            )
        return data

    async def async_log_success_event(self, kwargs, response_obj, start_time, end_time):
        # also fires with the partial cost when a client disconnects mid-stream
        call_id = kwargs["litellm_call_id"]
        cost_usd = kwargs.get("response_cost")
        if cost_usd is None:
            sentry_sdk.capture_message(
                f"Model API call {call_id} ({kwargs.get('model')}) had no cost "
                "and was not charged"
            )
            return
        # the key's custom_auth metadata, as the Proxy logged it
        logged_metadata = kwargs["standard_logging_object"]["metadata"]
        await deduct_cost(
            logged_metadata["user_api_key_auth_metadata"], call_id, cost_usd
        )

    async def async_post_call_failure_hook(
        self, request_data, original_exception, user_api_key_dict, traceback_str=None
    ):
        """
        OpenRouter answers 402 while our own calls in progress reserve too many of its
        credits. Clients don't retry a 402, so tell them to try again once those end.
        """
        if getattr(original_exception, "status_code", None) != 402:
            return
        # LiteLLM only keeps the error's reason code for some providers
        if "given your current in-flight requests" not in str(original_exception):
            return
        headers = getattr(original_exception, "litellm_response_headers", None) or {}
        return HTTPException(
            429,
            "The model's provider has too many requests in progress. Please retry shortly.",
            headers={"retry-after": headers.get("retry-after", "120")},
        )


def drop_credential_names(value):
    # LiteLLM's own iter_request_fallback_targets needs the Proxy's dependencies, which
    # the main app doesn't install
    if isinstance(value, dict):
        value.pop("litellm_credential_name", None)
        value = value.values()
    elif not isinstance(value, list):
        return
    for item in value:
        drop_credential_names(item)


@sync_to_async(thread_sensitive=False)
@db_middleware
def check_credits(workspace_id: int, user_id: int, model: str):
    """
    Raise PaymentRequired unless the workspace has paid for credits or a plan,
    and InsufficientCredits unless the balance is positive, after one
    auto-recharge attempt. A call's cost is only known once it ends, so it's
    deducted afterwards and may take the balance below zero.
    """
    workspace = Workspace.objects.get(id=workspace_id)
    if not workspace.is_paying:
        # free signup credits are easy to collect with new accounts, and the
        # Model API would spend them on any served model
        raise PaymentRequired([model], workspace=workspace)
    user = AppUser.objects.get(id=user_id)
    for _ in credits.ensure_credits_and_auto_recharge(workspace, user, 1):
        pass


@sync_to_async(thread_sensitive=False)
@db_middleware
def deduct_cost(gooey: dict, call_id: str, cost_usd: float):
    """
    Deduct a call's provider cost from the key's workspace. Charging the same
    `call_id` again is a no-op; gooey_auth refuses client-set call ids.
    """
    amount = credits.credits_for_cost(cost_usd)
    if not amount:
        return
    workspace = Workspace.objects.get(id=gooey["gooey_workspace_id"])
    user = AppUser.objects.get(id=gooey["gooey_user_id"])
    credits.deduct_credits(
        workspace,
        user,
        amount,
        invoice_id=f"{credits.MODEL_API_INVOICE_PREFIX}{call_id}",
    )


def billing_url() -> str:
    return f"{settings.APP_BASE_URL.rstrip('/')}/account/billing/"


def proxy_error(status_code: int, type_: str, message: str) -> ProxyException:
    return ProxyException(message=message, type=type_, param=None, code=status_code)


gooey_model_api = GooeyBilling()
