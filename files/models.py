from __future__ import annotations

import typing

from django.db import models
from django.template.defaultfilters import filesizeformat
from loguru import logger

from bots.custom_fields import CustomURLField
from daras_ai_v2.crypto import get_random_doc_id

if typing.TYPE_CHECKING:
    from django.db.models import QuerySet

    from app_users.models import AppUser
    from google.cloud.storage import Blob


class FileMetadata(models.Model):
    name = models.TextField(default="", blank=True)
    etag = models.CharField(max_length=255, null=True)
    mime_type = models.CharField(max_length=255, default="", blank=True)
    total_bytes = models.PositiveIntegerField(default=0, blank=True)

    export_links: dict[str, str] | None = None
    ref_data: dict | None = None

    def __str__(self):
        ret = f"{self.name or 'Unnamed'} - {self.mime_type}"
        if self.total_bytes:
            ret += f" - {filesizeformat(self.total_bytes)}"
        if self.etag:
            ret += f" - {self.etag}"
        return ret

    def __eq__(self, other):
        ret = bool(
            isinstance(other, FileMetadata)
            # avoid null comparisions -- when metadata is not available and hence not comparable
            and (self.etag or other.etag or self.total_bytes or other.total_bytes)
            and self.astuple() == other.astuple()
        )
        logger.debug(f"checking: `{self}` == `{other}` ({ret})")
        return ret

    def astuple(self) -> tuple:
        return self.name, self.etag, self.mime_type, self.total_bytes

    class Meta:
        indexes = [
            models.Index(fields=["name", "etag", "mime_type", "total_bytes"]),
        ]


class UploadedFileManager(models.Manager):
    def from_gcs_blob(self, blob: Blob) -> QuerySet[UploadedFile]:
        return self.filter(bucket_name=blob.bucket.name, object_name=blob.name)


class UploadedFile(models.Model):
    metadata = models.ForeignKey(
        "files.FileMetadata",
        on_delete=models.CASCADE,
        related_name="uploaded_files",
    )
    f_url = CustomURLField(unique=True, verbose_name="File URL")
    bucket_name = models.CharField(max_length=255)
    object_name = models.TextField()
    saved_run = models.ForeignKey(
        "bots.SavedRun",
        on_delete=models.SET_NULL,
        related_name="uploaded_files",
        null=True,
        blank=True,
    )
    workspace = models.ForeignKey(
        "workspaces.Workspace",
        on_delete=models.SET_NULL,
        related_name="uploaded_files",
        null=True,
        blank=True,
    )
    user = models.ForeignKey(
        "app_users.AppUser",
        on_delete=models.SET_NULL,
        related_name="uploaded_files",
        null=True,
        blank=True,
    )
    is_user_uploaded = models.BooleanField(default=False)
    is_uploading = models.BooleanField(default=False)

    created_at = models.DateTimeField(auto_now_add=True)

    objects = UploadedFileManager()

    def __str__(self):
        name = self.metadata.name or "Unnamed"
        if self.metadata.total_bytes:
            return f"{name} - {filesizeformat(self.metadata.total_bytes)}"
        return name

    class Meta:
        indexes = [
            models.Index(
                fields=["workspace", "created_at"],
                name="files_uploa_workspa_3d4b4a_idx",
            ),
            models.Index(
                fields=["user", "created_at"],
                name="files_uploa_user_id_7bdbf8_idx",
            ),
            models.Index(
                fields=["created_at"],
                name="files_uploa_created_5e3e16_idx",
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["bucket_name", "object_name"],
                name="uploadedfile_bucket_object_unique",
            ),
        ]


# above Artifact, whose fields call it as their class body runs
def get_access_level_choices():
    # imported here: bots.models imports app_users.models, which imports this module
    from bots.models.workflow import WorkflowAccessLevel

    return WorkflowAccessLevel.choices


class Artifact(models.Model):
    """
    Something Ask Gooey makes and keeps editing, rather than a workflow's output: today a
    website, an `index.html` and the files beside it in the workspace files.

    Its files are a folder named after its id (`folder`), edited in place by the Bash
    function runs Ask Gooey writes; there are no versions or drafts. Sharing, as for a
    workflow, is its only publishing: what its workspace's members may do with it
    (`workspace_access`), and whether anyone with the link may view it (`public_access`).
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
    # Private (VIEW_ONLY): its creator and the workspace's admins; View Only
    # (FIND_AND_VIEW): members find and view it; Editable (EDIT): members find and edit it
    workspace_access = models.IntegerField(
        choices=get_access_level_choices,
        default=1,  # VIEW_ONLY
    )
    # FIND_AND_VIEW: anyone with the link can view it (it's listed nowhere)
    public_access = models.IntegerField(
        choices=get_access_level_choices,
        default=1,  # VIEW_ONLY
    )
    cloned_from = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True, related_name="copies"
    )
    # the Ask Gooey chat that edits it: its latest turn
    builder_saved_run = models.ForeignKey(
        "bots.SavedRun",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    # the Ask Gooey turn that made it, so the rest of that chat finds it too
    created_by_run = models.ForeignKey(
        "bots.SavedRun",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.title or self.artifact_id

    @property
    def folder(self) -> str:
        """Its files' bucket folder, inside what the workspace's Bash sandbox mounts."""
        from daras_ai_v2 import gcs_v2

        return gcs_v2.gcs_workspace_sandbox_path(self.workspace_id) + self.sandbox_path

    @property
    def sandbox_path(self) -> str:
        """`folder` as the Bash sandbox sees it, relative to its working directory."""
        return f".artifacts/{self.artifact_id}/"

    def get_app_url(self) -> str:
        from routers.artifacts import get_artifact_url

        return get_artifact_url(self)

    def can_view(self, user: AppUser | None) -> bool:
        from bots.models.workflow import WorkflowAccessLevel

        if self.public_access == WorkflowAccessLevel.FIND_AND_VIEW:
            return True
        if self.workspace_access == WorkflowAccessLevel.VIEW_ONLY:
            return self.can_manage(user)
        return self.is_member(user)

    def can_edit(self, user: AppUser | None) -> bool:
        """Anyone else who can view it duplicates it to edit their copy."""
        from bots.models.workflow import WorkflowAccessLevel

        if self.workspace_access == WorkflowAccessLevel.EDIT:
            return self.is_member(user)
        return self.can_manage(user)

    def can_manage(self, user: AppUser | None) -> bool:
        """Share and delete it: its creator and the workspace's admins, as for a workflow."""
        if not self.is_member(user):
            return False
        return (
            user.id == self.created_by_id
            or self.workspace.get_admins().filter(id=user.id).exists()
        )

    def is_member(self, user: AppUser | None) -> bool:
        if not user or user.is_anonymous:
            return False
        return self.workspace.memberships.filter(user=user).exists()

    class Meta:
        indexes = [models.Index(fields=["workspace", "-updated_at"])]
