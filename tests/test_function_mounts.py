"""What a Functions run mounts and installs, from its inputs and from the bash tool."""

import json
import uuid
from unittest.mock import MagicMock, PropertyMock, patch

import gooey_gui as gui
import pytest
from modal.exception import ImageBuildError
from starlette.testclient import TestClient

from ai_models.models import AIModelSpec
from app_users.models import AppUser
from bots.models import BotIntegration, Platform, PublishedRun, SavedRun, Workflow
from bots.models.workflow import WorkflowAccessLevel
from daras_ai_v2.exceptions import UserError
from daras_ai_v2.harness import llm_loop
from artifacts import volumes as artifact_volumes
from artifacts.models import Artifact
from functions.base_llm_tool import BaseLLMTool
from functions.models import FunctionTrigger
from functions.sandbox_tools import BashLLMTool, CreateArtifactLLMTool
from gooey_gui.core.renderer import NestingCtx, RenderTreeNode
from recipes.Functions import FunctionsPage, validate_apt_packages
from recipes.VideoBots import VideoBotsPage
from daras_ai_v2.fastapi_tricks import get_app_route_url
from routers.root import tool_page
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
        patch.object(
            artifact_volumes, "get_volume", side_effect=lambda id: f"vol-{id}"
        ),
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


SANDBOX_TOOLS = {"bash", "create_artifact", "list_artifacts", "update_artifact"}
OTHER_TOOL = "update_conversation_title"


def test_deployment_has_no_sandbox_tools(owner, team):
    def tools(surface: SavedRun.Surface) -> set[str]:
        sr = _make_run(owner, team, surface=surface)
        return set(_get_tools(sr, *SANDBOX_TOOLS, OTHER_TOOL))

    assert tools(SavedRun.Surface.deployment) == {OTHER_TOOL}
    for surface in (
        SavedRun.Surface.run,
        SavedRun.Surface.api,
        SavedRun.Surface.builder_prompt,
    ):
        assert tools(surface) == SANDBOX_TOOLS | {OTHER_TOOL}, surface


def test_deployment_keeps_its_own_functions(owner, team):
    """Also one that goes by the same name."""
    function = PublishedRun.objects.create_with_version(
        workflow=Workflow.FUNCTIONS,
        published_run_id="own_bash",
        saved_run=_make_run(owner, team, workflow=Workflow.FUNCTIONS),
        user=owner,
        workspace=team,
        title="Bash",
    )
    sr = _make_run(owner, team, surface=SavedRun.Surface.deployment)
    tools = _get_tools(sr, "bash", urls=[function.get_app_url()])
    assert tools["bash"].fn_pr == function


def test_calling_a_tool_it_does_not_have_is_not_the_end():
    call = {"id": "1", "function": {"name": "made_up", "arguments": '{"a": 1}'}}
    entry = {"role": "assistant", "content": ""}
    streams = [
        iter([[entry | {"tool_calls": [call]}]]),
        iter([[entry | {"content": "I can't."}]]),
    ]
    response = VideoBotsPage.ResponseModel.model_construct(
        final_prompt=[{"role": "user", "content": "hi"}]
    )
    with patch("daras_ai_v2.harness.run_language_model", side_effect=streams):
        list(
            llm_loop(
                request=VideoBotsPage.RequestModel(num_outputs=1),
                response=response,
                model=AIModelSpec(name="m", label="M"),
            )
        )
    _, _, result, answer = response.final_prompt
    assert json.loads(result["content"]) == {"error": "There's no `made_up` tool."}
    assert answer["content"] == "I can't."


def test_voice_agent_has_no_sandbox_tools(owner, team):
    """Its tools go by the call's run: the published workflow's isn't a deployment's."""
    livekit_agent = pytest.importorskip(
        "livekit_agent",
        exc_type=ImportError,
        reason="LiveKit doesn't import with CI's older protobuf",
    )
    functions = [
        {"trigger": "prompt", "url": _tool_url(name)}
        for name in [*SANDBOX_TOOLS, OTHER_TOOL]
    ]
    published_sr = _make_run(owner, team, state={"functions": functions})
    bi = BotIntegration.objects.create(
        name="Voice",
        platform=Platform.TWILIO,
        twilio_phone_number="+12025550100",
        created_by=owner,
        workspace=team,
        published_run=PublishedRun.objects.create_with_version(
            workflow=Workflow.VIDEO_BOTS,
            published_run_id="voice",
            saved_run=published_sr,
            user=owner,
            workspace=team,
            title="Voice",
        ),
    )
    bot = livekit_agent.LivekitVoice(
        {
            "sip.trunkPhoneNumber": bi.twilio_phone_number.as_e164,
            "sip.phoneNumber": "+12025550101",
        },
        "hi",
    )
    with (
        patch.object(FunctionsPage, "get_root_pr"),
        patch.object(
            livekit_agent,
            "create_livekit_tool",
            side_effect=livekit_agent.create_livekit_tool,
        ) as create_livekit_tool,
    ):
        livekit_agent.create_run.func(bot)

    tools = {call.args[0].name for call in create_livekit_tool.call_args_list}
    assert OTHER_TOOL in tools
    assert not tools & SANDBOX_TOOLS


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
        language="bash", code="ls", mount_files=False, artifacts=None, apt_install=None
    )
    options = dict(mount_files=True, artifacts=["a", "b"], apt_install=["ffmpeg"])
    assert tool.get_request_body({"command": "ls"} | options) == (
        dict(language="bash", code="ls") | options
    )
    nulls = dict(mount_files=None, artifacts=None, apt_install=None)
    assert tool.get_request_body({"command": "ls"} | nulls) == (
        tool.get_request_body({"command": "ls"})
    )


def test_bash_tool_mounts_files_only_when_asked_to(owner, team):
    tool = _bash_tool(_make_run(owner, team))
    params = tool.spec_parameters
    assert params["required"] == ["command"]
    assert params["properties"]["mount_files"]["default"] is False
    for given, mounted in (
        ({}, False),
        ({"mount_files": None}, False),
        ({"mount_files": False}, False),
        ({"mount_files": True}, True),
    ):
        body = tool.get_request_body({"command": "ls"} | given)
        assert body["mount_files"] is mounted


def test_bash_tool_mounts_only_the_artifacts_it_is_given(owner, team):
    # also in the run that made one
    create = CreateArtifactLLMTool(None, {}).bind(workspace=team, current_user=owner)
    id = create.call(title="New Year")["artifact_id"]
    tool = _bash_tool(_make_run(owner, team))
    for given, mounted in ((None, None), ([], None), (["b"], ["b"]), ([id], [id])):
        body = tool.get_request_body({"command": "ls", "artifacts": given})
        assert body["artifacts"] == mounted


def test_bash_tool_links_to_its_own_run(owner, team):
    """Each result is saved with a link: to the run it's from, never to an earlier one."""
    tool = _bash_tool(_make_run(owner, team)).bind(
        saved_run=_make_run(owner, team),
        workspace=team,
        current_user=owner,
        request_model=VideoBotsPage.RequestModel,
        response_model=VideoBotsPage.ResponseModel,
        state={},
        trigger=FunctionTrigger.prompt,
    )
    function = tool.fn_sr
    function.get_app_url.return_value = "https://function"

    def make_run(**kwargs) -> SavedRun:
        run = _make_run(owner, team, workflow=Workflow.FUNCTIONS, **kwargs)
        run.wait_for_celery_result = MagicMock()
        return run

    run = make_run()
    function.submit_api_call.return_value = (None, run)
    tool.call(command="ls")
    assert tool.get_url() == run.get_app_url()

    # didn't start
    function.submit_api_call.side_effect = UserError("Out of credits")
    with pytest.raises(UserError, match="Out of credits"):
        tool.call(command="ls")
    assert tool.get_url() == "https://function"

    # started, then failed
    failed_run = make_run(error_msg="Timed out")
    function.submit_api_call.side_effect = None
    function.submit_api_call.return_value = (None, failed_run)
    with pytest.raises(UserError, match="Timed out"):
        tool.call(command="ls")
    assert tool.get_url() == failed_run.get_app_url() != run.get_app_url()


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


def _get_tools(sr: SavedRun, *names: str, urls=()) -> dict[str, BaseLLMTool]:
    """The tools a Copilot run gives its model, of the ones turned on in it."""
    page = VideoBotsPage(user=AppUser.objects.get(uid=sr.uid))
    page.current_sr = sr
    page.current_workspace = sr.workspace
    gui.session_state.clear()
    gui.session_state["functions"] = [
        {"trigger": "prompt", "url": url} for url in [*map(_tool_url, names), *urls]
    ]
    with patch.object(FunctionsPage, "get_root_pr"):
        return page.get_current_llm_tools()


def _tool_url(name: str) -> str:
    path_params = dict(toolkit_slug="inbuilt", tool_slug=name)
    return get_app_route_url(tool_page, path_params=path_params)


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
