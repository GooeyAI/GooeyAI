from __future__ import annotations

import typing
from typing import Any

import fastapi
import pydantic
from django.db.models import F
from furl import furl

import gooey_gui as gui
from app_users.models import AppUser
from bots.models import (
    MAX_BUILDER_PROMPTS,
    BotIntegration,
    Conversation,
    PublishedRun,
    SavedRun,
)
from bots.models.workflow import Workflow, WorkflowAccessLevel
from daras_ai_v2 import exceptions, settings
from daras_ai_v2.fastapi_tricks import fastapi_login_required
from daras_ai_v2.web_widget_embed import (
    build_chat_widget_input_request_body,
    get_chat_widget_messages,
    load_chat_widget_lib,
)
from routers.custom_api_router import CustomAPIRouter
from widgets.errors import get_insufficient_credits_rerun_workspace
from workspaces.models import Workspace
from workspaces.widgets import get_current_workspace, set_current_workspace

if typing.TYPE_CHECKING:
    from daras_ai_v2.base import BasePage

DEFAULT_GOOEY_BUILDER_PHOTO_URL = "https://storage.googleapis.com/dara-c1b52.appspot.com/daras_ai/media/63bdb560-b891-11f0-b9bc-02420a00014a/generate-ai-abstract-symbol-artificial-intelligence-colorful-stars-icon-vector%201.jpg"
GOOEY_BUILDER_EVENT_KEY = "builder-sidebar"
# Whether the panel is open is the user's to say, so this names nothing about the page. Keyed
# on the workspace it closed itself whenever that changed - which saving a workflow does.
GOOEY_BUILDER_STORAGE_KEY = "gooey:builder-open"


def render_gooey_builder(
    *,
    event_key: str,
    request: fastapi.Request,
    page: BasePage,
):
    # a logged-out visitor may have no user yet, and so no workspace
    current_workspace = None
    if request.user:
        current_workspace = page.current_workspace
    if not can_launch_gooey_builder(request, current_workspace):
        return

    builder_sr = page.current_sr.parent_builder_saved_run
    handle_gooey_builder_redirect(builder_sr)
    workflow_state = get_builder_workflow_state(page)
    if builder_thread_is_empty(page):
        builder_run_url = None
        messages = []
    else:
        builder_run_url = builder_sr.get_app_url()
        messages = get_chat_widget_messages(
            builder_sr.to_dict(), web_url=builder_run_url
        )
        if builder_sr.error_type == exceptions.InsufficientCredits.__name__:
            render_gooey_builder_insufficient_credits(
                event_key=event_key,
                request=request,
                builder_sr=builder_sr,
                current_workspace=current_workspace,
            )
            if messages and messages[-1].get("web_url") == builder_run_url:
                messages.pop()

    pr = page.current_pr
    render_gooey_builder_embed(
        # forwarded so the embed can tell a v2 page from a v1 one - without it every caller
        # of this function looks like v1 and gets the widget's own header back
        page=page,
        event_key=event_key,
        builder_run_url=builder_run_url,
        messages=messages,
        workflow_state=workflow_state,
        prompts=(pr and pr.builder_prompts or [])[:MAX_BUILDER_PROMPTS],
    )


def render_standalone_gooey_builder(
    *,
    event_key: str,
    request: fastapi.Request,
    builder_sr: SavedRun,
    page: BasePage | None = None,
):
    """Render only the gooey builder chat for a builder prompt run, without any
    associated workflow page."""
    if not can_launch_gooey_builder(request, None):
        return

    handle_gooey_builder_redirect(builder_sr)
    builder_run_url = builder_sr.get_app_url()
    messages = get_chat_widget_messages(builder_sr.to_dict(), web_url=builder_run_url)
    if builder_sr.error_type == exceptions.InsufficientCredits.__name__:
        render_gooey_builder_insufficient_credits(
            event_key=event_key,
            request=request,
            builder_sr=builder_sr,
            current_workspace=get_current_workspace(request.user, request.session),
        )
        if messages and messages[-1].get("web_url") == builder_run_url:
            messages.pop()

    if builder_sr.run_status:
        # subscribe to the builder run so the page re-renders while it's
        # running and picks up the redirect_url set by the builder's
        # workflow tools as soon as it lands
        channel = Workflow(builder_sr.workflow).page_cls.realtime_channel_name(
            builder_sr.run_id, builder_sr.uid
        )
        gui.realtime_pull([channel])

    render_gooey_builder_embed(
        page=page or None,
        event_key=event_key,
        builder_run_url=builder_run_url,
        messages=messages,
        workflow_state={},
        builder_only=True,
    )


def render_gooey_builder_insufficient_credits(
    *,
    event_key: str,
    request: fastapi.Request,
    builder_sr: SavedRun,
    current_workspace: Workspace | None,
) -> None:
    error_params = dict(builder_sr.error_params or {})
    error_params.update(
        request=request,
        sr=builder_sr,
        current_workspace=current_workspace,
        rerun_event=f"{event_key}:rerun",
    )
    with gui.div(className="gooey-builder-insufficient-credits"):
        exceptions.InsufficientCredits.render(error_params)


def render_gooey_builder_embed(
    *,
    event_key: str,
    builder_run_url: str | None,
    messages: list,
    workflow_state: dict,
    builder_only: bool = False,
    page: BasePage | None = None,
    prompts: list[str] | None = None,
):
    if not settings.GOOEY_BUILDER_INTEGRATION_ID:
        return
    bi = BotIntegration.objects.select_related("published_run").get(
        id=settings.GOOEY_BUILDER_INTEGRATION_ID
    )
    config = bi.get_web_widget_config(
        hostname="gooey.ai", target="#gooey-builder-embed"
    )

    config["integration_id"] = "magic"
    config["mode"] = "inline"
    config["showRunLink"] = True
    config["showRunTime"] = True
    config["showToolCalls"] = True
    config["enableSourcePreview"] = False
    # conversations live in the navigation sidebar, not the builder widget
    config["enableConversations"] = False
    config["theme"] = "builder"

    # imported here rather than at module level: routers.root imports this module
    from routers.root import _is_layout_v2_page

    # v2 only: its panel supplies its own chrome, and below the sidebar breakpoint its own
    # floating close. v1 has neither and still needs the widget's header to close at all.
    if _is_layout_v2_page(page):
        config["showHeader"] = False

    branding = config.setdefault("branding", {})
    branding["showPoweredByGooey"] = False
    branding["inputPlaceholderText"] = "Ask Gooey"
    if prompts:
        # Shown in the widget's own starter slot, replacing the builder bot's defaults.
        branding["conversationStarters"] = prompts

    load_chat_widget_lib()
    gui.component(
        "GooeyBuilderInlineEmbed",
        config=config,
        event_key=event_key,
        messages=messages,
        builder_run_url=builder_run_url or bi.published_run.get_app_url(),
        workflow_state=workflow_state,
        builder_only=builder_only,
    )


GOOEY_BUILDER_TITLE = "Ask Gooey"


def builder_thread_is_empty(page: BasePage) -> bool:
    """True when the Builder panel has no conversation to show - a workflow that was never
    built through it, or a thread the user has just reset.

    The one definition of "empty", so the chrome around the widget and the messages handed to
    it can never disagree about which state the panel is in.
    """
    if gui.session_state.get("builderOnNewConversation"):
        return True
    return not page.current_sr.parent_builder_saved_run


def get_builder_workflow_state(page: BasePage) -> dict:
    """The page's current (possibly unsaved) inputs, which the builder applies to its
    clone of the workflow."""
    return {
        field_name: gui.session_state[field_name]
        for field_name in page.RequestModel.model_fields
        if field_name in gui.session_state
    }


def get_gooey_builder_integration() -> BotIntegration | None:
    """The builder's deployment, or None when it is unconfigured or missing.

    The one place that lookup happens, so every surface showing the builder - the nav rail's
    button, the panel's title - agrees on whether it exists at all.
    """
    if not settings.GOOEY_BUILDER_INTEGRATION_ID:
        return None
    try:
        return BotIntegration.objects.get(id=settings.GOOEY_BUILDER_INTEGRATION_ID)
    except BotIntegration.DoesNotExist:
        return None


def get_gooey_builder_photo_url(bi: BotIntegration | None = None) -> str:
    """The builder's avatar, from its deployment's branding.

    Falls back to the packaged image, so a missing, unconfigured or blank-branded
    integration costs a default rather than a broken <img>. Pass `bi` when the caller has
    already fetched it, to save the query.
    """
    if bi is None:
        bi = get_gooey_builder_integration()
    if bi is None:
        return DEFAULT_GOOEY_BUILDER_PHOTO_URL
    return (
        bi.get_web_widget_branding().get("photoUrl") or DEFAULT_GOOEY_BUILDER_PHOTO_URL
    )


def handle_gooey_builder_redirect(builder_sr: SavedRun | None):
    """Redirect to the child workflow whenever the gooey builder has updated it."""
    redirect_url = builder_sr and builder_sr.redirect_url
    if not redirect_url:
        return
    builder_sr.redirect_url = ""
    builder_sr.save(update_fields=["redirect_url"])
    raise gui.RedirectException(redirect_url)


def can_launch_gooey_builder(
    request: fastapi.Request, current_workspace: Workspace | None
) -> bool:
    return bool(settings.GOOEY_BUILDER_INTEGRATION_ID)
    # return False
    # if not request.user or request.user.is_anonymous:
    #     return False
    # return True
    # if request.user.is_admin():
    #     return True
    # return current_workspace and current_workspace.enable_bot_builder


router = CustomAPIRouter()


class GooeyBuilderSendMessage(pydantic.BaseModel):
    workflow_url: str | None = None
    builder_run_url: str | None = None
    input_data: dict | None = None
    workflow_state: dict = {}


@router.post("/__/gooey-builder/send-message")
def gooey_builder_send_message(request: fastapi.Request, body: GooeyBuilderSendMessage):
    from daras_ai_v2.base import SUBMIT_AFTER_LOGIN_Q
    from functions.gooey_builder_tools import insert_gooey_builder_variables
    from routers.api import create_new_run

    # inline import to avoid a circular dependency with routers.ask_gooey_new
    from routers.ask_gooey_new import get_gooey_builder_run_url
    from routers.firebase_auth import init_firebase_anonymous_user

    # the runs below are made as this user, so a logged-out visitor gets an anonymous one
    if not request.user:
        init_firebase_anonymous_user(request)

    if body.builder_run_url and can_continue_builder_chat(request.user, body):
        builder_sr, builder_pr = url_to_authorized_runs(
            request.user, body.builder_run_url
        )
    else:
        builder_pr = get_default_builder_pr()
        builder_sr = builder_pr.saved_run

    workspace = get_current_workspace(request.user, request.session)
    rerun_workspace = None
    if builder_sr.error_type == exceptions.InsufficientCredits.__name__:
        # Builder retries bypass the shared credit error handler.
        rerun_workspace = get_insufficient_credits_rerun_workspace(
            current_user=request.user,
            sr=builder_sr,
            current_workspace=workspace,
        )
        if rerun_workspace:
            workspace = rerun_workspace
            set_current_workspace(request.session, workspace.id)
    if body.workflow_url:
        # a retry billed elsewhere keeps that choice, and edits a draft copy there
        if not rerun_workspace:
            workspace = get_website_editor_workspace(
                request.user, workspace, body.workflow_url
            )
        workflow_sr = clone_builder_workflow(
            request.user, workspace, body.workflow_url, body.workflow_state
        )
        workflow_url = workflow_sr.get_app_url()
    else:
        # no workflow attached - user is chatting with just the builder
        workflow_sr = None
        workflow_url = ""

    input_data = body.input_data or builder_sr.state
    if input_data.get("edit_run_url"):
        url_to_authorized_runs(request.user, input_data["edit_run_url"])
    request_body, message_thread = build_chat_widget_input_request_body(
        builder_sr, builder_sr.state, input_data
    )
    insert_gooey_builder_variables(request_body, workflow_url)
    if workflow_sr:
        insert_website_files_variable(request_body, workflow_sr)
    # an edit re-asks an earlier turn, so it isn't a reply to builder_sr's answer
    if not input_data.get("edit_run_url"):
        insert_collect_feedback_variable(request_body, request.user, builder_sr)

    if request.user.is_anonymous:
        # like a logged-out workflow run: saved without running, to run after login
        builder_prompt_sr = create_new_run(
            page_cls=Workflow(builder_pr.workflow).page_cls,
            query_params=dict(example_id=builder_pr.published_run_id),
            current_user=request.user,
            workspace=workspace,
            request_body=request_body,
            surface=SavedRun.Surface.builder_prompt,
            message_thread=message_thread,
            run_status=None,
        )[1]
    else:
        builder_prompt_sr = builder_pr.submit_api_call(
            current_user=request.user,
            workspace=workspace,
            request_body=request_body,
            surface=SavedRun.Surface.builder_prompt,
            message_thread=message_thread,
        )[1]
    if workflow_sr:
        workflow_sr.parent_builder_saved_run = builder_prompt_sr
        workflow_sr.save(update_fields=["parent_builder_saved_run"])
    if request.user.is_anonymous:
        # with or without a workflow, the standalone builder page sends them through
        # login and back to run it (see gooey_builder_run_route)
        return str(
            furl(
                get_gooey_builder_run_url(builder_prompt_sr),
                query_params={SUBMIT_AFTER_LOGIN_Q: "1"},
            )
        )
    if workflow_sr:
        return workflow_url
    else:
        # no workflow attached - navigate to the standalone builder page,
        # which redirects to the child workflow once the builder creates one
        return get_gooey_builder_run_url(builder_prompt_sr)


def can_continue_builder_chat(user: AppUser, body: GooeyBuilderSendMessage) -> bool:
    """
    Whether the message continues the chat on screen. Someone forking a website from
    outside its workspace may not be allowed to see the chat that built it; they start
    their own instead of failing. Everything else keeps the usual check.
    """
    from daras_ai_v2.workflow_url_input import url_to_runs

    if not body.workflow_url:
        return True
    page_cls, sr, pr = url_to_runs(body.workflow_url)
    if page_cls.workflow != Workflow.WEBSITE:
        return True
    builder_cls, builder_sr, builder_pr = url_to_runs(body.builder_run_url)
    return builder_cls.is_user_authorized_for_run(user, builder_sr, builder_pr)


def get_website_editor_workspace(
    user: AppUser, workspace: Workspace, workflow_url: str
) -> Workspace:
    """
    An editor's message on a website runs in the website's workspace, where its shared
    working copy lives, so the Bash tool can reach it and the run is billed there.
    Everyone else works on a draft copy in their own workspace.
    """
    from daras_ai_v2.workflow_url_input import url_to_runs

    page_cls, sr, pr = url_to_runs(workflow_url)
    if page_cls.workflow != Workflow.WEBSITE or pr.is_root():
        return workspace
    if WorkflowAccessLevel.can_user_edit_published_run(
        workspace=pr.workspace, user=user, pr=pr
    ):
        return pr.workspace
    return workspace


def insert_website_files_variable(request_body: dict, workflow_sr: SavedRun):
    """Tell Ask Gooey where the website's files are, as its Bash tool sees them."""
    from functions.gooey_builder_workflow_tools import (
        WEBSITE_FILES_KEY,
        get_website_files,
    )

    if workflow_sr.workflow != Workflow.WEBSITE:
        return
    site_path = get_website_files(workflow_sr)
    if not site_path:
        return
    request_body["variables"][WEBSITE_FILES_KEY] = site_path
    request_body["variables_schema"][WEBSITE_FILES_KEY] = {"role": "system"}


def insert_collect_feedback_variable(
    request_body: dict, user: AppUser, builder_sr: SavedRun
):
    """
    Enable the collect_feedback tool for this turn, pointed at the answer being replied to -
    so a thumb, sent like any other reply, or a written comment is saved as that answer's
    Feedback. Only for the answer's owner.
    """
    if user.uid != builder_sr.uid:
        return
    # only the bot message of a turn points at its run
    msg = builder_sr.messages.first()
    if not msg:
        return
    request_body["variables"]["conversation_id"] = msg.conversation.api_integration_id()
    request_body["variables_schema"]["conversation_id"] = {"role": "system"}
    request_body["variables"]["collect_feedback"] = dict(
        last_bot_message_id=msg.platform_msg_id
    )
    request_body["variables_schema"]["collect_feedback"] = {"role": "system"}


def save_gooey_builder_msgs(builder_sr: SavedRun, state: dict):
    """
    Record a Builder turn in its thread's conversation on the Builder deployment, so
    feedback and stats work as for any deployment.

    Only VideoBotsPage.run calls this, as the turn's run finishes, and the runs of a thread
    finish one after another - so nothing else is creating the conversation or the messages.
    """
    from daras_ai_v2.bots import save_msg_pair_to_db

    bi = get_gooey_builder_integration()
    if not (bi and builder_sr.message_thread_id):
        return
    # already saved, if the run's task is being redelivered
    if builder_sr.messages.exists():
        return
    thread = builder_sr.message_thread
    if not thread.bot_conversation_id:
        thread.bot_conversation = Conversation.objects.create(
            bot_integration=bi, user=builder_sr.created_by
        )
        thread.save(update_fields=["bot_conversation"])
    save_msg_pair_to_db(
        convo=thread.bot_conversation,
        # what collect_feedback finds the answer by
        bot_msg_id=builder_sr.run_id,
        input_images=state.get("input_images"),
        input_documents=state.get("input_documents"),
        saved_run=builder_sr,
        received_time=builder_sr.created_at,
        user_msg_display_content=state.get("input_prompt") or "",
        user_msg_content=state.get("raw_input_text") or "",
        bot_msg_content=(state.get("raw_output_text") or [""])[0],
        bot_msg_display_content=(state.get("output_text") or [""])[0],
    )


def clone_builder_workflow(
    user: AppUser,
    workspace: Workspace,
    workflow_url: str,
    workflow_state: dict | None = None,
) -> SavedRun:
    """Copy the workflow_url into a new run of the user's, for the caller to link to
    a builder run, so the chat widget can navigate the user to a workflow page that
    knows which builder iteration produced it."""
    workflow_sr, workflow_pr = url_to_authorized_runs(user, workflow_url)
    workflow_sr = workflow_sr.clone(
        parent_pr=workflow_pr,
        uid=user.uid,
        workspace_id=workspace.id,
        surface=SavedRun.Surface.builder_child,
    )
    workflow_state = dict(workflow_state or {})
    if workflow_sr.workflow == Workflow.WEBSITE:
        # the clone picked the working copy; the page on screen may show another folder
        workflow_state.pop("site_dir", None)
    workflow_sr.state.update(workflow_state)
    workflow_sr.save()
    return workflow_sr


def url_to_authorized_runs(user: AppUser, url: str) -> tuple[SavedRun, PublishedRun]:
    """Resolve a run url, 404ing unless the user could view both the run and the
    published run it would be submitted under."""
    from daras_ai_v2.workflow_url_input import url_to_runs

    page_cls, sr, pr = url_to_runs(url)
    if not page_cls.is_user_authorized_for_run(user, sr, pr):
        raise fastapi.HTTPException(status_code=404)
    return sr, pr


def get_default_builder_pr() -> PublishedRun:
    try:
        bi = BotIntegration.objects.get(id=settings.GOOEY_BUILDER_INTEGRATION_ID)
    except BotIntegration.DoesNotExist:
        raise fastapi.HTTPException(
            status_code=404,
            detail="gooey builder deployment not found",
        )
    return bi.published_run


class FetchConversations(pydantic.BaseModel):
    run_url: str
    limit: int = 50


@router.post(
    "/__/gooey-builder/fetch-conversations", dependencies=[fastapi_login_required]
)
def fetch_builder_conversations(
    request: fastapi.Request, body: FetchConversations
) -> list[dict]:
    qs = (
        SavedRun.objects.filter(
            uid=request.user.uid,
            workspace=get_current_workspace(request.user, request.session),
            surface=SavedRun.Surface.builder_child,
            # group by thread: keep only the run whose builder prompt is the
            # latest run in its thread
            parent_builder_saved_run__thread_as_last_run__isnull=False,
        )
        .annotate(title=F("parent_builder_saved_run__thread_as_last_run__title"))
        .only("workflow", "run_id", "uid", "updated_at")
        .order_by("-updated_at")[: body.limit]
    )
    return export_chat_qs(qs)


@router.post("/__/agent/fetch-conversations", dependencies=[fastapi_login_required])
def fetch_chat_conversations(
    request: fastapi.Request, body: FetchConversations
) -> list[dict]:
    from daras_ai_v2.workflow_url_input import url_to_runs

    try:
        pr = url_to_runs(body.run_url)[2]
    except (AssertionError, KeyError):
        return []
    if not pr:
        return []
    qs = (
        SavedRun.objects.filter(
            workflow=Workflow.VIDEO_BOTS,
            workspace=get_current_workspace(request.user, request.session),
            parent_version__published_run=pr,
            # group by thread: keep only the latest run in each thread
            thread_as_last_run__isnull=False,
        )
        .annotate(title=F("thread_as_last_run__title"))
        .only("workflow", "run_id", "uid", "updated_at")
        .order_by("-updated_at")[: body.limit]
    )
    return export_chat_qs(qs)


def export_chat_qs(qs) -> list[dict[str, Any]]:
    return [
        dict(
            title=sr.title or "",
            timestamp=sr.updated_at.isoformat(),
            url=sr.get_app_url(),
        )
        for sr in qs
    ]
