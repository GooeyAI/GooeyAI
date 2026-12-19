from __future__ import annotations

from app_users.models import AppUser
from bots.models import SavedRun
from daras_ai.image_input import truncate_text_words
from files.models import Artifact
from functions.base_llm_tool import BaseLLMTool


class CreateArtifactLLMTool(BaseLLMTool):
    """
    Makes a new artifact (a website) in the chat's workspace, linked to the chat, and moves
    the person's page to it. Ask Gooey writes its files afterwards, with the Bash tool, in
    the folder this returns: the folder comes from the new artifact's id, never from Ask
    Gooey, so a folder never exists without its artifact.
    """

    disable_dynamic_loader = True

    name = "create_artifact"

    def __init__(self, builder_sr: SavedRun):
        self.builder_sr = builder_sr
        super().__init__(
            name=self.name,
            label="Create Artifact",
            description=(
                "Make a new website. Returns its folder as `artifact_files`, which doesn't "
                "exist yet: create it with `mkdir -p` and write its index.html there with "
                "the bash tool. Only for a new website, never to edit the one the person "
                "is looking at."
            ),
            properties={
                "title": {
                    "type": "string",
                    "description": "A short name for the website, e.g. 'New Year Countdown'.",
                },
            },
            required=["title"],
        )

    def call(self, title: str) -> dict:
        artifact = Artifact.objects.create(
            workspace_id=self.builder_sr.workspace_id,
            created_by=AppUser.objects.filter(uid=self.builder_sr.uid).first(),
            title=truncate_text_words(title.strip(), maxlen=100),
            builder_saved_run=self.builder_sr,
            created_by_run=self.builder_sr,
        )
        self.url = artifact.get_app_url()
        # the page the person is on follows, as when Ask Gooey opens a new workflow
        self.builder_sr.redirect_url = self.url
        self.builder_sr.save(update_fields=["redirect_url"])
        return dict(
            success=True, artifact_url=self.url, artifact_files=artifact.sandbox_path
        )
