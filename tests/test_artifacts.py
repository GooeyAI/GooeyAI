from collections import defaultdict
from unittest.mock import MagicMock, patch

import pytest
import yarl
from grpclib import GRPCError, Status
from modal.exception import NotFoundError
from starlette.testclient import TestClient

from app_users.models import AppUser
from auth import auth_backend
from bots.models import MessageThread, SavedRun, Workflow
from daras_ai_v2 import settings
from files import artifact_files, artifact_links
from files.artifact_links import get_preview_url, get_public_url, resolve_host_label
from bots.models.workflow import WorkflowAccessLevel
from files.models import Artifact
from functions.create_artifact_tool import CreateArtifactLLMTool
from routers.artifacts import (
    get_artifact_from_url,
    get_artifact_url,
    get_chat_artifact,
)
from server import app
from workspaces.models import Workspace, WorkspaceMembership, WorkspaceRole

client = TestClient(app)


class FakeVolume:
    """The parts of modal.Volume artifacts use, raising what Modal raises."""

    def __init__(self):
        self.files: dict[str, bytes] = {}

    def read_file(self, path: str):
        if path not in self.files:
            raise FileNotFoundError(path)
        yield self.files[path]


@pytest.fixture
def volumes():
    """Each workspace's volume, by workspace id."""
    volumes = defaultdict(FakeVolume)
    with patch.object(artifact_files, "get_volume", side_effect=volumes.__getitem__):
        yield volumes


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
    """Every turn of a chat finds its artifact, and the artifact finds its latest turn."""
    artifact = Artifact.objects.create(workspace=team, created_by=owner)
    thread = MessageThread.objects.create()
    before = _builder_run("before", thread)
    made_it = _builder_run("made-it", thread, artifact)
    # sent from the artifact's page, forked into a thread of its own
    forked = _builder_run("forked", MessageThread.objects.create(), artifact)
    for sr in (before, made_it, forked):
        assert get_chat_artifact(sr) == artifact
    assert artifact.saved_runs.order_by("-created_at").first() == forked

    # the same chat then makes another: its earlier turns keep the first
    second = Artifact.objects.create(workspace=team, created_by=owner)
    assert get_chat_artifact(_builder_run("second", thread, second)) == second
    assert get_chat_artifact(made_it) == artifact

    other = _builder_run("other", MessageThread.objects.create())
    assert get_chat_artifact(other) is None
    # deleting an artifact keeps its chat
    artifact.delete()
    forked.refresh_from_db()
    assert get_chat_artifact(forked) is None


def test_create_artifact_links_its_run(owner, team):
    sr = _builder_run("create", MessageThread.objects.create())
    sr.uid, sr.workspace = owner.uid, team
    sr.save()
    result = CreateArtifactLLMTool(sr).call(title="New Year")
    sr.refresh_from_db()
    assert sr.artifact.title == "New Year"
    assert sr.artifact.sandbox_path == result["artifact_files"]
    assert result["artifact_url"] == sr.artifact.get_app_url()
    # the person stays in the chat
    assert not sr.redirect_url


def test_ask_gooey_is_told_which_artifact_it_edits(owner, team):
    sr = _builder_run("no-artifact", MessageThread.objects.create())
    assert "/artifacts/" not in CreateArtifactLLMTool(sr).spec_function["description"]

    original = Artifact.objects.create(workspace=team, created_by=owner)
    copy = Artifact.objects.create(workspace=team, created_by=owner, parent=original)
    # the first turn of a new chat
    sr = _builder_run("new-chat", MessageThread.objects.create(), copy)
    sr.uid = owner.uid
    description = CreateArtifactLLMTool(sr).spec_function["description"]
    assert copy.sandbox_path in description
    assert original.sandbox_path in description


def test_read_index_html_skips_big_pages(volumes, owner, team):
    artifact = Artifact.objects.create(workspace=team, created_by=owner)
    path = f"{artifact.artifact_id}/index.html"
    assert artifact_files.read_index_html(artifact) is None

    volumes[team.id].files[path] = b"<p>hi</p>"
    assert "<p>hi</p>" in artifact_files.read_index_html(artifact)

    volumes[team.id].files[path] = b"x" * (artifact_files.MAX_INLINE_HTML_BYTES + 1)
    assert artifact_files.read_index_html(artifact) is None


def test_sandbox_mounts_only_its_workspace_volume(volumes, owner, team):
    """Nothing before the workspace has an artifact, then its own volume."""
    assert artifact_files.get_sandbox_volumes(team.id) == {}

    Artifact.objects.create(workspace=team, created_by=owner)

    assert artifact_files.get_sandbox_volumes(team.id) == {
        "/artifacts": volumes[team.id]
    }


@pytest.fixture
def artifacts_domain():
    with (
        patch.object(settings, "ARTIFACTS_BASE_URL", "https://artifacts.example"),
        patch.object(settings, "ARTIFACTS_WORKER_SECRET", "s3cret"),
    ):
        yield


def test_private_link(artifacts_domain, volumes, team, owner):
    """It shows the artifact to its creator; others are sent to log in, or get a 404."""
    artifact = Artifact.objects.create(workspace=team, created_by=owner)
    outsider = AppUser.objects.create(uid="outsider_uid", is_anonymous=False)
    volumes[team.id].files = {f"{artifact.artifact_id}/index.html": b"hi"}

    def open_as(user: AppUser | None):
        with patch.object(auth_backend, "authlocal", [user] if user else []):
            return client.post(_path(artifact), json={}, follow_redirects=False)

    response = open_as(owner)
    assert response.status_code == 200
    assert get_preview_url(artifact, owner) in response.text
    assert open_as(outsider).status_code == 404
    response = open_as(None)
    assert response.status_code == 302
    assert response.headers["location"].startswith("/login/")


def test_preview_link_follows_its_viewers_access(artifacts_domain, owner, team):
    member = AppUser.objects.create(uid="member_uid", is_anonymous=False)
    WorkspaceMembership.objects.create(workspace=team, user=member)
    artifact = Artifact.objects.create(
        workspace=team,
        created_by=owner,
        workspace_access=WorkflowAccessLevel.FIND_AND_VIEW,
    )
    label = _label(get_preview_url(artifact, member))
    assert len(label) <= 63
    assert resolve_host_label(label) == (artifact, True)
    # the same link all day, so the frame isn't reloaded
    assert _label(get_preview_url(artifact, member)) == label

    # made private: the member's link stops working, the creator's doesn't
    artifact.workspace_access = WorkflowAccessLevel.VIEW_ONLY
    artifact.save()
    assert resolve_host_label(label) is None
    assert resolve_host_label(_label(get_preview_url(artifact, owner)))

    AppUser.objects.filter(id=owner.id).update(is_disabled=True)
    assert resolve_host_label(_label(get_preview_url(artifact, owner))) is None


def test_preview_link_cannot_be_forged_or_kept(artifacts_domain, owner, team):
    artifact = Artifact.objects.create(workspace=team, created_by=owner)
    other = Artifact.objects.create(workspace=team, created_by=owner)
    label = _label(get_preview_url(artifact, owner))
    _, user, day, signature = label.split("-")

    assert resolve_host_label(f"{other.artifact_id}-{user}-{day}-{signature}") is None
    assert resolve_host_label(f"{artifact.artifact_id}-{user}-{day}-") is None
    # a private artifact has no address of its own
    assert resolve_host_label(artifact.artifact_id) is None
    assert get_public_url(artifact) is None
    assert get_preview_url(artifact, None) is None

    today = artifact_links.get_today()
    with patch.object(artifact_links, "get_today", return_value=today + 1):
        assert resolve_host_label(label)
    with patch.object(artifact_links, "get_today", return_value=today + 2):
        assert resolve_host_label(label) is None


def test_artifact_file_route(artifacts_domain, owner, team):
    artifact = Artifact.objects.create(
        workspace=team,
        created_by=owner,
        public_access=WorkflowAccessLevel.FIND_AND_VIEW,
    )
    path = f"/__/artifact-file/{artifact.artifact_id}/?path=css/a.css"
    headers = {"authorization": "Bearer s3cret"}

    assert client.get(path).status_code == 403
    with patch("routers.artifacts.get_download_urls", return_value=["https://m/1"]):
        response = client.get(path, headers=headers)
    assert response.json()["download_urls"] == ["https://m/1"]
    assert not response.json()["is_preview"]
    # an empty file has no links; a missing one is a 404
    with patch("routers.artifacts.get_download_urls", return_value=[]):
        assert client.get(path, headers=headers).status_code == 200
    with patch("routers.artifacts.get_download_urls", return_value=None):
        assert client.get(path, headers=headers).status_code == 404

    artifact.public_access = WorkflowAccessLevel.VIEW_ONLY
    artifact.save()
    assert client.get(path, headers=headers).status_code == 404

    # with no secret set, nothing gets in
    with patch.object(settings, "ARTIFACTS_WORKER_SECRET", ""):
        empty = {"authorization": "Bearer "}
        assert client.get(path, headers=empty).status_code == 403


def test_download_urls_stay_in_the_artifacts_folder(owner, team):
    artifact = Artifact.objects.create(workspace=team, created_by=owner)
    get_urls = MagicMock(return_value=["https://m/1"])
    with (
        patch.object(artifact_files, "get_volume_id", return_value="vo-1"),
        patch.object(artifact_files, "get_volume_file_urls", return_value=get_urls),
    ):
        assert artifact_files.get_download_urls(artifact, "a/b.js") == ["https://m/1"]
        get_urls.assert_called_once_with("vo-1", f"{artifact.artifact_id}/a/b.js")
        for path in (
            "../x/index.html",
            "a/../../x",
            "/etc",
            "a//b",
            ".git/HEAD",
            "..\\x",
            "",
        ):
            assert artifact_files.get_download_urls(artifact, path) is None
        get_urls.assert_called_once()

        get_urls.side_effect = NotFoundError("no such file")
        assert artifact_files.get_download_urls(artifact, "nope.js") is None
        # a folder, then a failure that isn't about the file
        get_urls.side_effect = GRPCError(Status.FAILED_PRECONDITION)
        assert artifact_files.get_download_urls(artifact, "a") is None
        get_urls.side_effect = GRPCError(Status.UNAVAILABLE)
        with pytest.raises(GRPCError):
            artifact_files.get_download_urls(artifact, "a")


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
    run_id: str, thread: MessageThread, artifact: Artifact | None = None
) -> SavedRun:
    return SavedRun.objects.create(
        workflow=Workflow.VIDEO_BOTS,
        run_id=run_id,
        surface=SavedRun.Surface.builder_prompt,
        message_thread=thread,
        artifact=artifact,
    )


def _label(url: str) -> str:
    return yarl.URL(url).host.split(".")[0]


def _path(artifact: Artifact) -> str:
    return str(yarl.URL(get_artifact_url(artifact)).relative())
