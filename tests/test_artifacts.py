from unittest.mock import MagicMock, patch

import pytest
import yarl
from starlette.testclient import TestClient

from app_users.models import AppUser
from bots.models import MessageThread, SavedRun, Workflow
from files import artifact_files
from bots.models.workflow import WorkflowAccessLevel
from files.models import Artifact
from routers.artifacts import (
    copy_artifact,
    get_artifact_from_url,
    get_artifact_url,
    get_chat_artifact,
)
from server import app
from workspaces.models import Workspace, WorkspaceMembership, WorkspaceRole

client = TestClient(app)

# the client state a press of the title menu's Delete > confirm posts
CONFIRM_DELETE = {"artifact-delete": True, "artifact-delete:confirm": True}


@pytest.fixture
def empty_bucket():
    bucket = MagicMock()
    bucket.get_blob.return_value = None
    bucket.list_blobs.return_value = []
    with (
        patch.object(artifact_files, "_bucket", return_value=bucket),
        # no Ask Gooey panel beside the page, whatever the local env names
        patch("daras_ai_v2.settings.GOOEY_BUILDER_INTEGRATION_ID", ""),
    ):
        yield bucket


@pytest.fixture
def owner(transactional_db) -> AppUser:
    return AppUser.objects.create(uid="owner_uid", is_anonymous=False)


@pytest.fixture
def team(owner) -> Workspace:
    workspace = Workspace.objects.create(created_by=owner, name="team")
    WorkspaceMembership.objects.update_or_create(
        workspace=workspace, user=owner, defaults=dict(role=WorkspaceRole.OWNER)
    )
    return workspace


def test_access(owner, team):
    """Who can view, edit and manage (share, delete) it at each sharing level."""
    creator = AppUser.objects.create(uid="creator_uid", is_anonymous=False)
    member = AppUser.objects.create(uid="member_uid", is_anonymous=False)
    for user in (creator, member):
        WorkspaceMembership.objects.create(workspace=team, user=user)
    outsider = AppUser.objects.create(uid="outsider_uid", is_anonymous=False)
    # the team's owner (`owner`) is one of its admins
    users = (creator, owner, member, outsider, None)
    artifact = Artifact.objects.create(workspace=team, created_by=creator)

    private, view_only, editable = (
        WorkflowAccessLevel.VIEW_ONLY,
        WorkflowAccessLevel.FIND_AND_VIEW,
        WorkflowAccessLevel.EDIT,
    )
    #      (creator, admin, member, outsider, logged out)
    expected = {
        (private, False): dict(
            view=(1, 1, 0, 0, 0), edit=(1, 1, 0, 0, 0), manage=(1, 1, 0, 0, 0)
        ),
        (view_only, False): dict(
            view=(1, 1, 1, 0, 0), edit=(1, 1, 0, 0, 0), manage=(1, 1, 0, 0, 0)
        ),
        (editable, False): dict(
            view=(1, 1, 1, 0, 0), edit=(1, 1, 1, 0, 0), manage=(1, 1, 0, 0, 0)
        ),
        # anyone with the link views it; editing still follows the workspace's level
        (private, True): dict(
            view=(1, 1, 1, 1, 1), edit=(1, 1, 0, 0, 0), manage=(1, 1, 0, 0, 0)
        ),
    }
    for (workspace_access, public), rights in expected.items():
        artifact.workspace_access = workspace_access
        artifact.public_access = (
            WorkflowAccessLevel.FIND_AND_VIEW
            if public
            else WorkflowAccessLevel.VIEW_ONLY
        )
        actual = dict(
            view=tuple(int(artifact.can_view(user)) for user in users),
            edit=tuple(int(artifact.can_edit(user)) for user in users),
            manage=tuple(int(artifact.can_manage(user)) for user in users),
        )
        assert actual == rights, (workspace_access, public)


def test_get_artifact_from_url(owner, team):
    artifact = Artifact.objects.create(workspace=team, created_by=owner, title="Hi")

    assert get_artifact_from_url(get_artifact_url(artifact)) == artifact
    assert get_artifact_from_url(f"/artifacts/x-{artifact.artifact_id}") == artifact
    assert get_artifact_from_url("/artifacts/x-doesnotexist/") is None
    assert get_artifact_from_url(f"/new/x-{artifact.artifact_id}/") is None


def test_get_chat_artifact(owner, team):
    """Any turn of the chat that made an artifact finds it, even after a turn sent from
    the artifact's page moved its latest turn into a new thread."""
    made_in = MessageThread.objects.create()
    create_turn = _builder_run("create", made_in)
    artifact = Artifact.objects.create(
        workspace=team,
        created_by=owner,
        created_by_run=create_turn,
        builder_saved_run=create_turn,
    )
    # a later turn of that chat, sent from /new/, without the artifact's folder
    later_turn = _builder_run("later", made_in)
    # a turn sent from the artifact's page, forked into a thread of its own
    page_turn = _builder_run(
        "page",
        MessageThread.objects.create(),
        variables=dict(artifact_files=artifact.sandbox_path),
    )
    artifact.builder_saved_run = page_turn
    artifact.save()

    assert get_chat_artifact(later_turn) == artifact
    assert get_chat_artifact(page_turn) == artifact
    assert (
        get_chat_artifact(_builder_run("other", MessageThread.objects.create())) is None
    )


def test_outsider_post_cannot_delete_public_artifact(empty_bucket, team, owner):
    """Anyone with the link can view it; deleting needs edit rights, whatever state the
    client posts."""
    artifact = Artifact.objects.create(
        workspace=team,
        created_by=owner,
        public_access=WorkflowAccessLevel.FIND_AND_VIEW,
    )

    client.post(_path(artifact), json={"state": CONFIRM_DELETE}, follow_redirects=False)

    assert Artifact.objects.filter(id=artifact.id).exists()


def test_owner_delete_removes_artifact_and_files(
    transactional_db, empty_bucket, force_authentication
):
    user = force_authentication
    workspace, _ = user.get_or_create_personal_workspace()
    artifact = Artifact.objects.create(workspace=workspace, created_by=user)
    file = MagicMock(name=artifact.folder + "index.html")
    empty_bucket.list_blobs.return_value = [file]

    client.post(_path(artifact), json={"state": CONFIRM_DELETE}, follow_redirects=False)

    assert not Artifact.objects.filter(id=artifact.id).exists()
    empty_bucket.list_blobs.assert_called_with(prefix=artifact.folder)
    file.delete.assert_called_once()


def test_share_saves_the_posted_access(
    transactional_db, empty_bucket, force_authentication
):
    """The form posts the picked level back as a string; it was once dropped for not
    matching an int option."""
    user = force_authentication
    workspace = Workspace.objects.create(created_by=user, name="team")
    WorkspaceMembership.objects.update_or_create(
        workspace=workspace, user=user, defaults=dict(role=WorkspaceRole.OWNER)
    )
    artifact = Artifact.objects.create(workspace=workspace, created_by=user)

    client.post(
        _path(artifact),
        json={
            "state": {
                "artifact-share": True,
                "artifact-workspace-access": str(WorkflowAccessLevel.EDIT.value),
                "artifact-public-access": True,
            }
        },
        follow_redirects=False,
    )

    artifact.refresh_from_db()
    assert artifact.workspace_access == WorkflowAccessLevel.EDIT
    assert artifact.public_access == WorkflowAccessLevel.FIND_AND_VIEW


def test_copy_dir_removes_a_partial_copy():
    """Half a copy would pass for a finished one."""
    copied = MagicMock()
    copied.name = "dst/a.html"
    sources = [MagicMock(), MagicMock()]
    sources[0].name, sources[1].name = "src/a.html", "src/b.html"
    bucket = MagicMock()
    bucket.list_blobs.side_effect = lambda prefix: {
        "src/": sources,
        "dst/": [copied],
    }[prefix]
    bucket.copy_blob.side_effect = [None, RuntimeError("quota")]

    with patch.object(artifact_files, "_bucket", return_value=bucket):
        with pytest.raises(RuntimeError):
            artifact_files.copy_dir("src/", "dst/")

    # once before copying, once after the failure
    assert copied.delete.call_count == 2


def test_failed_duplicate_leaves_no_artifact(empty_bucket, team, owner):
    artifact = Artifact.objects.create(workspace=team, created_by=owner, title="Hi")
    source = MagicMock()
    source.name = artifact.folder + "index.html"
    empty_bucket.list_blobs.side_effect = lambda prefix: (
        [source] if prefix == artifact.folder else []
    )
    empty_bucket.copy_blob.side_effect = RuntimeError("quota")

    with pytest.raises(RuntimeError):
        copy_artifact(artifact, owner, team)

    assert list(Artifact.objects.all()) == [artifact]


def test_get_embeddable_html():
    html = artifact_files.get_embeddable_html(
        "<!doctype html><html><head><title>x</title></head></html>"
    )
    assert html.startswith(
        '<!doctype html><html><head><base href="about:srcdoc"><script>'
    )
    assert "gooey-artifact:escape" in html

    # a page's own <base> is kept
    own_base = artifact_files.get_embeddable_html(
        '<html><head><base href="https://example.com/"></head></html>'
    )
    assert "about:srcdoc" not in own_base

    # no <head>: after the doctype, so the page stays out of quirks mode
    no_head = artifact_files.get_embeddable_html("<!DOCTYPE html><p>hi</p>")
    assert no_head.startswith('<!DOCTYPE html><base href="about:srcdoc">')
    assert no_head.endswith("<p>hi</p>")


def _builder_run(
    run_id: str, thread: MessageThread, variables: dict | None = None
) -> SavedRun:
    return SavedRun.objects.create(
        workflow=Workflow.VIDEO_BOTS,
        run_id=run_id,
        surface=SavedRun.Surface.builder_prompt,
        message_thread=thread,
        state=dict(variables=variables or {}),
    )


def _path(artifact: Artifact) -> str:
    return str(yarl.URL(get_artifact_url(artifact)).relative())
