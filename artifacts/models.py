from __future__ import annotations

from django.db import models
from django.utils.text import slugify

from bots.models.workflow import WorkflowAccessLevel
from daras_ai.image_input import truncate_text_words
from daras_ai_v2.crypto import get_random_doc_id


class Artifact(models.Model):
    """
    Something an agent makes and keeps editing, rather than a workflow's output: today a
    website, an `index.html` and the files beside it.

    Its files are in a Modal Volume of its own (see artifacts/volumes.py), edited in place by
    the agent's Bash runs; there are no versions or drafts. Sharing, as for a workflow, is
    its only publishing: what its workspace's members may do with it (`workspace_access`),
    and whether anyone with the link may view it (`public_access`).
    """

    artifact_id = models.CharField(
        max_length=32, unique=True, default=get_random_doc_id
    )
    workspace = models.ForeignKey(
        "workspaces.Workspace", on_delete=models.CASCADE, related_name="artifacts"
    )
    created_by = models.ForeignKey(
        "app_users.AppUser",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="artifacts",
    )
    title = models.TextField(default="", blank=True)
    description = models.TextField(default="", blank=True)
    # Private (VIEW_ONLY): its creator and the workspace's admins; View Only
    # (FIND_AND_VIEW): members find and view it; Editable (EDIT): members find and edit it
    workspace_access = models.IntegerField(
        choices=WorkflowAccessLevel.choices,
        default=WorkflowAccessLevel.VIEW_ONLY,
    )
    # FIND_AND_VIEW: anyone with the link can view it (it's listed nowhere)
    public_access = models.IntegerField(
        choices=WorkflowAccessLevel.choices,
        default=WorkflowAccessLevel.VIEW_ONLY,
    )
    parent = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="children",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.title or self.artifact_id

    def get_app_url(self) -> str:
        """Its address with its current title: the one to give out."""
        # it imports this module
        from artifacts.links import build_artifact_url

        # slugify keeps underscores, which host names can't have. It comes before the cut too,
        # as it can make a title longer, and with the id it has to fit DNS's 63 characters
        words = slugify(self.title.replace("_", " ")).replace("-", " ")
        slug = slugify(truncate_text_words(words, maxlen=40))
        return build_artifact_url(self.artifact_id, slug)

    def volume_mount_path(self) -> str:
        """Its files' folder as the Bash sandbox sees it."""
        # not under /workspace, which is a bucket mount
        return f"/artifacts/{self.artifact_id}/"

    class Meta:
        indexes = [models.Index(fields=["workspace", "-updated_at"])]
