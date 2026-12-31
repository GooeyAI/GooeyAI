"""Who may view, edit and share an artifact, by its sharing (see `Artifact`)."""

from __future__ import annotations

from django.db.models import Q, QuerySet

from app_users.models import AppUser
from bots.models.workflow import WorkflowAccessLevel
from daras_ai_v2.exceptions import UserError
from artifacts.models import Artifact
from payments.credits import get_active_membership
from workspaces.models import Workspace, WorkspaceMembership


def get_viewable_artifact(
    artifact_id: str, user: AppUser | None, workspace: Workspace
) -> Artifact:
    """For one that someone, or a model, names. Fails if they may not view it."""
    artifact = workspace.artifacts.filter(artifact_id=artifact_id).first()
    if not (artifact and can_view_artifact(artifact, user)):
        # the same error either way, so as not to tell which ids exist
        raise UserError(
            f"Artifact `{artifact_id}` not found in this workspace, "
            "or you don't have access to it."
        )
    return artifact


def can_view_artifact(artifact: Artifact, user: AppUser | None) -> bool:
    # deleting a workspace keeps its artifacts, in case it's restored
    if artifact.workspace.deleted:
        return False
    if artifact.public_access == WorkflowAccessLevel.FIND_AND_VIEW:
        return True
    membership = get_active_membership(artifact.workspace, user)
    if artifact.workspace_access == WorkflowAccessLevel.VIEW_ONLY:
        return _is_creator_or_admin(artifact, membership)
    return bool(membership)


def can_edit_artifact(artifact: Artifact, user: AppUser | None) -> bool:
    """Anyone else who can view it duplicates it to edit their copy."""
    membership = get_active_membership(artifact.workspace, user)
    return can_member_edit_artifact(artifact, membership)


def can_share_artifact(artifact: Artifact, user: AppUser | None) -> bool:
    """Change who may view and edit it."""
    membership = get_active_membership(artifact.workspace, user)
    return can_member_share_artifact(artifact, membership)


def can_member_edit_artifact(
    artifact: Artifact, membership: WorkspaceMembership | None
) -> bool:
    """For many artifacts of one workspace, with its `get_active_membership`."""
    if artifact.workspace_access == WorkflowAccessLevel.EDIT:
        return bool(membership)
    return _is_creator_or_admin(artifact, membership)


def can_member_share_artifact(
    artifact: Artifact, membership: WorkspaceMembership | None
) -> bool:
    return _is_creator_or_admin(artifact, membership)


def get_findable_artifacts(
    user: AppUser | None, workspace: Workspace
) -> QuerySet[Artifact]:
    membership = get_active_membership(workspace, user)
    if not membership:
        return Artifact.objects.none()
    qs = workspace.artifacts.order_by("-updated_at")
    if membership.can_edit_workspace():
        return qs
    return qs.filter(
        Q(created_by=user) | Q(workspace_access__gt=WorkflowAccessLevel.VIEW_ONLY)
    )


def _is_creator_or_admin(
    artifact: Artifact, membership: WorkspaceMembership | None
) -> bool:
    """Its creator, while still a member of the workspace, and the workspace's admins."""
    if not membership:
        return False
    return (
        membership.user_id == artifact.created_by_id or membership.can_edit_workspace()
    )
