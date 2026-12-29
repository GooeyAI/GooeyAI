import html
import re

import fastapi
import pydantic
from django.contrib.humanize.templatetags.humanize import naturaltime
from django.db.models import Q
from django.utils.text import slugify
from furl import furl
from starlette.requests import Request

import gooey_gui as gui
from app_users.models import AppUser
from bots.models import SavedRun, Workflow
from daras_ai.image_input import truncate_text_words
from daras_ai_v2 import exceptions, icons, settings
from daras_ai_v2.base_v2 import BasePage
from daras_ai_v2.copy_to_clipboard_button_widget import copy_to_clipboard_button
from daras_ai_v2.web_widget_embed import get_chat_widget_messages
from daras_ai_v2.fastapi_tricks import get_route_path
from daras_ai_v2.gooey_builder import (
    GOOEY_BUILDER_EVENT_KEY,
    GOOEY_BUILDER_STORAGE_KEY,
    can_launch_gooey_builder,
    get_gooey_builder_photo_url,
    handle_gooey_builder_redirect,
    render_gooey_builder_embed,
    render_gooey_builder_insufficient_credits,
)
from daras_ai_v2.meta_content import raw_build_meta_tags
from files.artifact_files import (
    FRAME_ALLOW,
    FRAME_SANDBOX,
    copy_dir,
    delete_dir,
    list_artifact_files,
    read_index_html,
)
from bots.models.workflow import WorkflowAccessLevel
from files.models import Artifact
from widgets.workflow_share import render_workspace_with_invite_button
from gooey_gui.types.artifact_props import (
    ArtifactCard,
    ArtifactGridProps,
    ArtifactPageProps,
)
from gooey_gui.types.recipe_top_bar_props import (
    CopyShare,
    ManageShare,
    MenuIntent,
    RecipeSubmitIntent,
    RecipeTopBarProps,
    ShareIntent,
    SubmitTarget,
    TopBarAuthor,
    TopBarMenuItem,
)
from gooey_gui.types.recipe_workspace_props import (
    PageShellConfig,
    SingleLayout,
    SurfaceId,
    WorkspaceView,
)
from routers.base_auth import get_login_url
from routers.custom_api_router import CustomAPIRouter
from routers.root import get_og_url_path, sidebar_page_wrapper
from widgets.sidebar import sidebar_layout
from workspaces.models import Workspace
from workspaces.widgets import get_current_workspace

app = CustomAPIRouter()

# New starts in Ask Gooey with this in the prompt box, for the person to finish
NEW_ARTIFACT_PROMPT = "Create a website that "
# grid thumbnails embed the page; bigger pages get a placeholder
MAX_THUMBNAIL_HTML_BYTES = 300_000
# where the top bar posts its Share and title-menu picks
INTENT_KEY = "artifact-intent"
MENU_RENAME = "rename"
# a workflow's keys, which the mobile menu picks its rows by
MENU_DUPLICATE = BasePage.MENU_DUPLICATE
MENU_DELETE = BasePage.MENU_DELETE
ARTIFACT_PATH_RE = re.compile(r"^/artifacts/[^/]+-([a-z0-9]+)/?$")
# Artifact.sandbox_path
ARTIFACT_FOLDER_RE = re.compile(r"^\.artifacts/([a-z0-9]+)/$")


@gui.route(app, "/artifacts/")
def artifacts_route(request: Request):
    if not request.user or request.user.is_anonymous:
        raise gui.RedirectException(get_login_url(request))
    with sidebar_page_wrapper(request) as workspace:
        render_artifact_grid(request, workspace)
    return dict(
        meta=raw_build_meta_tags(
            url=get_og_url_path(request),
            title="Artifacts • Gooey.AI",
            robots="noindex,nofollow",
        )
    )


@gui.route(app, "/artifacts/{title}-{artifact_id}/")
def artifact_route(request: Request, title: str, artifact_id: str):
    artifact = (
        Artifact.objects.select_related("workspace", "created_by", "builder_saved_run")
        .filter(artifact_id=artifact_id)
        .first()
    )
    if not (artifact and artifact.can_view(request.user)):
        if artifact and (not request.user or request.user.is_anonymous):
            raise gui.RedirectException(get_login_url(request))
        raise fastapi.HTTPException(status_code=404)
    if title != get_artifact_slug(artifact):
        raise gui.RedirectException(get_artifact_url(artifact))

    can_edit = artifact.can_edit(request.user)
    hosts_builder = can_edit and can_launch_gooey_builder(request, None)
    with sidebar_page_wrapper(request, fill_viewport=True, hosts_builder=hosts_builder):
        render_artifact_page(request, artifact, can_edit, hosts_builder)
    return dict(
        meta=raw_build_meta_tags(
            url=get_og_url_path(request),
            title=f"{artifact.title or 'Untitled'} • Gooey.AI",
            robots=(
                None
                if artifact.public_access == WorkflowAccessLevel.FIND_AND_VIEW
                else "noindex,nofollow"
            ),
        )
    )


def render_artifact_grid(request: Request, workspace: Workspace):
    """The workspace's artifacts the person may see, latest edit first."""
    from routers.ask_gooey_new import ask_gooey_new_page

    user = request.user
    search = request.query_params.get("q", "").strip()
    # members find the ones that aren't Private, as on Saved for workflows
    artifacts = Artifact.objects.filter(workspace=workspace).filter(
        ~Q(workspace_access=WorkflowAccessLevel.VIEW_ONLY) | Q(created_by=user)
    )
    if search:
        artifacts = artifacts.filter(title__icontains=search)
    artifacts = artifacts.select_related("created_by").order_by("-updated_at")

    gui.model_component(
        ArtifactGridProps(
            subtitle=f"What people in {workspace.display_name(user)} have made",
            new_href=furl(
                get_route_path(ask_gooey_new_page),
                query_params=dict(text=NEW_ARTIFACT_PROMPT),
            ).url,
            search_value=search,
            cards=[build_artifact_card(user, artifact) for artifact in artifacts],
            empty_message=(
                f"No artifacts match “{search}”."
                if search
                else "Nothing yet. Ask Gooey to make a website."
            ),
        )
    )


def build_artifact_card(user: AppUser, artifact: Artifact) -> ArtifactCard:
    srcdoc, _ = read_index_html(artifact.folder)
    if srcdoc and len(srcdoc) > MAX_THUMBNAIL_HTML_BYTES:
        srcdoc = None
    author = get_author_name(artifact)
    is_someone_else = artifact.created_by_id and artifact.created_by_id != user.id
    return ArtifactCard(
        title=artifact.title or "Untitled",
        href=get_artifact_url(artifact),
        thumbnail_srcdoc=srcdoc,
        meta=f"Edited {naturaltime(artifact.updated_at)}",
        author_name=author,
        author_initial=author[:1].upper() if is_someone_else else None,
    )


def render_artifact_page(
    request: Request, artifact: Artifact, can_edit: bool, hosts_builder: bool
):
    """The top bar, Ask Gooey beside the page for editors, and the page itself."""

    # filled last, as on a workflow page, but first in the DOM
    top_bar = gui.div(
        className="v2-topbar-container flex-shrink-0 w-100 px-2 px-lg-4 py-2"
    )
    with gui.div(
        className="v2-app-shell d-flex flex-column flex-grow-1 w-100",
        style=dict(minHeight=0),
    ):
        if hosts_builder:
            builder_pane, body_pane = sidebar_layout(
                key=GOOEY_BUILDER_EVENT_KEY,
                session=request.session,
                client_only=True,
                storage_key=GOOEY_BUILDER_STORAGE_KEY,
            )
        else:
            builder_pane, body_pane = None, gui.dummy()

    with (
        body_pane,
        gui.div(
            className="v2-workspace-body d-flex flex-column h-100 w-100 pt-2 pt-lg-0 pb-lg-2",
            style=dict(minHeight=0),
        ),
    ):
        srcdoc, src = read_index_html(artifact.folder)
        gui.model_component(
            ArtifactPageProps(
                title=artifact.title or "Untitled",
                srcdoc=srcdoc,
                src=src,
                sandbox=FRAME_SANDBOX,
                allow=FRAME_ALLOW,
                files=list_artifact_files(artifact.folder),
                empty_message=(
                    "No index.html yet. Ask Gooey to make one."
                    if can_edit
                    else "Nothing here yet."
                ),
            )
        )

    if builder_pane is not None:
        with builder_pane:
            render_artifact_builder(request, artifact)

    with top_bar:
        render_artifact_top_bar(request, artifact, can_edit, hosts_builder)

    handle_artifact_actions(request, artifact, can_edit)


def render_artifact_builder(request: Request, artifact: Artifact):
    """Ask Gooey, continuing the artifact's chat. A message is sent with the page's url,
    which is how the server knows which artifact it edits."""
    builder_sr = artifact.builder_saved_run
    if gui.session_state.get("builderOnNewConversation"):
        builder_sr = None
    handle_gooey_builder_redirect(builder_sr)

    builder_run_url = None
    messages = []
    if builder_sr:
        builder_run_url = builder_sr.get_app_url()
        messages = get_chat_widget_messages(
            builder_sr.to_dict(), web_url=builder_run_url
        )
        if builder_sr.error_type == exceptions.InsufficientCredits.__name__:
            render_gooey_builder_insufficient_credits(
                event_key=GOOEY_BUILDER_EVENT_KEY,
                request=request,
                builder_sr=builder_sr,
                current_workspace=artifact.workspace,
            )
        if builder_sr.run_status:
            # the page shows the new files as soon as the turn that wrote them finishes
            channel = Workflow(builder_sr.workflow).page_cls.realtime_channel_name(
                builder_sr.run_id, builder_sr.uid
            )
            gui.realtime_pull([channel])

    render_gooey_builder_embed(
        event_key=GOOEY_BUILDER_EVENT_KEY,
        builder_run_url=builder_run_url,
        messages=messages,
        workflow_state={},
    )


def render_artifact_top_bar(
    request: Request, artifact: Artifact, can_edit: bool, hosts_builder: bool
):
    url = get_artifact_url(artifact)
    layout = SingleLayout(surface=SurfaceId.preview)
    can_manage = artifact.can_manage(request.user)
    menu_items = []
    if can_edit:
        menu_items.append(menu_item(MENU_RENAME, "Rename", icons.edit))
    if request.user and not request.user.is_anonymous:
        menu_items.append(menu_item(MENU_DUPLICATE, "Duplicate", icons.fork))
    if can_manage:
        menu_items.append(menu_item(MENU_DELETE, "Delete", icons.trash, is_danger=True))

    gui.model_component(
        RecipeTopBarProps(
            # the bar's layout views give way to the page's own tabs (page_controls)
            config=PageShellConfig(
                storage_key=f"artifact:{artifact.artifact_id}",
                initial_layout=layout,
                run_layout=layout,
                views=[WorkspaceView(key="page", label="Page", layout=layout)],
                workspace_href=url,
                workspace_active=True,
            ),
            title=artifact.title or "Untitled",
            title_href=url,
            author=TopBarAuthor(label=f"by {get_author_name(artifact)}"),
            submit_intent_key=INTENT_KEY,
            share=(
                ManageShare(icon_html=icons.share)
                if can_manage
                else CopyShare(url=url, icon_html=icons.share)
            ),
            title_menu_items=menu_items,
            builder_panel_key=GOOEY_BUILDER_EVENT_KEY if hosts_builder else None,
            builder_storage_key=GOOEY_BUILDER_STORAGE_KEY if hosts_builder else None,
            builder_photo_url=get_gooey_builder_photo_url() if hosts_builder else None,
            page_controls=True,
            view_only=not can_edit,
        )
    )


def menu_item(key: str, label: str, icon_html: str, is_danger: bool = False):
    return TopBarMenuItem(
        key=key,
        label=label,
        icon_html=icon_html,
        target=SubmitTarget(intent=MenuIntent(item_key=key)),
        is_danger=is_danger,
    )


def handle_artifact_actions(request: Request, artifact: Artifact, can_edit: bool):
    """The bar's Share and title-menu picks. A dialog stays open across renders, so each
    one's `is_open` check sits outside the pick that opened it; the client posts the
    dialog's state, so edit rights are checked here, not trusted from the pick."""
    intent = pop_intent()
    picked = intent.item_key if isinstance(intent, MenuIntent) else None

    if picked == MENU_DUPLICATE and request.user and not request.user.is_anonymous:
        workspace = get_current_workspace(request.user, request.session)
        copy = copy_artifact(artifact, request.user, workspace)
        raise gui.RedirectException(get_artifact_url(copy))

    if not can_edit:
        return
    # sharing and deleting are its creator's and the workspace admins', as for a workflow
    can_manage = artifact.can_manage(request.user)

    share_ref = gui.use_alert_dialog(key="artifact-share")
    if isinstance(intent, ShareIntent) and can_manage:
        share_ref.set_open(True)
    if share_ref.is_open and can_manage:
        with gui.alert_dialog(ref=share_ref, modal_title="#### Share"):
            render_share_dialog(request.user, artifact)

    rename_ref = gui.use_confirm_dialog(key="artifact-rename")
    if picked == MENU_RENAME:
        rename_ref.set_open(True)
    if rename_ref.is_open:
        with gui.confirm_dialog(
            ref=rename_ref, modal_title="#### Rename", confirm_label="Save"
        ):
            gui.text_input("Name", key="artifact-title", value=artifact.title)
    if rename_ref.pressed_confirm:
        artifact.title = truncate_text_words(
            gui.session_state.get("artifact-title", "").strip(), maxlen=100
        )
        artifact.save(update_fields=["title", "updated_at"])
        raise gui.RedirectException(get_artifact_url(artifact))

    if not can_manage:
        return
    delete_ref = gui.use_confirm_dialog(key="artifact-delete")
    if picked == MENU_DELETE:
        delete_ref.set_open(True)
    if delete_ref.is_open:
        with gui.confirm_dialog(
            ref=delete_ref,
            modal_title="#### Are you sure?",
            confirm_label="Delete",
            confirm_className="border-danger bg-danger text-white",
        ):
            gui.write(
                f"**{artifact.title or 'Untitled'}** and its files will be deleted. "
                "This can't be undone."
            )
    if delete_ref.pressed_confirm:
        delete_dir(artifact.folder)
        artifact.delete()
        raise gui.RedirectException(get_route_path(artifacts_route))


def pop_intent() -> RecipeSubmitIntent | None:
    raw_intent = gui.session_state.pop(INTENT_KEY, None)
    if not raw_intent:
        return None
    adapter = pydantic.TypeAdapter(RecipeSubmitIntent)
    try:
        if isinstance(raw_intent, str):
            return adapter.validate_json(raw_intent)
        return adapter.validate_python(raw_intent)
    except (pydantic.ValidationError, ValueError, TypeError):
        return None


def render_share_dialog(user: AppUser, artifact: Artifact):
    """Sharing, worded as for a workflow: what the workspace's members may do with it, and
    whether anyone with the link may view it. Publishing is only this."""
    workspace = artifact.workspace
    creator = (
        "you"
        if artifact.created_by_id == user.id
        else (artifact.created_by and artifact.created_by.full_name()) or "its creator"
    )
    if workspace.is_personal:
        workspace_access = WorkflowAccessLevel.VIEW_ONLY
    else:
        with gui.div(className="mb-4"):
            render_workspace_with_invite_button(workspace, user.id)
        # keyed by str: the form posts the picked value back as a string
        options = {
            str(
                level.value
            ): f"{level.get_team_sharing_icon()} **{level.get_team_sharing_label()}**: {text}"
            for level, text in {
                WorkflowAccessLevel.VIEW_ONLY: f"Only {creator} + admins can view and edit.",
                WorkflowAccessLevel.FIND_AND_VIEW: "Members can find and view, but not edit.",
                WorkflowAccessLevel.EDIT: "Members can find and edit.",
            }.items()
        }
        with gui.div(className="mb-3"):
            workspace_access = int(
                gui.radio(
                    "",
                    options=options,
                    format_func=options.__getitem__,
                    value=str(artifact.workspace_access),
                    key="artifact-workspace-access",
                )
            )
    public = WorkflowAccessLevel.FIND_AND_VIEW
    is_public = gui.checkbox(
        f"{public.get_public_sharing_icon()} **{public.get_public_sharing_label()}**: "
        "Anyone with the link can view.",
        value=artifact.public_access == public,
        key="artifact-public-access",
    )
    public_access = public if is_public else WorkflowAccessLevel.VIEW_ONLY
    if (workspace_access, public_access) != (
        artifact.workspace_access,
        artifact.public_access,
    ):
        artifact.workspace_access = workspace_access
        artifact.public_access = public_access
        artifact.save(update_fields=["workspace_access", "public_access", "updated_at"])
    gui.caption(
        "Anyone else who can view it can duplicate it and edit their copy with Ask Gooey."
    )

    url = get_artifact_url(artifact)
    with gui.div(className="d-flex align-items-center gap-2 mt-3"):
        # min-width 0, or a flex item won't shrink below the link's length to truncate it
        with gui.div(
            className="text-muted small text-truncate flex-grow-1",
            style=dict(minWidth=0),
        ):
            gui.html(html.escape(url))
        copy_to_clipboard_button(
            f"{icons.copy_solid} Copy link", value=url, type="secondary"
        )


def copy_artifact(artifact: Artifact, user: AppUser, workspace: Workspace) -> Artifact:
    """A private copy in the person's workspace, with its own Ask Gooey chat. Merging it
    back is Ask Gooey's job, through the Bash tool (see `get_artifact_variables`)."""
    copy = Artifact.objects.create(
        workspace=workspace,
        created_by=user,
        title=f"{artifact.title or 'Untitled'} (Copy)",
        cloned_from=artifact,
    )
    try:
        copy_dir(artifact.folder, copy.folder)
    except Exception:
        # copy_dir removed the files it had copied; don't leave an empty artifact behind
        copy.delete()
        raise
    return copy


def get_artifact_variables(artifact: Artifact, user: AppUser) -> dict[str, str]:
    """What Ask Gooey is told about the artifact a message edits: its folder as the Bash
    sandbox sees it, and the folder of the one it was copied from, to merge back into,
    when that's in the same workspace and the person may edit it."""
    variables = dict(artifact_files=artifact.sandbox_path)
    original = artifact.cloned_from
    if (
        original
        and original.workspace_id == artifact.workspace_id
        and original.can_edit(user)
    ):
        variables["copied_from_artifact_files"] = original.sandbox_path
    return variables


def get_artifact_from_url(url: str) -> Artifact | None:
    match = ARTIFACT_PATH_RE.match(furl(url).pathstr)
    if not match:
        return None
    return Artifact.objects.filter(artifact_id=match.group(1)).first()


def get_chat_artifact(builder_sr: SavedRun) -> Artifact | None:
    """The artifact an Ask Gooey chat edits, found from any turn of it: one sent from the
    artifact's page names its folder; the rest share a thread with the turn that made it
    or with its latest turn."""
    variables = builder_sr.state.get("variables") or {}
    match = ARTIFACT_FOLDER_RE.match(variables.get("artifact_files") or "")
    if match:
        return Artifact.objects.filter(artifact_id=match.group(1)).first()
    if not builder_sr.message_thread_id:
        return Artifact.objects.filter(
            Q(builder_saved_run=builder_sr) | Q(created_by_run=builder_sr)
        ).first()
    return Artifact.objects.filter(
        Q(builder_saved_run__message_thread_id=builder_sr.message_thread_id)
        | Q(created_by_run__message_thread_id=builder_sr.message_thread_id)
    ).first()


def get_author_name(artifact: Artifact) -> str:
    user = artifact.created_by
    if not user:
        return "Someone"
    return user.display_name or user.first_name(fallback="User")


def get_artifact_url(artifact: Artifact) -> str:
    return str(
        furl(settings.APP_BASE_URL)
        / get_route_path(
            artifact_route,
            dict(title=get_artifact_slug(artifact), artifact_id=artifact.artifact_id),
        )
    )


def get_artifact_slug(artifact: Artifact) -> str:
    return slugify(truncate_text_words(artifact.title, maxlen=60)) or "untitled"
