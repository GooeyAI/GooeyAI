from django.contrib.humanize.templatetags.humanize import naturaltime
from django.db.models import Q
from furl import furl
from starlette.requests import Request

import gooey_gui as gui
from bots.models import PublishedRun, WorkflowAccessLevel
from bots.models.workflow import Workflow
from daras_ai_v2.fastapi_tricks import get_route_path
from daras_ai_v2.meta_content import raw_build_meta_tags
from daras_ai_v2.website_files import get_published_dir, read_site_html
from gooey_gui.types.artifact_props import (
    ArtifactCard,
    ArtifactFilterOption,
    ArtifactGridProps,
    ArtifactLink,
)
from recipes.Website import WebsitePage
from routers.ask_gooey_new import ask_gooey_new_page
from routers.base_auth import get_login_url
from routers.custom_api_router import CustomAPIRouter
from routers.root import get_og_url_path, sidebar_page_wrapper
from workspaces.models import Workspace

app = CustomAPIRouter()

ARTIFACTS_PATH = "/artifacts/"
SORTS = {"edited": "Last edited", "newest": "Newest", "name": "Name"}
# Create > Website starts in Ask Gooey with this in the prompt box, for the person to finish
NEW_WEBSITE_PROMPT = "Create a website that "
# grid thumbnails embed the page; bigger pages get a placeholder
MAX_THUMBNAIL_HTML_BYTES = 300_000


@gui.route(app, ARTIFACTS_PATH)
def artifacts_route(request: Request):
    if not request.user or request.user.is_anonymous:
        raise gui.RedirectException(get_login_url(request))
    with sidebar_page_wrapper(request) as workspace:
        render_artifacts_grid(request, workspace)
    url = get_og_url_path(request)
    return dict(
        meta=raw_build_meta_tags(
            url=url, title="Artifacts • Gooey.AI", robots="noindex,nofollow"
        )
    )


def render_artifacts_grid(request: Request, workspace: Workspace):
    """The workspace's published websites, with search, a "made by" filter and sorting."""
    user = request.user
    params = request.query_params
    search = params.get("q", "").strip()
    made_by = params.get("by") or "everyone"
    sort = params.get("sort") or "edited"
    if sort not in SORTS:
        sort = "edited"

    websites = PublishedRun.objects.filter(
        workflow=Workflow.WEBSITE, workspace=workspace
    )
    if not workspace.is_personal:
        # a private website is only its creator's to see, as in the Saved tab
        websites = websites.filter(
            ~Q(workspace_access=WorkflowAccessLevel.VIEW_ONLY)
            | Q(created_by=user)
            | ~Q(public_access=WorkflowAccessLevel.VIEW_ONLY)
        )
    websites = websites.exclude(published_run_id="").select_related(
        "saved_run", "created_by"
    )
    makers = {pr.created_by for pr in websites if pr.created_by_id}
    if search:
        websites = websites.filter(title__icontains=search)
    if made_by == "me":
        websites = websites.filter(created_by=user)
    elif made_by.isdigit():
        websites = websites.filter(created_by_id=int(made_by))
    websites = websites.order_by(
        {"edited": "-updated_at", "newest": "-created_at", "name": "title"}[sort]
    )

    def filter_href(**changes) -> str:
        query = dict(q=search, by=made_by, sort=sort) | changes
        query = {
            k: v for k, v in query.items() if v and v not in ("everyone", "edited")
        }
        return furl(ARTIFACTS_PATH).set(query).url

    made_by_options = [
        ArtifactFilterOption(
            label="Everyone", href=filter_href(by=""), active=made_by == "everyone"
        ),
        ArtifactFilterOption(
            label="Me", href=filter_href(by="me"), active=made_by == "me"
        ),
    ] + [
        ArtifactFilterOption(
            label=maker.full_name(),
            href=filter_href(by=str(maker.id)),
            active=made_by == str(maker.id),
        )
        for maker in sorted(makers, key=lambda u: u.full_name())
        if maker.id != user.id
    ]

    gui.model_component(
        ArtifactGridProps(
            title="Artifacts",
            subtitle=f"What people in {workspace.display_name(user)} have made",
            create_menu=[
                ArtifactLink(
                    label="Website",
                    href=furl(
                        get_route_path(ask_gooey_new_page),
                        query_params=dict(text=NEW_WEBSITE_PROMPT),
                    ).url,
                    icon_class="fa-regular fa-globe",
                ),
            ],
            search_action=ARTIFACTS_PATH,
            search_value=search,
            search_hidden={
                k: v
                for k, v in dict(by=made_by, sort=sort).items()
                if v not in ("everyone", "edited")
            },
            made_by=made_by_options,
            sort=[
                ArtifactFilterOption(
                    label=label, href=filter_href(sort=key), active=key == sort
                )
                for key, label in SORTS.items()
            ],
            cards=[build_website_card(request, pr) for pr in websites],
            empty_message=(
                f"No websites match “{search}”."
                if search
                else "No websites yet. Ask Gooey to make one and publish it."
            ),
        )
    )


def build_website_card(request: Request, pr: PublishedRun) -> ArtifactCard:
    srcdoc, _ = read_site_html(get_published_dir(pr))
    if srcdoc and len(srcdoc) > MAX_THUMBNAIL_HTML_BYTES:
        srcdoc = None
    url = pr.get_app_url()
    author = pr.created_by and pr.created_by.full_name() or "Someone"
    is_someone_else = bool(pr.created_by_id) and pr.created_by_id != request.user.id
    return ArtifactCard(
        title=pr.title or WebsitePage.title,
        href=url,
        thumbnail_srcdoc=srcdoc,
        meta=f"Website · Edited {naturaltime(pr.updated_at)}",
        author_initial=author[:1].upper() if is_someone_else else None,
        author_name=author,
        menu=[
            ArtifactLink(
                label="Open",
                href=url,
                icon_class="fa-regular fa-arrow-up-right-from-square",
            ),
            ArtifactLink(
                label="Full screen",
                href=furl(url).set(dict(view="full")).url,
                icon_class="fa-regular fa-expand",
            ),
        ],
    )
