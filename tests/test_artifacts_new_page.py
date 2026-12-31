"""An artifact made from /new, end to end: only the model's replies are faked."""

import json
import uuid
from unittest.mock import MagicMock, patch

import pytest
from furl import furl
from starlette.testclient import TestClient

from ai_models.models import AIModelSpec
from app_users.models import AppUser
from bots.models import (
    BotIntegration,
    Platform,
    PublishedRun,
    SavedRun,
    Workflow,
)
from bots.models.workflow import WorkflowAccessLevel
from daras_ai_v2 import harness
from daras_ai_v2.fastapi_tricks import get_app_route_url
from artifacts import volumes as artifact_volumes
from artifacts.models import Artifact
from functions.sandbox_tools import BashLLMTool
from recipes.Functions import FunctionsPage
from routers.root import tool_page
from server import app
from workspaces.models import Workspace, WorkspaceMembership, WorkspaceRole

client = TestClient(app)


@pytest.fixture
def builder(transactional_db, force_authentication):
    """A configured Builder deployment, whose runs do execute (Celery is eager in tests)."""
    bi = BotIntegration.objects.create(
        platform=Platform.WEB,
        name="builder",
        published_run=_make_agent(
            force_authentication,
            functions=[_tool_function("create_artifact", "Create Artifact")],
        ),
    )
    with (
        patch("daras_ai_v2.settings.GOOEY_BUILDER_INTEGRATION_ID", bi.id),
        # naming the chat is a separate run, with a model of its own
        patch("daras_ai_v2.settings.CONVERSATION_TITLE_EXAMPLE_ID", ""),
        patch("daras_ai_v2.settings.ARTIFACTS_BASE_URL", "https://artifacts.example"),
    ):
        yield bi


def test_artifact_is_created_from_the_new_page(builder, force_authentication):
    user = force_authentication
    workspace = user.get_or_create_personal_workspace()[0]
    assert not Artifact.objects.exists()

    # the hero page, with its prompt box
    r = client.get("/new/")
    assert r.status_code == 200, r.text
    assert "AskGooeyNew" in r.text

    # what its prompt box sends: no workflow, and no earlier chat
    model = FakeModel()
    with patch.object(harness, "run_language_model", model):
        r = client.post(
            "/__/gooey-builder/send-message",
            json={
                "input_data": {
                    "input_prompt": "make a new year countdown website",
                    "input_images": [],
                    "input_documents": [],
                }
            },
        )
    assert r.status_code == 200, r.text

    # it leads to the chat alone, whose run finished
    chat_path = furl(r.json()).path
    assert chat_path.segments[0] == "new"
    builder_sr = SavedRun.objects.get(run_id=chat_path.segments[1].rsplit("-", 1)[-1])
    assert builder_sr.surface == SavedRun.Surface.builder_prompt
    assert (builder_sr.uid, builder_sr.workspace) == (user.uid, workspace)
    assert not (builder_sr.error_msg or builder_sr.error_type), builder_sr.error_msg
    assert not builder_sr.run_status

    # Ask Gooey was offered the tool, and called it once
    assert len(model.offered_tools) == 2
    assert "create_artifact" in model.offered_tools[0]

    artifact = Artifact.objects.get()
    assert artifact.title == "New Year"
    assert (artifact.workspace, artifact.created_by) == (workspace, user)

    # the tool gave Ask Gooey the link, and the folder to write index.html in
    artifact_url = f"https://new-year-{artifact.artifact_id}.artifacts.example/"
    [tool_msg] = [m for m in builder_sr.state["final_prompt"] if m["role"] == "tool"]
    assert tool_msg["run_url"] == artifact_url
    assert json.loads(tool_msg["content"]) == {
        "success": True,
        "artifact_id": artifact.artifact_id,
        "artifact_url": artifact_url,
        "artifact_files": artifact.volume_mount_path(),
    }
    # which only opens for whoever may view it
    assert artifact.public_access == WorkflowAccessLevel.VIEW_ONLY

    # the person stays in the chat, where the reply has the link
    assert artifact_url in builder_sr.state["output_text"][0]
    assert not builder_sr.redirect_url
    r = client.post(str(chat_path), json={}, follow_redirects=False)
    assert r.status_code == 200, r.text
    assert artifact_url in r.text


def test_follow_up_opens_the_artifact_by_its_id(builder, force_authentication):
    user = force_authentication
    workspace = user.get_or_create_personal_workspace()[0]
    made_it = _send_message(FakeModel(), "make a new year countdown website")
    artifact = Artifact.objects.get()

    follow_up = _send_message(
        _just_reply, "make it blue", builder_run_url=made_it.get_app_url()
    )
    assert follow_up != made_it
    assert follow_up.message_thread == made_it.message_thread
    assert follow_up.workspace == workspace
    # Ask Gooey finds the id in the link, in the chat's text
    assert artifact.artifact_id in json.dumps(follow_up.state["messages"])

    with patch.object(FunctionsPage, "get_root_pr"):
        bash = BashLLMTool(None, {})
    assert bash.get_request_body({"command": "ls"})["artifacts"] is None
    body = bash.get_request_body({"command": "ls", "artifacts": [artifact.artifact_id]})
    with patch.object(artifact_volumes, "get_volume", return_value="vol"):
        assert artifact_volumes.get_sandbox_volumes(
            body["artifacts"], user, follow_up.workspace
        ) == {artifact.volume_mount_path(): "vol"}

    # after switching workspaces, the chat goes on in the one they're in
    team = Workspace.objects.create(created_by=user, name="team")
    WorkspaceMembership.objects.update_or_create(
        workspace=team, user=user, defaults=dict(role=WorkspaceRole.OWNER)
    )
    # each request would load the user anew
    del user.cached_workspaces
    with patch("daras_ai_v2.gooey_builder.get_current_workspace", return_value=team):
        switched = _send_message(
            _just_reply, "and bigger", builder_run_url=follow_up.get_app_url()
        )
    assert switched.workspace == team


def test_any_agent_makes_artifacts_when_turned_on(
    transactional_db, force_authentication
):
    user = force_authentication
    team = Workspace.objects.create(created_by=user, name="team", balance=1000)
    WorkspaceMembership.objects.update_or_create(
        workspace=team, user=user, defaults=dict(role=WorkspaceRole.OWNER)
    )
    user.__dict__.pop("cached_workspaces", None)
    create = _tool_function("create_artifact", "Create Artifact")
    find = _tool_function("list_artifacts", "List Artifacts")
    agent = _make_agent(user, functions=[])

    def run(model, functions: list[dict]):
        """The tools the model was offered."""
        model = MagicMock(side_effect=model)
        with (
            patch.object(harness, "run_language_model", model),
            patch("daras_ai_v2.settings.COMPOSIO_API_KEY", ""),
        ):
            result, sr = agent.submit_api_call(
                current_user=user,
                workspace=team,
                request_body=dict(input_prompt="make a website", functions=functions),
            )
            sr.wait_for_celery_result(result)
        assert not sr.error_msg, sr.error_msg
        assert sr.workspace == team
        return {tool.name for tool in model.call_args.kwargs["tools"]}

    artifact_tools = {"create_artifact", "list_artifacts"}
    assert not run(_just_reply, []) & artifact_tools
    assert run(_just_reply, [find]) & artifact_tools == {"list_artifacts"}
    assert not Artifact.objects.exists()

    assert run(FakeModel(), [create, find]) >= artifact_tools
    artifact = Artifact.objects.get()
    assert (artifact.workspace, artifact.created_by) == (team, user)


def _send_message(model, prompt: str, **body) -> SavedRun:
    """The run that a message from the prompt box makes."""
    input_data = dict(input_prompt=prompt, input_images=[], input_documents=[])
    with patch.object(harness, "run_language_model", model):
        r = client.post(
            "/__/gooey-builder/send-message", json=dict(input_data=input_data, **body)
        )
    assert r.status_code == 200, r.text
    run_id = furl(r.json()).path.segments[1].rsplit("-", 1)[-1]
    return SavedRun.objects.get(run_id=run_id)


def _just_reply(**kwargs):
    return iter([[{"role": "assistant", "content": "Done", "finish_reason": "stop"}]])


class FakeModel:
    """Stands in for run_language_model: calls create_artifact, then replies with the link
    it finds in the tool's result."""

    def __init__(self):
        self.offered_tools: list[list[str]] = []

    def __call__(self, *, messages: list[dict], tools: list, **kwargs):
        self.offered_tools.append([tool.name for tool in tools])
        reply = {"role": "assistant", "content": "", "finish_reason": "stop"}
        if messages[-1]["role"] == "tool":
            result = json.loads(messages[-1]["content"])
            reply["content"] = f"Your website: {result.get('artifact_url')}"
        else:
            reply["tool_calls"] = [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {
                        "name": "create_artifact",
                        "arguments": json.dumps({"title": "New Year"}),
                    },
                }
            ]
        return iter([[reply]])


def _tool_function(name: str, label: str) -> dict:
    """What picking an inbuilt tool adds to an agent's `functions`."""
    url = get_app_route_url(
        tool_page, path_params=dict(toolkit_slug="inbuilt", tool_slug=name)
    )
    return dict(trigger="prompt", url=url, label=label)


def _make_agent(user: AppUser, functions: list[dict]) -> PublishedRun:
    model = AIModelSpec.objects.create(
        name="fake_builder_model",
        label="Fake Builder Model",
        model_id="fake",
        category=AIModelSpec.Categories.llm,
        llm_context_window=100_000,
    )
    workspace = user.get_or_create_personal_workspace()[0]
    sr = SavedRun.objects.create(
        workflow=Workflow.VIDEO_BOTS,
        run_id=uuid.uuid4().hex,
        uid=user.uid,
        workspace=workspace,
        state={"selected_model": model.name, "functions": functions},
    )
    return PublishedRun.objects.create_with_version(
        workflow=Workflow.VIDEO_BOTS,
        published_run_id=uuid.uuid4().hex[:12],
        saved_run=sr,
        user=user,
        workspace=workspace,
        title="builder",
    )
