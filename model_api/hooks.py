__import__("gooeysite.wsgi")  # Note: this must always be at the top

import asyncio
import datetime
import re

import anyio
import sentry_sdk
from asgiref.sync import sync_to_async
from litellm.integrations.custom_logger import CustomLogger
from litellm.proxy._types import ProxyException

from app_users.models import AppUser, AppUserTransaction
from bots.models import SavedRun, Workflow
from daras_ai_v2 import settings
from daras_ai_v2.exceptions import InsufficientCredits, PaymentRequired, UserError
from gooeysite.bg_db_conn import db_middleware
from model_api.routing import ModelNotFound, ModelNotPriced, resolve_model
from model_api.stateless import StatefulRequest, make_stateless
from model_api.streams import (
    StreamedOutput,
    bill_abandoned_stream,
    is_unpriced_on_disconnect,
)
from payments import credits
from workspaces.models import Workspace


# The client session ids kept on runs. LiteLLM checks the ones it reads from
# headers, but not a body's `metadata.session_id`.
SESSION_ID_PATTERN = re.compile(r"[A-Za-z0-9_.:-]{1,256}")


class GooeyBilling(CustomLogger):
    """
    LiteLLM Proxy callbacks: resolve the model and check the workspace before
    each call, then deduct its cost once it ends and record it as a Model API
    run.
    """

    async def async_pre_call_hook(self, user_api_key_dict, cache, data, call_type):
        model = data["model"]
        try:
            data["model"] = resolve_model(model, call_type)
        except ModelNotFound as e:
            raise proxy_error(404, "invalid_request_error", f"Model {e} not found.")
        except ModelNotPriced as e:
            raise proxy_error(
                400, "invalid_request_error", f"Model {e} is not available: no pricing."
            )
        # Responses calls, including Cursor's, which the Proxy bridges to them
        if call_type == "aresponses":
            try:
                make_stateless(data)
            except StatefulRequest as e:
                raise proxy_error(400, "invalid_request_error", str(e))
            # on /cursor/chat/completions the Proxy files its own metadata, the
            # key's Gooey ids included, under `metadata`: a Responses call sends
            # that field to the provider and doesn't log from it, so the call
            # would go unbilled
            if "litellm_metadata" not in data:
                data["litellm_metadata"] = data.pop("metadata", None) or {}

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

    async def async_post_call_streaming_iterator_hook(
        self, user_api_key_dict, response, request_data
    ):
        if not is_unpriced_on_disconnect(request_data):
            async for chunk in response:
                yield chunk
            return
        # the Proxy closes this generator when the client disconnects
        streamed = StreamedOutput()
        try:
            async for chunk in response:
                streamed.add(chunk)
                yield chunk
        # a disconnect cancels the read from the provider, or closes this
        # generator between chunks
        except (asyncio.CancelledError, GeneratorExit):
            with anyio.CancelScope(shield=True):
                await bill_abandoned_stream(request_data, streamed)
            raise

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
        await deduct_cost(
            kwargs["standard_logging_object"],
            call_id,
            cost_usd,
            client_session_id(kwargs),
        )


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
def deduct_cost(
    logged: dict, call_id: str, cost_usd: float, session_id: str | None = None
):
    """
    Deduct a call's provider cost from the key's workspace, and record the call
    as a Model API run linked to that charge, so it shows in run history and
    credit usage. Each call is its own run, with the client's `session_id` in
    its variables. Charging the same `call_id` again is a no-op; gooey_auth
    refuses client-set call ids. Calls that cost nothing get no run either.
    """
    amount = credits.credits_for_cost(cost_usd)
    if not amount:
        return
    # the key's custom_auth metadata, as the Proxy logged it
    gooey = logged["metadata"]["user_api_key_auth_metadata"]
    workspace = Workspace.objects.get(id=gooey["gooey_workspace_id"])
    user = AppUser.objects.get(id=gooey["gooey_user_id"])
    transaction = credits.deduct_credits(
        workspace, user, amount, invoice_id=f"gooey_model_api_{call_id}"
    )
    record_run(workspace, user, transaction, logged, call_id, cost_usd, session_id)


def record_run(
    workspace: Workspace,
    user: AppUser,
    transaction: AppUserTransaction,
    logged: dict,
    call_id: str,
    cost_usd: float,
    session_id: str | None = None,
) -> SavedRun:
    """
    The call's Model API run, keyed by its call id so a repeated callback
    keeps one run. Metadata only: no prompt or response text.

    The client's session id goes in `variables`, like the user's phone number
    on an Agent run, so a session's runs can be found and totalled later.
    """
    metadata = logged["metadata"]
    state = dict(
        # the client's ID: the pre-call hook routes `gpt-4.1-mini` as
        # `openai/gpt-4.1-mini`
        model=(logged.get("model_group") or logged["model"]).split("/", 1)[-1],
        provider_model=answering_model(logged),
        route=metadata.get("user_api_key_request_route"),
        stream=bool(logged.get("stream")),
        api_key_id=metadata["user_api_key_auth_metadata"].get("gooey_api_key_id"),
        user_agent=logged.get("user_agent"),
        prompt_tokens=logged.get("prompt_tokens", 0),
        completion_tokens=logged.get("completion_tokens", 0),
        total_tokens=logged.get("total_tokens", 0),
        cost_usd=cost_usd,
        call_id=call_id,
    )
    if session_id:
        state["variables"] = {"session_id": session_id}
    return SavedRun.objects.get_or_create(
        run_id=call_id,
        defaults=dict(
            workflow=Workflow.MODEL_API,
            uid=user.uid,
            workspace=workspace,
            surface=SavedRun.Surface.api,
            run_time=datetime.timedelta(
                seconds=logged["endTime"] - logged["startTime"]
            ),
            price=-transaction.amount,
            transaction=transaction,
            state=state,
        ),
    )[0]


def answering_model(logged: dict) -> str:
    """
    The model named in the response, else the one the Proxy routed to,
    without its provider prefix.
    """
    response = logged.get("response")
    if isinstance(response, dict) and response.get("model"):
        return response["model"]
    return logged["model"].split("/", 1)[-1]


def client_session_id(kwargs: dict) -> str | None:
    """
    The session id the client sent (`x-session-id` and similar headers, or
    `metadata.session_id`), as the Proxy put it in the request metadata. Not
    `litellm_session_id`: that falls back to the W3C trace id, which clients
    like OpenCode reuse across sessions.
    """
    litellm_params = kwargs.get("litellm_params") or {}
    for key in ("metadata", "litellm_metadata"):
        metadata = litellm_params.get(key) or {}
        session_id = metadata.get("session_id")
        if isinstance(session_id, str) and SESSION_ID_PATTERN.fullmatch(session_id):
            return session_id
    return None


def billing_url() -> str:
    return f"{settings.APP_BASE_URL.rstrip('/')}/account/billing/"


def proxy_error(status_code: int, type_: str, message: str) -> ProxyException:
    return ProxyException(message=message, type=type_, param=None, code=status_code)


gooey_model_api = GooeyBilling()
