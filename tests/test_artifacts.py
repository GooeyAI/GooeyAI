import base64
import hashlib
import re
import time
from collections import defaultdict
from urllib.parse import quote, urlencode
from unittest.mock import MagicMock, patch

import gooey_gui as gui
import pytest
import yarl
from modal.exception import ConflictError, NotFoundError, ServiceError
from starlette.testclient import TestClient

from app_users.models import AppUser
from auth import auth_backend
from bots.models import MessageThread, SavedRun, Workflow
from daras_ai_v2 import settings
from daras_ai_v2.exceptions import UserError
from files import artifact_files, artifact_links
from files.artifact_links import get_direct_url
from bots.models.workflow import WorkflowAccessLevel
from files.models import Artifact
from functions.create_artifact_tool import CreateArtifactLLMTool
from functions.gooey_builder_tools import (
    get_current_builder_tools,
    insert_gooey_builder_variables,
)
from routers.artifacts import get_chat_artifact
from server import app
from workspaces.models import Workspace, WorkspaceMembership, WorkspaceRole

client = TestClient(app)


@pytest.fixture
def volumes():
    """Each artifact's volume, by artifact id."""
    volumes = defaultdict(MagicMock)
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


def test_get_chat_artifact(owner, team):
    """Every turn of a chat finds its artifact, and the artifact finds its latest turn."""
    artifact = Artifact.objects.create(workspace=team, created_by=owner)
    thread = MessageThread.objects.create()
    before = _builder_run("before", thread)
    made_it = _builder_run("made-it", thread, artifact)
    # forked into a thread of its own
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


def test_create_artifact_links_its_run(artifacts_domain, owner, team):
    sr = _builder_run("create", MessageThread.objects.create())
    sr.uid, sr.workspace = owner.uid, team
    sr.save()
    result = CreateArtifactLLMTool(sr).call(title="New Year")
    sr.refresh_from_db()
    assert sr.artifact.title == "New Year"
    assert sr.artifact.sandbox_path == result["artifact_files"]
    artifact_id = sr.artifact.artifact_id
    assert (
        result["artifact_url"] == f"https://new-year-{artifact_id}.artifacts.example/"
    )
    # private: its link only opens for whoever may view it
    assert sr.artifact.public_access == WorkflowAccessLevel.VIEW_ONLY
    assert sr.artifact.workspace_access == WorkflowAccessLevel.VIEW_ONLY
    # the person stays in the chat
    assert not sr.redirect_url


def test_create_artifact_needs_a_domain(artifacts_domain, owner, team):
    sr = _builder_run("no-domain", MessageThread.objects.create())
    state = {}
    insert_gooey_builder_variables(state, workflow_url="")
    gui.set_session_state(state)
    assert "create_artifact" in get_current_builder_tools(sr)
    with patch.object(settings, "ARTIFACTS_BASE_URL", ""):
        assert "create_artifact" not in get_current_builder_tools(sr)


def test_ask_gooey_is_told_which_artifact_it_edits(owner, team):
    sr = _builder_run("no-artifact", MessageThread.objects.create())
    assert "/artifacts/" not in CreateArtifactLLMTool(sr).spec_function["description"]

    artifact = Artifact.objects.create(workspace=team, created_by=owner)
    sr = _builder_run("has-artifact", MessageThread.objects.create(), artifact)
    description = CreateArtifactLLMTool(sr).spec_function["description"]
    assert artifact.sandbox_path in description


def test_sandbox_mounts_only_what_its_user_may_open(volumes, owner, team):
    member = AppUser.objects.create(uid="member_uid", is_anonymous=False)
    WorkspaceMembership.objects.create(workspace=team, user=member)
    outsider = AppUser.objects.create(uid="outsider_uid", is_anonymous=False)
    private, viewable, editable, public = [
        Artifact.objects.create(
            workspace=team,
            created_by=owner,
            workspace_access=workspace_access,
            public_access=public_access,
        ).artifact_id
        for workspace_access, public_access in (
            (WorkflowAccessLevel.VIEW_ONLY, WorkflowAccessLevel.VIEW_ONLY),
            (WorkflowAccessLevel.FIND_AND_VIEW, WorkflowAccessLevel.VIEW_ONLY),
            (WorkflowAccessLevel.EDIT, WorkflowAccessLevel.VIEW_ONLY),
            (WorkflowAccessLevel.VIEW_ONLY, WorkflowAccessLevel.FIND_AND_VIEW),
        )
    ]

    def mounts(user, *ids, workspace=team):
        return artifact_files.get_sandbox_volumes(list(ids), user, workspace)

    def read_only(artifact_id):
        return volumes[artifact_id].with_mount_options(read_only=True)

    assert mounts(owner) == {}
    # only the ones asked for, together in one sandbox
    assert mounts(owner, private, viewable) == {
        f"/artifacts/{private}/": volumes[private],
        f"/artifacts/{viewable}/": volumes[viewable],
    }
    assert mounts(member, viewable, editable, public) == {
        f"/artifacts/{viewable}/": read_only(viewable),
        f"/artifacts/{editable}/": volumes[editable],
        f"/artifacts/{public}/": read_only(public),
    }
    assert mounts(outsider, public) == {f"/artifacts/{public}/": read_only(public)}

    # one they can't open fails the run, with the same error as one that doesn't exist
    refused = [
        (member, private),
        (outsider, viewable),
        (outsider, editable),
        (None, private),
        (owner, "nope"),
        (owner, "../x"),
    ]
    for user, artifact_id in refused:
        with pytest.raises(
            UserError, match="not found in this workspace, or you don't"
        ):
            mounts(user, public if user else private, artifact_id)
    # nor one from another workspace, even their own, or a public one
    other = Workspace.objects.create(created_by=owner, name="other")
    WorkspaceMembership.objects.update_or_create(
        workspace=other, user=owner, defaults=dict(role=WorkspaceRole.OWNER)
    )
    for artifact_id in (private, public):
        with pytest.raises(UserError, match="not found in this workspace"):
            mounts(owner, artifact_id, workspace=other)

    owner.is_disabled = True
    with pytest.raises(UserError):
        mounts(owner, private)


@pytest.fixture
def artifacts_domain():
    with (
        patch.object(settings, "ARTIFACTS_BASE_URL", "https://artifacts.example"),
        patch.object(settings, "ARTIFACTS_WORKER_SECRET", "s3cret"),
    ):
        yield


def test_public_link(artifacts_domain, owner, team):
    artifact = Artifact.objects.create(
        workspace=team,
        created_by=owner,
        title="New Year Countdown",
        public_access=WorkflowAccessLevel.FIND_AND_VIEW,
    )
    artifact_id = artifact.artifact_id
    label = _label(get_direct_url(artifact))
    assert label == f"new-year-countdown-{artifact_id}"
    # its slug is only for show
    labels = (label, artifact_id, f"old-{artifact_id}", f"a-b-c-d-e-{artifact_id}")
    for label in labels:
        assert _get_file(label).status_code == 200
    for label in ("-", "new-year-countdown", f"{label}-", f"{artifact_id}-x"):
        assert _get_file(label).status_code == 404

    artifact.public_access = WorkflowAccessLevel.VIEW_ONLY
    artifact.save()
    for label in labels:
        assert _get_file(label).status_code == 404


@pytest.mark.parametrize(
    "title, slug",
    [
        ("New Year: Countdown!", "new-year-countdown-"),
        ("__my_cool -_ site__", "my-cool-site-"),
        ("Café", "cafe-"),
        ("", ""),
        ("🎉", ""),
        ("नया साल", ""),
        ("___", ""),
        # cut after a whole word, when there's one
        ("word " * 20, "word-" * 7),
        ("a" * 100, "a" * 38 + "-"),
        # each is two characters in the slug
        ("½" * 40, "12" * 19 + "-"),
    ],
)
def test_direct_url_is_a_valid_host_name(artifacts_domain, title, slug):
    label = _label(get_direct_url(Artifact(title=title, artifact_id="nbmn586cdj49")))
    assert label == f"{slug}nbmn586cdj49"
    assert len(label) <= 63
    assert re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", label)


def test_artifact_file_route(artifacts_domain, owner, team):
    artifact = Artifact.objects.create(
        workspace=team,
        created_by=owner,
        public_access=WorkflowAccessLevel.FIND_AND_VIEW,
    )
    path = f"/__/artifacts/{artifact.artifact_id}/css/a.css"
    headers = {"x-artifacts-worker-secret": "s3cret"}

    for wrong in (
        {},
        {"x-artifacts-worker-secret": "nope"},
        {"authorization": "Bearer s3cret"},
    ):
        assert client.get(path, headers=wrong).status_code == 403
    with patch(
        "routers.artifacts.get_download_urls", return_value=["https://m/1"]
    ) as m:
        response = client.get(path, headers=headers)
    m.assert_called_once_with(artifact, "css/a.css")
    assert response.json() == {
        "download_urls": ["https://m/1"],
        "is_private": False,
    }
    # an empty file has no links; a missing one is a 404
    with patch("routers.artifacts.get_download_urls", return_value=[]):
        assert client.get(path, headers=headers).status_code == 200
    with patch("routers.artifacts.get_download_urls", return_value=None):
        assert client.get(path, headers=headers).status_code == 404

    artifact.public_access = WorkflowAccessLevel.VIEW_ONLY
    artifact.save()
    with patch("routers.artifacts.get_download_urls") as get_download_urls:
        assert client.get(path, headers=headers).status_code == 404
    get_download_urls.assert_not_called()

    # with no secret set, nothing gets in
    with patch.object(settings, "ARTIFACTS_WORKER_SECRET", ""):
        empty = {"x-artifacts-worker-secret": ""}
        assert client.get(path, headers=empty).status_code == 403


WORKER_HEADERS = {"x-artifacts-worker-secret": "s3cret"}
STATE = "some-state_1"
VERIFIER = "0123456789abcdef" * 4


@pytest.fixture
def private_artifact(artifacts_domain, owner, team) -> Artifact:
    return Artifact.objects.create(
        workspace=team,
        created_by=owner,
        title="Secret Plans",
        workspace_access=WorkflowAccessLevel.FIND_AND_VIEW,
    )


def test_login_to_a_private_artifact(private_artifact, owner):
    # as the visitor typed it, not with its title
    label = f"x-{private_artifact.artifact_id}"
    with patch("routers.artifacts.get_download_urls") as get_download_urls:
        response = _get_file(label)
    get_download_urls.assert_not_called()
    assert response.status_code == 404
    authorize_url = yarl.URL(response.json()["authorize_url"])
    assert authorize_url.path == f"/artifacts/{label}/authorize/"
    assert authorize_url.origin() == yarl.URL(settings.APP_BASE_URL).origin()
    assert "secret" not in response.text

    # logged out: to log in, then back here
    path = _authorize_path(label)
    response = _get_as(None, path)
    assert response.status_code == 302
    login_url = yarl.URL(response.headers["location"])
    assert login_url.path == "/login/"
    assert login_url.query["next"] == path

    response = _get_as(owner, path)
    assert response.status_code == 302
    assert response.headers["cache-control"] == "no-store"
    callback_url = yarl.URL(response.headers["location"])
    assert str(callback_url.origin()) == f"https://{label}.artifacts.example"
    assert callback_url.path == "/__gooey/callback"
    assert callback_url.query["state"] == STATE

    code = callback_url.query["code"]
    response = _exchange(code, label)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["token_type"] == "Bearer"
    assert "refresh_token" not in response.json()
    access_token = response.json()["access_token"]

    response = _get_file(label, access_token)
    assert response.status_code == 200
    assert response.json()["is_private"]
    # logged in, a missing file is only that: logging in again would loop
    with patch("routers.artifacts.get_download_urls", return_value=None):
        response = _get_file(label, access_token, mock=False)
    assert response.status_code == 404
    assert "authorize_url" not in response.json()

    # public, it needs no access token, and is served as to anyone
    private_artifact.public_access = WorkflowAccessLevel.FIND_AND_VIEW
    private_artifact.save()
    assert not _get_file(label, access_token).json()["is_private"]


def test_authorization_code_works_once_where_it_was_made_for(private_artifact, owner):
    label = private_artifact.artifact_id
    code = _get_code(private_artifact, owner)
    assert _exchange(code, label).status_code == 200
    assert _exchange(code, label).status_code == 400

    # on another address, even of the same artifact, or in another browser: used up too
    other_address = dict(redirect_uri=_callback_url(f"x-{label}"))
    for other in (other_address, dict(code_verifier="x" * 43), dict(code_verifier="")):
        code = _get_code(private_artifact, owner)
        assert _exchange(code, label, **other).status_code == 400
        assert _exchange(code, label).status_code == 400

    with patch.object(artifact_links, "AUTHORIZATION_CODE_MAX_AGE", 1):
        code = _get_code(private_artifact, owner)
    time.sleep(1.1)
    assert _exchange(code, label).status_code == 400

    for code in ("", "nope", "../x", "\0", "é" * 500):
        assert _exchange(code, label).status_code == 400


def test_only_the_worker_exchanges_an_authorization_code(private_artifact, owner):
    label = private_artifact.artifact_id
    code = _get_code(private_artifact, owner)
    for secret in ("nope", ""):
        assert _exchange(code, label, client_secret=secret).status_code == 401
    with patch.object(settings, "ARTIFACTS_WORKER_SECRET", ""):
        assert _exchange(code, label, client_secret="").status_code == 401
    assert _exchange(code, label).status_code == 200


def test_authorize_needs_pkce(private_artifact, owner):
    label = private_artifact.artifact_id
    # in `plain`, the challenge is the verifier itself
    for params in (
        dict(code_challenge=""),
        dict(code_challenge_method=""),
        dict(code_challenge=VERIFIER, code_challenge_method="plain"),
    ):
        assert _get_as(owner, _authorize_path(label, **params)).status_code == 422


def test_authorize_is_refused(private_artifact, owner, team):
    outsider = AppUser.objects.create(uid="outsider_uid", is_anonymous=False)
    anonymous = AppUser.objects.create(uid="anonymous_uid", is_anonymous=True)
    artifact_id = private_artifact.artifact_id
    path = _authorize_path(artifact_id)
    response = _get_as(outsider, path)
    assert response.status_code == 404
    assert "secret" not in response.text.lower()
    response = _get_as(anonymous, path)
    assert response.headers["location"].startswith("/login/")

    # only back to the address it's for
    for redirect_uri in (
        "https://evil.com/__gooey/callback",
        _callback_url(f"x-{artifact_id}"),
        _callback_url(artifact_id) + "/",
        _callback_url(artifact_id) + "?x",
        _callback_url(artifact_id).replace("https:", "http:"),
    ):
        path = _authorize_path(artifact_id, redirect_uri=redirect_uri)
        assert _get_as(owner, path).status_code == 404, redirect_uri
    assert _get_as(owner, f"/artifacts/{artifact_id}/authorize/").status_code == 422

    for label in (
        "nope",
        f"{artifact_id}-x",
        f"evil.com#-{artifact_id}",
        f"evil.com/-{artifact_id}",
        f"evil.com?-{artifact_id}",
        f"a@evil-{artifact_id}",
        f"a\\evil-{artifact_id}",
        f"X-{artifact_id}",
        f"{artifact_id}\n",
    ):
        response = _get_as(owner, _authorize_path(label))
        assert response.status_code in (404, 422), label

    # the slug may be in the query too, without one in the path
    for slug in ("evil.com?", "evil.com\\", "evil.com#", "evil.com/", "a@evil"):
        redirect_uri = _callback_url(f"{slug}-{artifact_id}")
        path = _authorize_path(artifact_id, slug=slug, redirect_uri=redirect_uri)
        assert _get_as(owner, path).status_code == 422, slug

    # or they'd go back and forth, as a disabled user's access token isn't valid
    path = _authorize_path(artifact_id)
    owner.is_disabled = True
    assert _get_as(owner, path).status_code == 404
    owner.is_disabled = False
    with patch.object(settings, "ARTIFACTS_BASE_URL", ""):
        assert _get_as(owner, path).status_code == 404
    assert _get_as(owner, path).status_code == 302


def test_access_token_follows_its_users_access(private_artifact, owner, team):
    member = AppUser.objects.create(uid="member_uid", is_anonymous=False)
    membership = WorkspaceMembership.objects.create(workspace=team, user=member)
    label = private_artifact.artifact_id
    access_token = _get_access_token(private_artifact, member)
    assert _get_file(label, access_token).status_code == 200

    def assert_refused(token: str, label: str = label):
        response = _get_file(label, token)
        assert response.status_code == 404
        assert "authorize_url" in response.json()

    private_artifact.workspace_access = WorkflowAccessLevel.VIEW_ONLY
    private_artifact.save()
    assert_refused(access_token)
    private_artifact.workspace_access = WorkflowAccessLevel.FIND_AND_VIEW
    private_artifact.save()
    assert _get_file(label, access_token).status_code == 200

    AppUser.objects.filter(id=member.id).update(is_disabled=True)
    assert_refused(access_token)
    AppUser.objects.filter(id=member.id).update(is_disabled=False)
    membership.delete()
    assert_refused(access_token)

    # only for its own artifact, and for 12 hours
    access_token = _get_access_token(private_artifact, owner)
    other = Artifact.objects.create(workspace=team, created_by=owner)
    assert_refused(access_token, other.artifact_id)
    now = time.time()
    with patch("django.core.signing.time.time", return_value=now + 12 * 3600 - 5):
        assert artifact_links.is_access_token_valid(access_token, private_artifact)
    with patch("django.core.signing.time.time", return_value=now + 12 * 3600 + 5):
        assert not artifact_links.is_access_token_valid(access_token, private_artifact)

    body, timestamp, signature = access_token.split(":")
    other_body = _get_access_token(other, owner).split(":")[0]
    for token in (
        "",
        ":",
        "::",
        "x",
        "é:é:é",
        f"{body}:{timestamp}",
        f"{body}:{timestamp}:",
        f"{body}:zzzzzz:{signature}",
        f"{other_body}:{timestamp}:{signature}",
        access_token[:-1],
        access_token.swapcase(),
    ):
        assert_refused(token)


def test_old_preview_addresses_open_nothing(private_artifact, owner):
    """`<artifact id>-<user>-<day>-<signature>`, which opened a private artifact."""
    label = f"{private_artifact.artifact_id}-1-kf12-abcdefghijklmnopqrstuvwxyz"
    access_token = _get_access_token(private_artifact, owner)
    for public_access in (
        WorkflowAccessLevel.VIEW_ONLY,
        WorkflowAccessLevel.FIND_AND_VIEW,
    ):
        private_artifact.public_access = public_access
        private_artifact.save()
        response = _get_file(label, access_token)
        assert response.status_code == 404
        assert "authorize_url" not in response.json()
    assert _get_as(owner, _authorize_path(label)).status_code == 404


def test_download_urls(owner, team):
    artifact = Artifact.objects.create(workspace=team, created_by=owner)
    get_urls = MagicMock(return_value=["https://m/1"])
    with (
        patch.object(artifact_files, "get_volume_id", return_value="vo-1"),
        patch.object(artifact_files, "get_volume_file_urls", return_value=get_urls),
    ):
        assert artifact_files.get_download_urls(artifact, "a/b.js") == ["https://m/1"]
        get_urls.assert_called_once_with("vo-1", "a/b.js")
        for path in (".git/HEAD", "a/.git/config", "a/../.git/HEAD"):
            assert artifact_files.get_download_urls(artifact, path) is None
        get_urls.assert_called_once()

        get_urls.side_effect = NotFoundError("no such file")
        assert artifact_files.get_download_urls(artifact, "nope.js") is None
        # a folder, then a failure that isn't about the file
        get_urls.side_effect = ConflictError("is a folder")
        assert artifact_files.get_download_urls(artifact, "a") is None
        get_urls.side_effect = ServiceError("unavailable")
        with pytest.raises(ServiceError):
            artifact_files.get_download_urls(artifact, "a")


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


def _get_access_token(artifact: Artifact, user: AppUser) -> str:
    code = _get_code(artifact, user)
    return _exchange(code, artifact.artifact_id).json()["access_token"]


def _get_code(artifact: Artifact, user: AppUser) -> str:
    response = _get_as(user, _authorize_path(artifact.artifact_id))
    return yarl.URL(response.headers["location"]).query["code"]


def _authorize_path(label: str, **params) -> str:
    """Where the Worker sends someone to log in."""
    challenge = base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest())
    query = dict(
        response_type="code",
        client_id="gooey-artifacts",
        redirect_uri=_callback_url(label),
        state=STATE,
        code_challenge=challenge.decode().rstrip("="),
        code_challenge_method="S256",
    )
    query = {k: v for k, v in (query | params).items() if v}
    return f"/artifacts/{quote(label, safe='')}/authorize/?{urlencode(query)}"


def _exchange(code: str, label: str, **params):
    data = dict(
        grant_type="authorization_code",
        code=code,
        redirect_uri=_callback_url(label),
        code_verifier=VERIFIER,
        client_id="gooey-artifacts",
        client_secret="s3cret",
    )
    return client.post("/__/artifacts/token/", data=data | params)


def _callback_url(label: str) -> str:
    return f"https://{label}.artifacts.example/__gooey/callback"


def _get_as(user: AppUser | None, path: str):
    with patch.object(auth_backend, "authlocal", [user] if user else []):
        return client.get(path, follow_redirects=False)


def _get_file(label: str, access_token: str | None = None, mock: bool = True):
    headers = dict(WORKER_HEADERS)
    if access_token is not None:
        headers["authorization"] = f"Bearer {access_token}".encode()
    path = f"/__/artifacts/{label}/index.html"
    if not mock:
        return client.get(path, headers=headers)
    with patch("routers.artifacts.get_download_urls", return_value=["https://m/1"]):
        return client.get(path, headers=headers)


def _label(url: str) -> str:
    return yarl.URL(url).host.split(".")[0]
