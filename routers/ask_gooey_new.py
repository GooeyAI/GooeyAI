import fastapi
from django.utils.text import slugify
from furl import furl
from starlette.requests import Request

import gooey_gui as gui
from bots.models import SavedRun
from daras_ai.image_input import truncate_text_words
from daras_ai_v2 import settings
from daras_ai_v2.base import SUBMIT_AFTER_LOGIN_Q
from daras_ai_v2.fastapi_tricks import get_route_path
from daras_ai_v2.gooey_builder import (
    GooeyBuilderSendMessage,
    can_launch_gooey_builder,
    get_ai_model_options,
    get_gooey_builder_integration,
    gooey_builder_send_message,
    render_standalone_gooey_builder,
)
from daras_ai_v2.meta_content import raw_build_meta_tags
from functions.gooey_builder_workflow_tools import WORKFLOW_URL_KEY
from gooey_gui.types.ask_gooey_new_props import AskGooeyNewProps
from routers.base_auth import get_login_url
from routers.custom_api_router import CustomAPIRouter
from routers.root import get_og_url_path, sidebar_page_wrapper
from workspaces.models import Workspace

META_TITLE = "Ask Gooey: Ideas to Agents"
META_DESCRIPTION = "Build a Gooey.AI agent for impact in 1500+ languages with the best sovereign and private models for education, agriculture or health."

app = CustomAPIRouter()


@gui.route(app, "/new/")
def ask_gooey_new_page(request: Request):
    with sidebar_page_wrapper(request, full_width_content=True):
        render_ask_gooey_new(
            request=request,
            workspace=None,
            initial_text=request.query_params.get("text", ""),
        )

    return {
        "meta": build_meta_tags(url=get_og_url_path(request)),
    }


@gui.route(app, "/new/{title}-{run_id}/")
def gooey_builder_run_route(request: Request, title: str, run_id: str):
    """Renders only the gooey builder chat for a builder prompt run, without
    the associated workflow. Redirects to the child workflow whenever the
    builder updates it."""
    if not request.user or request.user.is_anonymous:
        raise gui.RedirectException(get_login_url(request))

    try:
        builder_sr = SavedRun.objects.get(
            run_id=run_id, surface=SavedRun.Surface.builder_prompt
        )
    except SavedRun.DoesNotExist:
        raise fastapi.HTTPException(status_code=404)
    # the run_id is a capability: any signed-in holder may read it, and sending forks it

    # a prompt sent while logged out was saved without running: resend it now, as the
    # signed-in user, with the workflow it was editing
    if request.query_params.get(SUBMIT_AFTER_LOGIN_Q):
        variables = builder_sr.state.get("variables") or {}
        run_url = gooey_builder_send_message(
            request,
            GooeyBuilderSendMessage(
                builder_run_url=builder_sr.get_app_url(),
                workflow_url=variables.get(WORKFLOW_URL_KEY),
            ),
        )
        raise gui.RedirectException(run_url)

    # the builder embed sets this flag on "new conversation"; the standalone
    # page is tied to one builder run, so start fresh from the hero page
    if gui.session_state.pop("builderOnNewConversation", None):
        raise gui.RedirectException(get_route_path(ask_gooey_new_page))

    # fill what the shell leaves below the mobile top bar, so only the chat scrolls
    with (
        sidebar_page_wrapper(request, fill_viewport=True),
        gui.div(
            className="w-100 d-flex flex-column flex-grow-1",
            style={"minHeight": 0},
        ),
    ):
        render_standalone_gooey_builder(
            event_key="gooey-builder",
            request=request,
            builder_sr=builder_sr,
        )

    return {
        "meta": build_meta_tags(url=get_og_url_path(request)),
    }


def get_gooey_builder_run_url(builder_sr: SavedRun) -> str:
    slug = (
        slugify(
            truncate_text_words(builder_sr.state.get("input_prompt") or "", maxlen=40)
        )
        or "untitled"
    )
    return str(
        furl(settings.APP_BASE_URL)
        / get_route_path(
            gooey_builder_run_route, dict(title=slug, run_id=builder_sr.run_id)
        )
    )


def build_meta_tags(url: str):
    return raw_build_meta_tags(
        url=url,
        title=META_TITLE,
        description=META_DESCRIPTION,
    )


def render_ask_gooey_new(
    request: fastapi.Request,
    workspace: Workspace | None,
    title: str = "What will you build today?",
    highlight: str = "",
    placeholder: str = "Build an agent for farmers in Kenya",
    initial_text: str = "",
):
    """Centered "What can I help with?" hero prompt for /explore.

    On submit it starts a builder-only conversation (no workflow attached) and
    the React component navigates the user to the standalone builder page at
    ``/new/<title>-<run_id>/``. ``initial_text`` pre-fills the prompt box,
    e.g. from ``/new/?text=...``.
    """
    if not can_launch_gooey_builder(request, workspace):
        return
    bi = get_gooey_builder_integration()
    ai_models = get_ai_model_options(bi)
    model_ids = [option.id for option in ai_models]
    selected_model = None
    if model_ids:
        # the agent's own model leads, if it's on offer
        pr = bi.published_run
        selected_model = pr and pr.saved_run.state.get("selected_model")
        if selected_model not in model_ids:
            selected_model = model_ids[0]
    gui.model_component(
        AskGooeyNewProps(
            title=title,
            highlight=highlight,
            placeholder=placeholder,
            initialText=initial_text,
            ai_models=ai_models,
            selected_model=selected_model,
        )
    )
