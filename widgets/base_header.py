from __future__ import annotations

import html
import typing
import gooey_gui as gui

from bots.models import Platform, PublishedRun, SavedRun, Workflow
from daras_ai.image_input import truncate_text_words
from daras_ai_v2 import icons
from daras_ai_v2.fastapi_tricks import get_app_route_url
from gooey_gui.types.recipe_top_bar_props import TopBarAuthor
from widgets.saved_workflow import render_pill_with_link
from widgets.author import render_author_as_breadcrumb
from widgets.workflow_search import SearchFilters


if typing.TYPE_CHECKING:
    from app_users.models import AppUser
    from bots.models import WorkflowMetadata
    from daras_ai_v2.breadcrumbs import TitleBreadCrumbs
    from workspaces.models import Workspace


def render_header_title(tb: "TitleBreadCrumbs"):
    with (
        gui.styled("""
        & h1 { margin: 0 }
        @media (max-width: 768px) { & h1 { font-size: 1.5rem; line-height: 1.2 } }
        """),
        gui.div(className="container-margin-reset my-auto"),
    ):
        gui.write("# " + tb.title_with_prefix_url())


def render_help_button(meta: "WorkflowMetadata"):
    if not meta.help_url:
        return

    with (
        gui.link(to=meta.help_url, target="_blank"),
        gui.tag(
            "button",
            type="button",
            className="btn btn-theme btn-tertiary m-0",
        ),
    ):
        gui.html(
            f'{icons.help_guide} <span class="text-muted d-none d-lg-inline">Help Guide</span>'
        )


def render_breadcrumbs_with_author(
    breadcrumbs: TitleBreadCrumbs,
    *,
    pr: PublishedRun,
    sr: SavedRun,
    user: AppUser | None = None,
    current_user: AppUser | None = None,
    current_workspace: Workspace | None = None,
):
    from routers.root import explore_page

    if parts := get_run_author_parts(sr, pr, current_user=current_user):
        with gui.div(className="text-muted container-margin-reset"):
            for part in parts:
                with gui.link(to=part.href) if part.href else gui.dummy():
                    gui.html(html.escape(part.label))
        return

    with gui.div(
        className="d-flex flex-wrap align-items-center container-margin-reset"
    ):
        if breadcrumbs.root_title:
            with gui.breadcrumbs(className="container-margin-reset me-2"):
                gui.breadcrumb_item(
                    breadcrumbs.root_title.title,
                    link_to=breadcrumbs.root_title.url,
                    className="text-muted",
                )

        is_root_example = pr.is_root() and pr.saved_run_id == sr.id
        if not is_root_example:
            with gui.div(className="d-flex align-items-center"):
                gui.write("by", className="me-2 d-none d-md-block text-muted")
                render_author_as_breadcrumb(
                    user=user, pr=pr, sr=sr, current_workspace=current_workspace
                )

        if pr.saved_run_id != sr.id:
            return

        for tag in pr.tags.all():
            query_params = SearchFilters(tag=tag.name).get_query_params()
            render_pill_with_link(
                tag.render(),
                link_to=get_app_route_url(explore_page, query_params=query_params),
                className="ms-2 border",
            )


def get_run_author_parts(
    sr: SavedRun, pr: PublishedRun, *, current_user: AppUser | None = None
) -> list[TopBarAuthor] | None:
    if not sr.pk or pr.saved_run_id == sr.pk:
        return None

    user = sr.created_by
    runner = user.full_name() if user else "Deleted User"
    handle = user.get_handle() if user else None
    runner_href = handle.get_app_url() if handle else None
    if not runner_href and user and current_user and user.uid == current_user.uid:
        from routers.root import explore_page
        from widgets.workflow_search import get_filter_value_from_workspace

        workspace, _ = user.get_or_create_personal_workspace()
        runner_href = get_app_route_url(
            explore_page,
            query_params=SearchFilters(
                workspace=get_filter_value_from_workspace(workspace)
            ).get_query_params(),
        )
    metadata = sr.get_workflow_metadata()
    if sr.workflow != Workflow.VIDEO_BOTS:
        workspace = f" ({sr.workspace.display_name()})" if sr.workspace else ""
        return [
            TopBarAuthor(label=runner, href=runner_href),
            TopBarAuthor(label=f"{workspace} ran "),
            TopBarAuthor(
                label=f"{metadata.emoji} {metadata.short_title}",
                href=Workflow(sr.workflow).page_cls.app_url(),
            ),
        ]

    verb = "ran"
    if sr.surface == SavedRun.Surface.deployment and sr.platform is not None:
        from widgets.workflow_cards import sender_from_run

        sender = sender_from_run(sr)
        runner = sender.label or "Unknown sender"
        runner_href = None
        platform = Platform(sr.platform)
        verb = {
            Platform.WHATSAPP: "WhatsApp’d",
            Platform.SLACK: "Slacked",
        }.get(platform, f"via {platform.get_title()}")
        if platform == Platform.TWILIO:
            convo = sr.message_thread and sr.message_thread.bot_conversation
            verb = "Called" if convo and convo.twilio_call_sid else "via SMS"

    parts = [
        TopBarAuthor(label=runner, href=runner_href),
        TopBarAuthor(label=f" {verb} "),
        TopBarAuthor(label=pr.title or metadata.short_title, href=pr.get_app_url()),
    ]
    prompt = sr.state.get("input_prompt") or sr.state.get("raw_input_text")
    if prompt:
        parts.append(
            TopBarAuthor(
                label=": " + truncate_text_words(" ".join(prompt.split()), maxlen=130)
            )
        )
    return parts
