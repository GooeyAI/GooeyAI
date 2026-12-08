import typing

from django.contrib.humanize.templatetags.humanize import naturaltime
from django.db.models import Q
from furl import furl
from pydantic import BaseModel
from starlette.requests import Request

import gooey_gui as gui
from app_users.models import AppUser
from bots.models import PublishedRun, Workflow, WorkflowAccessLevel
from daras_ai_v2 import icons
from daras_ai_v2.base_v2 import BasePage
from daras_ai_v2.tab_spec import SingleLayout, SurfaceId, TabSpec, WorkspaceLayout
from daras_ai.image_input import truncate_text_words
from daras_ai_v2.website_files import (
    get_published_dir,
    get_site_dir,
    get_site_title,
    get_website_page_props,
    read_site_html,
)
from gooey_gui.types.recipe_top_bar_props import RunControlIntent
from gooey_gui.types.recipe_workspace_props import (
    PageShellConfig,
    RecipeSurfaceProps,
    RecipeWorkspaceProps,
)
from gooey_gui.types.website_props import WebsiteCard, WebsiteGridProps
from workspaces.models import Workspace


# a default name longer than this is cut at a word
MAX_TITLE_LENGTH = 60
# New website starts in Ask Gooey with this in the prompt box, for the person to finish
NEW_WEBSITE_PROMPT = "Create a website that "
# grid thumbnails embed the page; bigger pages get a placeholder
MAX_THUMBNAIL_HTML_BYTES = 300_000


class WebsitePage(BasePage):
    """
    A website Ask Gooey builds with the Bash tool, published and versioned like an agent.

    Its content is files, not fields: a run's state only says where its files are
    (`site_dir`). There is nothing to run - Ask Gooey's Bash tool edits the files, and
    publishing freezes a copy of them for the version.
    """

    title = "Website"
    workflow = Workflow.WEBSITE
    slug_versions = ["website", "websites"]
    price = 0
    offers_deploy_and_api = False
    # Desktop / Mobile / Files and the page's buttons sit in the top bar
    has_page_controls = True

    class RequestModel(BasePage.RequestModel):
        site_dir: str | None = None

    class ResponseModel(BaseModel):
        pass

    def run_v2(
        self, request: "WebsitePage.RequestModel", response: "WebsitePage.ResponseModel"
    ) -> typing.Iterator[str | None]:
        # a website's runs only carry its files; nothing is computed
        yield None

    def get_tab_spec(self) -> list[TabSpec]:
        return [
            TabSpec(
                key="website",
                label="Website",
                icon_html=icons.globe,
                layout=SingleLayout(surface=SurfaceId.preview),
            )
        ]

    def get_viewer_tab_spec(self) -> list[TabSpec]:
        return self.get_tab_spec()

    def work_layout(self) -> WorkspaceLayout:
        # no editor beside it: Ask Gooey makes the changes
        return SingleLayout(surface=SurfaceId.preview)

    def narrow_surface(self) -> SurfaceId:
        return SurfaceId.preview

    def _usage_href(self) -> str | None:
        # nothing runs, so there is no usage to show
        return None

    def _top_bar_run_intent(self) -> RunControlIntent | None:
        return None

    def _top_bar_cost(self) -> tuple[str, str]:
        # nothing to run, so nothing to price
        return "", ""

    def _render_workspace(self, config: PageShellConfig):
        """The page itself, rendered by the WebsitePage component. The shell needs an about
        and an editor surface too; the Website tab never shows them."""
        with gui.model_component(RecipeWorkspaceProps(config=config)):
            for surface in (SurfaceId.about, SurfaceId.editor):
                with gui.model_component(RecipeSurfaceProps(surface=surface)):
                    gui.div()
            with (
                gui.model_component(RecipeSurfaceProps(surface=SurfaceId.preview)),
                gui.div(className="d-flex flex-column flex-grow-1 h-100"),
            ):
                self.render_output()

    def render_form_v2(self):
        pass

    def _get_default_pr_title(self) -> str:
        """A new website's name: its page's title, else the message that asked for it,
        numbered if the workspace already has a website by that name."""
        builder_sr = self.current_sr.parent_builder_saved_run
        title = (
            get_site_title(get_site_dir(self.current_sr, self.current_pr))
            or (builder_sr and builder_sr.state.get("input_prompt"))
            or super()._get_default_pr_title()
        )
        return get_unique_website_title(
            truncate_text_words(title, MAX_TITLE_LENGTH), self.current_workspace
        )

    def render_output(self):
        gui.model_component(
            get_website_page_props(
                get_site_dir(self.current_sr, self.current_pr),
                title=self.current_pr.title or self.title,
            )
        )


def render_website_grid(request: Request, workspace: Workspace):
    """The workspace's published websites, newest edit first, for the Artifacts page."""
    from daras_ai_v2.fastapi_tricks import get_route_path
    from routers.ask_gooey_new import ask_gooey_new_page

    user = request.user
    search = request.query_params.get("q", "").strip()
    websites = PublishedRun.objects.filter(
        workflow=Workflow.WEBSITE, workspace=workspace
    ).exclude(published_run_id="")
    if not workspace.is_personal:
        # a private website is only its creator's to see, as in the Saved tab
        websites = websites.filter(
            ~Q(workspace_access=WorkflowAccessLevel.VIEW_ONLY)
            | Q(created_by=user)
            | ~Q(public_access=WorkflowAccessLevel.VIEW_ONLY)
        )
    if search:
        websites = websites.filter(title__icontains=search)
    websites = websites.select_related("saved_run", "created_by").order_by(
        "-updated_at"
    )

    gui.model_component(
        WebsiteGridProps(
            subtitle=f"What people in {workspace.display_name(user)} have made",
            new_website_href=furl(
                get_route_path(ask_gooey_new_page),
                query_params=dict(text=NEW_WEBSITE_PROMPT),
            ).url,
            search_value=search,
            cards=[build_website_card(user, pr) for pr in websites],
            empty_message=(
                f"No websites match “{search}”."
                if search
                else "No websites yet. Ask Gooey to make one and publish it."
            ),
        )
    )


def build_website_card(user: AppUser, pr: PublishedRun) -> WebsiteCard:
    srcdoc, _ = read_site_html(get_published_dir(pr))
    if srcdoc and len(srcdoc) > MAX_THUMBNAIL_HTML_BYTES:
        srcdoc = None
    author = pr.created_by and pr.created_by.full_name() or "Someone"
    is_someone_else = bool(pr.created_by_id) and pr.created_by_id != user.id
    return WebsiteCard(
        title=pr.title or WebsitePage.title,
        href=pr.get_app_url(),
        thumbnail_srcdoc=srcdoc,
        meta=f"Edited {naturaltime(pr.updated_at)}",
        author_name=author,
        author_initial=author[:1].upper() if is_someone_else else None,
    )


def get_unique_website_title(title: str, workspace: Workspace) -> str:
    """`title`, or `title 2`, `title 3`... if the workspace has a website by that name."""
    taken = set(
        PublishedRun.objects.filter(
            workflow=Workflow.WEBSITE, workspace=workspace, title__startswith=title
        ).values_list("title", flat=True)
    )
    if title not in taken:
        return title
    n = 2
    while f"{title} {n}" in taken:
        n += 1
    return f"{title} {n}"
