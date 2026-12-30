"""What a Functions run mounts and installs, from its inputs and from the bash tool."""

import uuid
from unittest.mock import MagicMock, PropertyMock, patch

import gooey_gui as gui
import pytest
from modal.exception import ImageBuildError
from starlette.testclient import TestClient

from app_users.models import AppUser
from bots.models import SavedRun, Workflow
from bots.models.workflow import WorkflowAccessLevel
from daras_ai_v2.exceptions import UserError
from files import artifact_files
from files.models import Artifact
from functions.inbuilt_tools import BashLLMTool
from functions.models import CalledFunction, FunctionTrigger
from gooey_gui.core.renderer import NestingCtx, RenderTreeNode
from recipes.Functions import (
    FunctionsPage,
    validate_apt_packages,
)
from widgets.functions_form import render_mounts
from server import app
from workspaces.models import Workspace, WorkspaceMembership, WorkspaceRole


@pytest.fixture
def owner(transactional_db) -> AppUser:
    return AppUser.objects.create(uid="owner_uid", is_anonymous=False)


@pytest.fixture
def team(owner) -> Workspace:
    # bash is for paying workspaces
    workspace = Workspace.objects.create(created_by=owner, name="team", is_paying=True)
    WorkspaceMembership.objects.update_or_create(
        workspace=workspace, user=owner, defaults=dict(role=WorkspaceRole.OWNER)
    )
    return workspace


@pytest.fixture
def sandbox():
    """The arguments a sandbox is created with, without creating it."""
    sb = MagicMock(stdout=[], returncode=0)
    sb.stderr.read.return_value = ""
    with (
        patch("modal.App.lookup"),
        patch("modal.Volume.ephemeral") as ephemeral,
        patch("modal.Sandbox.create", return_value=sb) as create,
        patch.object(artifact_files, "get_volume", side_effect=lambda id: f"vol-{id}"),
        patch("recipes.Functions.update_gcs_content_types") as update_content_types,
    ):
        vol = ephemeral.return_value.__enter__.return_value
        vol.read_file.side_effect = FileNotFoundError
        create.update_content_types = update_content_types
        yield create


@pytest.mark.parametrize("language", ["bash", "python"])
def test_run_mounts_what_it_asks_for(sandbox, owner, team, language):
    artifact = Artifact.objects.create(workspace=team, created_by=owner)
    path = f"/artifacts/{artifact.artifact_id}/"

    # as before: the workspace's files. None of its artifacts, unless asked for
    assert _run(owner, team, language, sandbox) == {"/workspace"}
    assert _run(owner, team, language, sandbox, artifacts=[artifact.artifact_id]) == {
        "/workspace",
        path,
    }
    assert _run(
        owner,
        team,
        language,
        sandbox,
        mount_files=False,
        artifacts=[artifact.artifact_id],
    ) == {path}
    assert _run(owner, team, language, sandbox, mount_files=False) == set()


@pytest.mark.parametrize("language", ["bash", "python"])
def test_run_without_access_starts_nothing(sandbox, owner, team, language):
    artifact = Artifact.objects.create(workspace=team, created_by=owner)
    member = AppUser.objects.create(uid="member_uid", is_anonymous=False)
    WorkspaceMembership.objects.create(workspace=team, user=member)
    with pytest.raises(UserError, match="don't have access"):
        _run(member, team, language, sandbox, artifacts=[artifact.artifact_id])
    sandbox.assert_not_called()


def test_apt_install_is_only_for_package_names():
    validate_apt_packages(["ffmpeg", "libstdc++6", "python3.11", "jq=1.6-2.1+b1"])
    for package in ("", "-o=x", "--force-yes", "a b", "a;b", "$(id)", "./x.deb", "A"):
        with pytest.raises(UserError):
            validate_apt_packages([package])


def test_apt_install_that_fails_says_so(sandbox, owner, team):
    sandbox.side_effect = ImageBuildError("see the build logs", image_id="im-1")
    with pytest.raises(UserError, match="Couldn't install `nope`"):
        _run(owner, team, "bash", sandbox, apt_install=["nope"])
    # not about the packages
    with pytest.raises(ImageBuildError):
        _run(owner, team, "bash", sandbox)


def test_bash_tool_passes_on_its_options(owner, team):
    tool = _bash_tool(_make_run(owner, team))
    assert tool.get_request_body({"command": "ls"}) == dict(
        language="bash", code="ls", mount_files=True, artifacts=None, apt_install=None
    )
    options = dict(mount_files=False, artifacts=["a", "b"], apt_install=["ffmpeg"])
    assert tool.get_request_body({"command": "ls"} | options) == (
        dict(language="bash", code="ls") | options
    )
    nulls = dict(mount_files=None, artifacts=None, apt_install=None)
    assert tool.get_request_body({"command": "ls"} | nulls)["mount_files"] is True


def test_bash_tool_always_has_the_chats_artifact(owner, team):
    sr = _make_run(owner, team, surface=SavedRun.Surface.builder_prompt)
    tool = _bash_tool(sr)
    # made during this same turn, by create_artifact
    artifact = Artifact.objects.create(workspace=team, created_by=owner)
    sr.artifact = artifact
    id = artifact.artifact_id
    for given, mounted in ((None, [id]), (["b"], [id, "b"]), ([id, "b"], [id, "b"])):
        body = tool.get_request_body({"command": "ls", "artifacts": given})
        assert body["artifacts"] == mounted


def test_deployed_bots_cant_open_artifacts(owner, team):
    bot_sr = _make_run(owner, team, surface=SavedRun.Surface.deployment)
    # an agent the bot calls as a tool
    agent_sr = _make_run(owner, team, surface=SavedRun.Surface.tool_call)
    CalledFunction.objects.create(
        saved_run=bot_sr,
        function_run=agent_sr,
        trigger=FunctionTrigger.prompt.db_value,
    )
    for sr in (bot_sr, agent_sr):
        tool = _bash_tool(sr)
        with pytest.raises(UserError, match="deployed bot"):
            tool.get_request_body({"command": "ls", "artifacts": ["a"]})
        assert tool.get_request_body({"command": "ls"})["artifacts"] is None


def test_artifact_options(owner, team):
    member = AppUser.objects.create(uid="member_uid", is_anonymous=False)
    WorkspaceMembership.objects.create(workspace=team, user=member)
    outsider = AppUser.objects.create(uid="outsider_uid", is_anonymous=False)
    Artifact.objects.create(workspace=team, created_by=owner, title="Private")
    Artifact.objects.create(
        workspace=team,
        created_by=owner,
        title="Shared",
        workspace_access=WorkflowAccessLevel.FIND_AND_VIEW,
    )

    def titles(user):
        with (
            patch("routers.artifacts.get_current_workspace", return_value=team),
            patch(
                "starlette.requests.HTTPConnection.user",
                new_callable=PropertyMock,
                return_value=user,
            ),
        ):
            response = TestClient(app).post("/__/artifacts/options/", json={})
        assert response.status_code == 200
        return {option["label"] for option in response.json()}

    assert titles(owner) == {"Private", "Shared"}
    assert titles(member) == {"Shared"}
    assert titles(outsider) == titles(None) == set()


def test_page_doesnt_look_up_artifacts(transactional_db, django_assert_num_queries):
    gui.session_state.clear()
    gui.session_state.update(language="bash", artifacts=["a"])
    root = RenderTreeNode("root")
    with NestingCtx(root), django_assert_num_queries(0):
        render_mounts()
    select = next(
        node for node in root.children if node.props.get("name") == "artifacts"
    )
    # stays picked, whoever is looking: running it says if they can't open it
    assert gui.session_state["artifacts"] == ["a"]
    assert select.props["options"] == [{"value": "a", "label": "a"}]
    assert select.props["options_url"] == "/__/artifacts/options/"


def _run(user, workspace, language, sandbox, **request) -> set[str]:
    """The run's mounts, besides the one for Python's own code."""
    page = FunctionsPage(user=user)
    page.current_workspace = workspace
    page.current_sr = _make_run(user, workspace, workflow=Workflow.FUNCTIONS)
    response = FunctionsPage.ResponseModel()
    request = FunctionsPage.RequestModel(code="", language=language, **request)
    list(page.run_v2(request, response))
    mounts = set(sandbox.call_args.kwargs["volumes"]) - {"/app"}
    assert sandbox.update_content_types.delay.called == (
        language == "python" and "/workspace" in mounts
    )
    sandbox.reset_mock()
    sandbox.update_content_types.reset_mock()
    return mounts


def _bash_tool(sr: SavedRun) -> BashLLMTool:
    with patch.object(FunctionsPage, "get_root_pr"):
        tool = BashLLMTool(None, {})
    tool.saved_run = sr
    return tool


def _make_run(user, workspace, workflow=Workflow.VIDEO_BOTS, **kwargs) -> SavedRun:
    return SavedRun.objects.create(
        workflow=workflow,
        run_id=uuid.uuid4().hex,
        uid=user.uid,
        workspace=workspace,
        **kwargs,
    )
