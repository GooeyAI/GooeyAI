from unittest.mock import MagicMock, patch

import pytest
import yarl
from starlette.testclient import TestClient

from app_users.models import AppUser
from files import artifact_files
from files.models import Artifact, ArtifactVisibility
from routers.artifacts import get_artifact_from_url, get_artifact_url
from server import app
from workspaces.models import Workspace, WorkspaceMembership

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
    WorkspaceMembership.objects.get_or_create(workspace=workspace, user=owner)
    return workspace


def test_can_view_and_can_edit(owner, team):
    member = AppUser.objects.create(uid="member_uid", is_anonymous=False)
    WorkspaceMembership.objects.create(workspace=team, user=member)
    outsider = AppUser.objects.create(uid="outsider_uid", is_anonymous=False)
    artifact = Artifact.objects.create(workspace=team, created_by=owner)

    expected = {
        # visibility: (owner, member, outsider) can view
        ArtifactVisibility.PRIVATE: (True, False, False),
        ArtifactVisibility.WORKSPACE: (True, True, False),
        ArtifactVisibility.PUBLIC: (True, True, True),
    }
    for visibility, can_view in expected.items():
        artifact.visibility = visibility
        users = (owner, member, outsider)
        assert tuple(artifact.can_view(user) for user in users) == can_view
        # editing needs membership as well as view access
        assert tuple(artifact.can_edit(user) for user in users) == (
            can_view[0],
            can_view[1],
            False,
        )
    artifact.visibility = ArtifactVisibility.PRIVATE
    assert not artifact.can_view(None)


def test_get_artifact_from_url(owner, team):
    artifact = Artifact.objects.create(workspace=team, created_by=owner, title="Hi")

    assert get_artifact_from_url(get_artifact_url(artifact)) == artifact
    assert get_artifact_from_url(f"/artifacts/x-{artifact.artifact_id}") == artifact
    assert get_artifact_from_url("/artifacts/x-doesnotexist/") is None
    assert get_artifact_from_url(f"/new/x-{artifact.artifact_id}/") is None


def test_outsider_post_cannot_delete_public_artifact(empty_bucket, team, owner):
    """Anyone with the link can view it; deleting needs edit rights, whatever state the
    client posts."""
    artifact = Artifact.objects.create(
        workspace=team, created_by=owner, visibility=ArtifactVisibility.PUBLIC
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


def _path(artifact: Artifact) -> str:
    return str(yarl.URL(get_artifact_url(artifact)).relative())
