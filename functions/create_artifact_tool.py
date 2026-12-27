from __future__ import annotations

from app_users.models import AppUser
from bots.models import SavedRun
from daras_ai.image_input import truncate_text_words
from files.models import Artifact
from functions.base_llm_tool import BaseLLMTool


class CreateArtifactLLMTool(BaseLLMTool):
    """
    Makes a new artifact (a website) in the chat's workspace, linked to the chat. Ask Gooey writes its files afterwards, with the Bash tool, in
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
            description=get_description(builder_sr),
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
        )
        self.url = artifact.get_app_url()
        self.builder_sr.artifact = artifact
        self.builder_sr.save(update_fields=["artifact"])
        return dict(
            success=True, artifact_url=self.url, artifact_files=artifact.sandbox_path
        )


def get_description(builder_sr: SavedRun) -> str:
    """Says where the website the person is looking at is, so that Ask Gooey edits it in
    place, in a new chat too, instead of making another."""
    description = (
        "Make a new website. Returns its folder as `artifact_files`, which doesn't "
        "exist yet: create it with `mkdir -p` and write its index.html there with "
        "the bash tool. Then give the person its link, `artifact_url`."
    )
    artifact = builder_sr.artifact
    if not artifact:
        return description
    description += (
        " Only when the person asks for another, separate website. The files of "
        f"the one they are looking at are in `{artifact.sandbox_path}`: to change it or "
        "answer questions about it, don't call this; read and edit those files with the bash tool."
    )
    original = artifact.parent
    user = AppUser.objects.filter(uid=builder_sr.uid).first()
    if (
        original
        and user
        and original.workspace_id == artifact.workspace_id
        and original.can_edit(user)
    ):
        description += (
            f" It was copied from the website in `{original.sandbox_path}`: edit that "
            "one only when asked to merge the changes back."
        )
    return description
