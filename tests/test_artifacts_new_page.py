"""An artifact made from /new, end to end: only the model's replies are faked."""

import json
import uuid
from unittest.mock import patch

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
from files.models import Artifact
from server import app

client = TestClient(app)


@pytest.fixture
def builder(transactional_db, force_authentication):
    """A configured Builder deployment, whose runs do execute (Celery is eager in tests)."""
    bi = BotIntegration.objects.create(
        platform=Platform.WEB,
        name="builder",
        published_run=_make_builder_pr(force_authentication),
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
    assert builder_sr.artifact == artifact

    # the tool gave Ask Gooey the link, and the folder to write index.html in
    artifact_url = f"https://new-year-{artifact.artifact_id}.artifacts.example/"
    [tool_msg] = [m for m in builder_sr.state["final_prompt"] if m["role"] == "tool"]
    assert tool_msg["run_url"] == artifact_url
    assert json.loads(tool_msg["content"]) == {
        "success": True,
        "artifact_url": artifact_url,
        "artifact_files": artifact.sandbox_path,
    }
    # which only opens for whoever may view it
    assert artifact.public_access == WorkflowAccessLevel.VIEW_ONLY

    # the person stays in the chat, where the reply has the link
    assert artifact_url in builder_sr.state["output_text"][0]
    assert not builder_sr.redirect_url
    r = client.post(str(chat_path), json={}, follow_redirects=False)
    assert r.status_code == 200, r.text
    assert artifact_url in r.text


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


def _make_builder_pr(user: AppUser) -> PublishedRun:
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
        state={"selected_model": model.name},
    )
    return PublishedRun.objects.create_with_version(
        workflow=Workflow.VIDEO_BOTS,
        published_run_id=uuid.uuid4().hex[:12],
        saved_run=sr,
        user=user,
        workspace=workspace,
        title="builder",
    )
