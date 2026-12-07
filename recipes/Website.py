import typing

from pydantic import BaseModel

import gooey_gui as gui
from bots.models import PublishedRun, Workflow
from daras_ai_v2 import icons
from daras_ai_v2.base_v2 import BasePage
from daras_ai_v2.tab_spec import SingleLayout, SurfaceId, TabSpec, WorkspaceLayout
from daras_ai.image_input import truncate_text_words
from daras_ai_v2.website_files import get_site_title, get_website_page_props
from gooey_gui.types.recipe_top_bar_props import RunControlIntent
from gooey_gui.types.recipe_workspace_props import (
    PageShellConfig,
    RecipeSurfaceProps,
    RecipeWorkspaceProps,
)
from workspaces.models import Workspace


# a default name longer than this is cut at a word
MAX_TITLE_LENGTH = 60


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
            get_site_title(gui.session_state.get("site_dir") or "")
            or (builder_sr and builder_sr.state.get("input_prompt"))
            or super()._get_default_pr_title()
        )
        return get_unique_website_title(
            truncate_text_words(title, MAX_TITLE_LENGTH), self.current_workspace
        )

    def render_output(self):
        sr = self.current_sr
        gui.model_component(
            get_website_page_props(
                gui.session_state.get("site_dir") or "",
                title=self.current_pr.title or self.title,
                workspace_id=sr.workspace_id,
            )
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
