import base64
import hashlib
import json
import re
import time
from collections import defaultdict
from unittest.mock import AsyncMock, MagicMock, patch
from urllib.parse import quote, urlencode

import pytest
import yarl
from modal.exception import (
    ConflictError,
    InvalidError,
    NotFoundError,
    ServiceError,
)
from starlette.testclient import TestClient

import gooey_gui as gui
from ai_models.models import AIModelSpec
from app_users.models import AppUser
from auth import auth_backend
from bots.models import PublishedRun, SavedRun, Workflow
from bots.models.workflow import WorkflowAccessLevel
from daras_ai_v2 import settings
from daras_ai_v2.exceptions import UserError
from daras_ai_v2.harness import llm_loop
from artifacts import links as artifact_links
from artifacts import volumes as artifact_volumes
from artifacts.permissions import (
    can_edit_artifact,
    can_share_artifact,
    can_view_artifact,
    get_findable_artifacts,
)
from artifacts.models import Artifact
from functions import sandbox_tools
from functions.composio_tools import render_tool_search_dialog
from functions.inbuilt_tools import get_inbuilt_tools
from functions.sandbox_tools import (
    BashLLMTool,
    CreateArtifactLLMTool,
    ListArtifactsLLMTool,
    UpdateArtifactLLMTool,
)
from gooey_gui.core.renderer import NestingCtx, RenderTreeNode
from gooey_gui.core.state import threadlocal
from recipes.Functions import FunctionsPage
from recipes.VideoBots import VideoBotsPage
from routers.api import create_new_run
from server import app
from workspaces.models import Workspace, WorkspaceMembership, WorkspaceRole

client = TestClient(app)


@pytest.fixture
def volumes():
    """Each artifact's volume, by artifact id."""
    volumes = defaultdict(MagicMock)
    with patch.object(artifact_volumes, "get_volume", side_effect=volumes.__getitem__):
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
    """Who can view and edit it at each sharing level; its creator and admins always can."""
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
            view=(1, 1, 0, 0, 0), edit=(1, 1, 0, 0, 0), share=(1, 1, 0, 0, 0)
        ),
        (view_only, False): dict(
            view=(1, 1, 1, 0, 0), edit=(1, 1, 0, 0, 0), share=(1, 1, 0, 0, 0)
        ),
        (editable, False): dict(
            view=(1, 1, 1, 0, 0), edit=(1, 1, 1, 0, 0), share=(1, 1, 0, 0, 0)
        ),
        # anyone with the link views it; editing still follows the workspace's level
        (private, True): dict(
            view=(1, 1, 1, 1, 1), edit=(1, 1, 0, 0, 0), share=(1, 1, 0, 0, 0)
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
            view=tuple(int(can_view_artifact(artifact, user)) for user in users),
            edit=tuple(int(can_edit_artifact(artifact, user)) for user in users),
            share=tuple(int(can_share_artifact(artifact, user)) for user in users),
        )
        assert actual == rights, (workspace_access, public)


def test_removed_member_loses_access(owner, team):
    """Even to what they created, at the level that lets every member edit it."""
    member = AppUser.objects.create(uid="member_uid", is_anonymous=False)
    membership = WorkspaceMembership.objects.create(workspace=team, user=member)
    artifacts = [
        Artifact.objects.create(
            workspace=team,
            created_by=creator,
            workspace_access=WorkflowAccessLevel.EDIT,
        )
        for creator in (owner, member)
    ]
    for artifact in artifacts:
        assert can_view_artifact(artifact, member)
        assert can_edit_artifact(artifact, member)

    membership.delete()
    # soft-deleted: the row is still there
    assert WorkspaceMembership.all_objects.get(id=membership.id).deleted
    for artifact in artifacts:
        assert not can_view_artifact(artifact, member)
        assert not can_edit_artifact(artifact, member)
        # nor when the creator's own access is all that's left
        artifact.workspace_access = WorkflowAccessLevel.VIEW_ONLY
        assert not can_view_artifact(artifact, member)
        assert not can_edit_artifact(artifact, member)


def test_disabled_user_only_views_public_artifacts(owner, team):
    creator = AppUser.objects.create(uid="creator_uid", is_anonymous=False)
    member = AppUser.objects.create(uid="member_uid", is_anonymous=False)
    for user in (creator, member):
        WorkspaceMembership.objects.create(workspace=team, user=user)
    artifact = Artifact.objects.create(
        workspace=team, created_by=creator, workspace_access=WorkflowAccessLevel.EDIT
    )
    users = (creator, owner, member)
    for user in users:
        assert can_edit_artifact(artifact, user)
        assert get_findable_artifacts(user, team).exists()
        user.is_disabled = True
        assert not get_findable_artifacts(user, team).exists()

    for workspace_access in (
        WorkflowAccessLevel.VIEW_ONLY,
        WorkflowAccessLevel.FIND_AND_VIEW,
        WorkflowAccessLevel.EDIT,
    ):
        artifact.workspace_access = workspace_access
        for public_access, may_view in (
            (WorkflowAccessLevel.VIEW_ONLY, False),
            (WorkflowAccessLevel.FIND_AND_VIEW, True),
        ):
            artifact.public_access = public_access
            for user in users:
                assert can_view_artifact(artifact, user) == may_view
                assert not can_edit_artifact(artifact, user)


def test_create_artifact(artifacts_domain, owner, team):
    tool = CreateArtifactLLMTool(None, {}).bind(workspace=team, current_user=owner)
    result = tool.call(title="New Year")
    artifact = Artifact.objects.get()
    assert (artifact.title, artifact.workspace) == ("New Year", team)
    assert artifact.created_by == owner
    assert result == dict(
        success=True,
        artifact_id=artifact.artifact_id,
        artifact_url=f"https://new-year-{artifact.artifact_id}.artifacts.example/",
        artifact_files=artifact.volume_mount_path(),
    )
    assert artifact.description == ""
    # private: its link only opens for whoever may view it
    assert artifact.public_access == WorkflowAccessLevel.VIEW_ONLY
    assert artifact.workspace_access == WorkflowAccessLevel.VIEW_ONLY

    result = tool.call(title="Menu", description=" What we serve. ")
    artifact = Artifact.objects.get(artifact_id=result["artifact_id"])
    assert artifact.description == "What we serve."


def test_list_artifacts_finds_what_its_user_may_find(artifacts_domain, owner, team):
    creator = AppUser.objects.create(uid="creator_uid", is_anonymous=False)
    member = AppUser.objects.create(uid="member_uid", is_anonymous=False)
    outsider = AppUser.objects.create(uid="outsider_uid", is_anonymous=False)
    # even with a membership, as in a workspace of their own
    anonymous = AppUser.objects.create(uid="anonymous_uid", is_anonymous=True)
    for user in (creator, member, anonymous):
        WorkspaceMembership.objects.create(workspace=team, user=user)
    other_team = Workspace.objects.create(created_by=owner, name="other")

    def make(title, workspace_access, workspace=team, **kwargs):
        return Artifact.objects.create(
            workspace=workspace,
            created_by=creator,
            title=title,
            workspace_access=workspace_access,
            **kwargs,
        )

    private = make(
        "Private Plans", WorkflowAccessLevel.VIEW_ONLY, description="For the Bakery"
    )
    viewable = make("Public Plans", WorkflowAccessLevel.FIND_AND_VIEW)
    editable = make("Menu", WorkflowAccessLevel.EDIT)
    elsewhere = make(
        "Other Plans",
        WorkflowAccessLevel.EDIT,
        workspace=other_team,
        public_access=WorkflowAccessLevel.FIND_AND_VIEW,
    )

    def find(user, **kwargs) -> dict[str, bool]:
        """Whether they may edit each one, by title."""
        tool = ListArtifactsLLMTool(None, {}).bind(workspace=team, current_user=user)
        return {a["title"]: a["can_edit"] for a in tool.call(**kwargs)["artifacts"]}

    # the latest first
    assert list(find(owner)) == ["Menu", "Public Plans", "Private Plans"]
    assert find(owner) == find(creator)
    assert set(find(owner).values()) == {True}
    assert find(member) == {"Menu": True, "Public Plans": False}
    for user in (outsider, anonymous, None):
        assert find(user) == {}

    assert list(find(owner, query=" plans ")) == ["Public Plans", "Private Plans"]
    assert list(find(member, query="plans")) == ["Public Plans"]
    assert list(find(owner, query="bakery")) == ["Private Plans"]
    assert find(member, query="bakery") == {}
    assert list(find(owner, query=private.artifact_id)) == ["Private Plans"]
    assert find(member, query=private.artifact_id) == {}
    assert find(owner, query=elsewhere.artifact_id) == {}
    # an id only as a whole
    assert find(owner, query=editable.artifact_id[:-1]) == {}
    assert len(find(owner, query=None)) == len(find(owner, query="")) == 3

    tool = ListArtifactsLLMTool(None, {}).bind(workspace=team, current_user=member)
    assert tool.call(query="public") == dict(
        artifacts=[
            dict(
                artifact_id=viewable.artifact_id,
                title="Public Plans",
                description="",
                workspace_access="view",
                public_access=False,
                artifact_url=viewable.get_app_url(),
                can_edit=False,
                can_share=False,
                updated_at=viewable.updated_at.isoformat(),
            )
        ]
    )


def test_list_artifacts_says_how_each_is_shared(artifacts_domain, owner, team):
    member = AppUser.objects.create(uid="member_uid", is_anonymous=False)
    WorkspaceMembership.objects.create(workspace=team, user=member)
    private, public = WorkflowAccessLevel.VIEW_ONLY, WorkflowAccessLevel.FIND_AND_VIEW
    for title, created_by, workspace_access, public_access in (
        ("a", owner, WorkflowAccessLevel.VIEW_ONLY, public),
        ("b", owner, WorkflowAccessLevel.FIND_AND_VIEW, private),
        ("c", owner, WorkflowAccessLevel.EDIT, public),
        ("d", member, WorkflowAccessLevel.VIEW_ONLY, private),
        # deprecated: members view it
        ("e", owner, WorkflowAccessLevel.INTERNAL, private),
    ):
        Artifact.objects.create(
            workspace=team,
            created_by=created_by,
            title=title,
            workspace_access=workspace_access,
            public_access=public_access,
        )

    def find(user) -> dict[str, tuple]:
        tool = ListArtifactsLLMTool(None, {}).bind(workspace=team, current_user=user)
        return {
            a["title"]: (
                a["workspace_access"],
                a["public_access"],
                a["can_edit"],
                a["can_share"],
            )
            for a in tool.call()["artifacts"]
        }

    assert find(owner) == {
        "a": ("private", True, True, True),
        "b": ("view", False, True, True),
        "c": ("edit", True, True, True),
        "d": ("private", False, True, True),
        "e": ("view", False, True, True),
    }
    assert find(member) == {
        "b": ("view", False, False, False),
        "c": ("edit", True, True, False),
        "d": ("private", False, True, True),
        "e": ("view", False, False, False),
    }


@pytest.mark.parametrize(
    "arguments, changed",
    [
        (dict(title=" Bakery "), dict(title="Bakery")),
        (dict(description=" Our bread. "), dict(description="Our bread.")),
        (dict(description=""), dict(description="")),
        (dict(workspace_access="private"), dict(workspace_access=1)),
        (dict(workspace_access="view"), dict(workspace_access=2)),
        (dict(workspace_access="edit"), dict(workspace_access=4)),
        (dict(public_access=True), dict(public_access=2)),
        (dict(public_access=False), dict(public_access=1)),
        (
            dict(
                title="Bakery",
                description="Our bread.",
                workspace_access="edit",
                public_access=True,
            ),
            dict(
                title="Bakery",
                description="Our bread.",
                workspace_access=4,
                public_access=2,
            ),
        ),
        # null leaves it alone
        (
            dict(
                title="Bakery",
                description=None,
                workspace_access=None,
                public_access=None,
            ),
            dict(title="Bakery"),
        ),
    ],
)
def test_update_artifact_changes_only_what_it_is_given(
    artifacts_domain, owner, team, arguments, changed
):
    artifact = Artifact.objects.create(
        workspace=team,
        created_by=owner,
        title="Menu",
        description="What we serve.",
        workspace_access=WorkflowAccessLevel.FIND_AND_VIEW,
        public_access=WorkflowAccessLevel.FIND_AND_VIEW,
    )
    before = _get_fields(artifact)
    # changed elsewhere in the meantime: only its own fields are saved
    parent = Artifact.objects.create(workspace=team, created_by=owner)
    get_viewable_artifact = sandbox_tools.get_viewable_artifact

    def get_then_change(*args):
        found = get_viewable_artifact(*args)
        Artifact.objects.filter(id=artifact.id).update(parent=parent)
        return found

    with patch.object(sandbox_tools, "get_viewable_artifact", get_then_change):
        result = _update(owner, artifact, **arguments)

    updated_at = artifact.updated_at
    artifact.refresh_from_db()
    assert _get_fields(artifact) == before | changed
    assert artifact.parent == parent
    assert artifact.updated_at > updated_at
    assert result == dict(
        artifact_id=artifact.artifact_id,
        title=artifact.title,
        description=artifact.description,
        workspace_access={1: "private", 2: "view", 4: "edit"}[
            artifact.workspace_access
        ],
        public_access=artifact.public_access == 2,
        artifact_url=artifact.get_app_url(),
    )


def test_failed_update_changes_nothing(artifacts_domain, owner, team):
    """And the run goes on, with an error for the model."""
    member = AppUser.objects.create(uid="member_uid", is_anonymous=False)
    WorkspaceMembership.objects.create(workspace=team, user=member)
    artifact = Artifact.objects.create(
        workspace=team,
        created_by=owner,
        title="Menu",
        workspace_access=WorkflowAccessLevel.FIND_AND_VIEW,
    )
    before = _get_fields(artifact)
    for user, wrong, error in (
        (member, {}, "You can view this artifact, but not edit it."),
        (owner, dict(title=5), ""),
        (owner, dict(description=["a"]), ""),
        (owner, dict(workspace_access="public"), ""),
        (owner, dict(workspace_access=["view"]), ""),
    ):
        tool = UpdateArtifactLLMTool(None, {}).bind(workspace=team, current_user=user)
        arguments = dict(artifact_id=artifact.artifact_id, title="Bakery") | wrong
        function = dict(name=tool.name, arguments=json.dumps(arguments))
        entry = dict(role="assistant", content="Hi")
        streams = [
            iter([[entry | dict(tool_calls=[dict(id="1", function=function)])]]),
            iter([[entry]]),
        ]
        response = VideoBotsPage.ResponseModel.model_construct(final_prompt=[{}])
        with patch("daras_ai_v2.harness.run_language_model", side_effect=streams):
            list(
                llm_loop(
                    request=VideoBotsPage.RequestModel(num_outputs=1),
                    response=response,
                    model=AIModelSpec(name="m", label="M"),
                    tools_by_name={tool.name: tool},
                )
            )
        _, _, result, answer = response.final_prompt
        message = json.loads(result["content"])["error"]
        assert message == error if error else message, wrong
        assert answer["content"] == "Hi"
        artifact.refresh_from_db()
        assert _get_fields(artifact) == before, wrong


def test_update_artifact_is_public_only_if_it_says_true(artifacts_domain, owner, team):
    artifact = Artifact.objects.create(workspace=team, created_by=owner)
    # each of these would count as true
    for public_access in ("false", 1):
        assert not _update(owner, artifact, public_access=public_access)[
            "public_access"
        ]
        artifact.refresh_from_db()
        assert artifact.public_access == WorkflowAccessLevel.VIEW_ONLY


def test_update_artifact_needs_the_right_access(artifacts_domain, owner, team):
    creator = AppUser.objects.create(uid="creator_uid", is_anonymous=False)
    admin = AppUser.objects.create(uid="admin_uid", is_anonymous=False)
    member = AppUser.objects.create(uid="member_uid", is_anonymous=False)
    outsider = AppUser.objects.create(uid="outsider_uid", is_anonymous=False)
    disabled = AppUser.objects.create(
        uid="disabled_uid", is_anonymous=False, is_disabled=True
    )
    for user in (creator, member, disabled):
        WorkspaceMembership.objects.create(workspace=team, user=user)
    WorkspaceMembership.objects.create(
        workspace=team, user=admin, role=WorkspaceRole.ADMIN
    )
    title = dict(title="Bakery")
    not_found = "not found in this workspace, or you don't have access"
    not_editor = "not edit it"
    not_sharer = "Only its creator and the workspace's admins"
    private, view, edit = (
        WorkflowAccessLevel.VIEW_ONLY,
        WorkflowAccessLevel.FIND_AND_VIEW,
        WorkflowAccessLevel.EDIT,
    )
    #   (user, workspace_access, public_access, error for the text, for the permissions)
    for user, workspace_access, public_access, text_error, access_error in (
        (creator, private, private, None, None),
        (owner, private, private, None, None),
        (admin, private, private, None, None),
        (member, private, private, not_found, not_found),
        (member, view, private, not_editor, not_editor),
        (member, edit, private, None, not_sharer),
        (outsider, edit, private, not_found, not_found),
        (outsider, edit, view, not_editor, not_editor),
        (disabled, edit, private, not_found, not_found),
        (disabled, edit, view, not_editor, not_editor),
        (None, edit, private, not_found, not_found),
        (None, edit, view, not_editor, not_editor),
    ):
        case = (user and user.uid, workspace_access, public_access)
        for arguments, error in (
            ({}, text_error),
            (title, text_error),
            (dict(description="Our bread."), text_error),
            (dict(workspace_access="edit"), access_error),
            (dict(public_access=True), access_error),
            # one part that isn't allowed, and none of it is done
            (title | dict(public_access=True), access_error),
        ):
            artifact = Artifact.objects.create(
                workspace=team,
                created_by=creator,
                workspace_access=workspace_access,
                public_access=public_access,
            )
            before = _get_fields(artifact)
            if error:
                with pytest.raises(UserError, match=error):
                    _update(user, artifact, **arguments)
                changes = {}
            else:
                _update(user, artifact, **arguments)
                saved = dict(workspace_access=edit, public_access=view)
                changes = {k: saved.get(k, v) for k, v in arguments.items()}
            artifact.refresh_from_db()
            assert _get_fields(artifact) == before | changes, case


@pytest.mark.parametrize(
    "tool_cls",
    [BashLLMTool, CreateArtifactLLMTool, ListArtifactsLLMTool, UpdateArtifactLLMTool],
)
def test_arguments_have_plain_types(tool_cls):
    """Not every provider takes a list of types, or null in an enum."""
    with patch.object(FunctionsPage, "get_root_pr"):
        tool = tool_cls(None, {})
    for name, schema in tool.spec_parameters["properties"].items():
        assert isinstance(schema["type"], str), name
        assert None not in schema.get("enum", []), name
    # instead, so that OpenAI's models can leave arguments out
    assert tool.spec_openai_responses["strict"] is False


def test_null_is_as_if_left_out(artifacts_domain, owner, team):
    context = dict(workspace=team, current_user=owner)
    create = CreateArtifactLLMTool(None, {}).bind(**context)
    id = create.call(title="Menu", description=None)["artifact_id"]
    assert Artifact.objects.get(artifact_id=id).description == ""

    find = ListArtifactsLLMTool(None, {}).bind(**context)
    assert find.call(query=None) == find.call()
    assert len(find.call()["artifacts"]) == 1


def test_failed_call_has_no_link(artifacts_domain, owner, team):
    """A turn uses one instance for all its calls, and saves each with its link."""
    artifact = Artifact.objects.create(workspace=team, created_by=owner, title="Menu")
    tool = UpdateArtifactLLMTool(None, {}).bind(workspace=team, current_user=owner)
    id = artifact.artifact_id
    for failing in (json.dumps(dict(artifact_id=id, name="Cafe")), "{"):
        assert "error" not in json.loads(
            tool.call_json(json.dumps(dict(artifact_id=id, title="Bakery")))
        )
        artifact.refresh_from_db()
        assert tool.get_url() == artifact.get_app_url()

        assert "error" in json.loads(tool.call_json(failing))
        assert tool.get_url() == ""

    tool.call_json(json.dumps(dict(artifact_id=id, title="Bakery")))
    with pytest.raises(UserError):
        tool.call_json(json.dumps(dict(artifact_id="unknown", title="Cafe")))
    assert tool.get_url() == ""


@pytest.mark.parametrize("is_member", [True, False])
def test_voice_deployment_uses_its_own_workspace(
    artifacts_domain, owner, team, is_member
):
    """Not that of the workflow it's a copy of, whose saved run a copy keeps."""
    original = PublishedRun.objects.create_with_version(
        workflow=Workflow.VIDEO_BOTS,
        published_run_id="original",
        saved_run=SavedRun.objects.create(
            workflow=Workflow.VIDEO_BOTS, run_id="run", uid=owner.uid, workspace=team
        ),
        user=owner,
        workspace=team,
        title="Copilot",
        public_access=WorkflowAccessLevel.FIND_AND_VIEW,
    )
    deployer = AppUser.objects.create(uid="deployer_uid", is_anonymous=False)
    deployment_team, other_team = [
        Workspace.objects.create(created_by=deployer, name=name)
        for name in ("deployment", "other")
    ]
    WorkspaceMembership.objects.create(workspace=other_team, user=deployer)
    if is_member:
        WorkspaceMembership.objects.create(workspace=deployment_team, user=deployer)
    copy = original.duplicate(
        user=deployer, workspace=deployment_team, title="Copy", notes=""
    )

    # as livekit_agent.py does
    page, sr = create_new_run(
        page_cls=VideoBotsPage,
        query_params=dict(example_id=copy.published_run_id),
        current_user=deployer,
        workspace=deployment_team,
        request_body={},
        surface=SavedRun.Surface.deployment,
    )
    with patch.object(FunctionsPage, "get_root_pr"):
        create, find, update, bash = [
            page.bind_tool(tool_cls(None, {}))
            for tool_cls in (
                CreateArtifactLLMTool,
                ListArtifactsLLMTool,
                UpdateArtifactLLMTool,
                BashLLMTool,
            )
        ]

    # if they've left it, one that they're still in
    expected = deployment_team if is_member else other_team
    for tool in (create, find, update, bash):
        assert tool.workspace == expected, tool.name
    assert sr.workspace == expected
    id = create.call(title="Menu")["artifact_id"]
    artifact = Artifact.objects.get(artifact_id=id)
    assert artifact.workspace == expected
    assert artifact.created_by == deployer
    assert [each["artifact_id"] for each in find.call()["artifacts"]] == [id]
    assert update.call(artifact_id=id, title="Bakery")["title"] == "Bakery"


def test_update_artifact_only_in_its_workspace(artifacts_domain, owner, team):
    """Not even one of their own, or a public one; with the error for one that isn't there."""
    other_team = Workspace.objects.create(created_by=owner, name="other")
    WorkspaceMembership.objects.update_or_create(
        workspace=other_team, user=owner, defaults=dict(role=WorkspaceRole.OWNER)
    )
    artifact = Artifact.objects.create(
        workspace=other_team,
        created_by=owner,
        public_access=WorkflowAccessLevel.FIND_AND_VIEW,
    )
    tool = UpdateArtifactLLMTool(None, {}).bind(workspace=team, current_user=owner)
    errors = set()
    for id in (artifact.artifact_id, "nope"):
        with pytest.raises(UserError) as exc_info:
            tool.call(artifact_id=id, title="Bakery")
        errors.add(str(exc_info.value).replace(id, ""))
    assert len(errors) == 1
    artifact.refresh_from_db()
    assert artifact.title == ""


def test_update_artifact_link_and_access_follow(artifacts_domain, owner, team):
    member = AppUser.objects.create(uid="member_uid", is_anonymous=False)
    WorkspaceMembership.objects.create(workspace=team, user=member)
    artifact = Artifact.objects.create(workspace=team, created_by=owner, title="Menu")
    old_label = _label(artifact.get_app_url())

    result = _update(owner, artifact, title="Bakery", public_access=True)
    label = _label(result["artifact_url"])
    assert label == f"bakery-{artifact.artifact_id}"
    # the old link keeps working
    for each in (label, old_label):
        assert _get_file(each).status_code == 200

    _update(owner, artifact, workspace_access="view", public_access=False)
    assert _get_file(label).status_code == 404
    # logging in from the old link goes back to it
    response = _get_as(member, _authorize_path(old_label))
    assert response.status_code == 302
    callback_url = yarl.URL(response.headers["location"])
    assert str(callback_url.with_query(None)) == _callback_url(old_label)
    response = _exchange(callback_url.query["code"], old_label)
    access_token = response.json()["access_token"]
    for each in (label, old_label):
        assert _get_file(each, access_token).status_code == 200

    # private again: what's been given out opens nothing, but for whoever still may
    owner_access_token = _get_access_token(artifact, owner)
    _update(owner, artifact, workspace_access="private")
    for each in (label, old_label):
        assert _get_file(each, access_token).status_code == 404
        assert _get_file(each, owner_access_token).status_code == 200


def _update(user: AppUser | None, artifact: Artifact, **arguments) -> dict:
    tool = UpdateArtifactLLMTool(None, {}).bind(
        workspace=artifact.workspace, current_user=user
    )
    return tool.call(artifact_id=artifact.artifact_id, **arguments)


def _get_fields(artifact: Artifact) -> dict:
    fields = ("title", "description", "workspace_access", "public_access")
    return {field: getattr(artifact, field) for field in fields}


def test_list_artifacts_says_when_there_are_more(artifacts_domain, owner, team):
    tool = ListArtifactsLLMTool(None, {}).bind(workspace=team, current_user=owner)
    for i in range(20):
        Artifact.objects.create(workspace=team, created_by=owner, title=f"Site {i}")
    result = tool.call()
    assert len(result["artifacts"]) == 20
    assert "note" not in result

    Artifact.objects.create(workspace=team, created_by=owner, title="Newest")
    result = tool.call()
    assert len(result["artifacts"]) == 20
    assert result["artifacts"][0]["title"] == "Newest"
    assert "query" in result["note"]
    assert "note" not in tool.call(query="newest")


def test_list_artifacts_queries_dont_grow(
    artifacts_domain, owner, team, django_assert_num_queries
):
    member = AppUser.objects.create(uid="member_uid", is_anonymous=False)
    admin = AppUser.objects.create(uid="admin_uid", is_anonymous=False)
    WorkspaceMembership.objects.create(workspace=team, user=member)
    WorkspaceMembership.objects.create(
        workspace=team, user=admin, role=WorkspaceRole.ADMIN
    )

    def make(count: int):
        for _ in range(count):
            Artifact.objects.create(
                workspace=team,
                created_by=owner,
                workspace_access=WorkflowAccessLevel.FIND_AND_VIEW,
            )

    def check(count: int):
        for user, may_edit in ((member, False), (admin, True)):
            tool = ListArtifactsLLMTool(None, {}).bind(
                workspace=team, current_user=user
            )
            # the membership twice, and the artifacts
            with django_assert_num_queries(3):
                artifacts = tool.call()["artifacts"]
            assert len(artifacts) == count
            for artifact in artifacts:
                assert artifact["can_edit"] == artifact["can_share"] == may_edit

    make(1)
    check(1)
    make(19)
    check(20)


@pytest.mark.parametrize(
    "name", ["create_artifact", "list_artifacts", "update_artifact"]
)
def test_artifact_tools_are_picked_as_bash_is(transactional_db, name):
    path = f"/tools/inbuilt/{name}"
    state = dict(functions=[dict(url=settings.APP_BASE_URL + path, trigger="prompt")])
    with patch.object(settings, "COMPOSIO_API_KEY", ""):
        assert [tool.name for tool in get_inbuilt_tools(state)] == [name]
        for query in ("", "bash", "website", "artifact"):
            picker = _render_tool_picker(query)
            for tool_name in ("bash", name):
                assert f"inbuilt_tool:inbuilt/{tool_name}" in picker, query
        assert "inbuilt_tool:inbuilt" not in _render_tool_picker("consent")
    assert client.get(path).status_code == 200


def _render_tool_picker(query: str) -> str:
    """What searching for a tool to add to an agent shows, with the toolkit open."""
    gui.set_session_state({"inbuilt_toolkit:inbuilt": True})
    root = RenderTreeNode("root")
    with (
        patch.object(threadlocal, "styles", {}, create=True),
        patch.object(gui, "text_input", return_value=query),
        NestingCtx(root),
    ):
        render_tool_search_dialog(set())
    return str(root.to_dict())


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
        return artifact_volumes.get_sandbox_volumes(list(ids), user, workspace)

    def read_only(artifact_id):
        return volumes[artifact_id].with_mount_options(read_only=True)

    assert mounts(owner) == {}
    # the model may repeat one
    assert mounts(owner, private, private) == mounts(owner, private)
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

    # without a user, or with a disabled one, only public ones, as for anyone
    owner.is_disabled = True
    for user in (None, owner):
        assert mounts(user, public) == {f"/artifacts/{public}/": read_only(public)}
        for artifact_id in (private, viewable, editable):
            with pytest.raises(UserError, match="not found in this workspace"):
                mounts(user, artifact_id)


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
    label = _label(artifact.get_app_url())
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
    label = _label(Artifact(title=title, artifact_id="nbmn586cdj49").get_app_url())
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


def test_deleted_workspace_serves_nothing_until_restored(private_artifact, owner, team):
    public = Artifact.objects.create(
        workspace=team,
        created_by=owner,
        public_access=WorkflowAccessLevel.FIND_AND_VIEW,
    )
    token = _get_access_token(private_artifact, owner)
    unused_code = _get_code(private_artifact, owner)

    def get_files():
        return [
            _get_file(public.artifact_id),
            _get_file(f"title-{public.artifact_id}"),
            _get_file(private_artifact.artifact_id, token),
        ]

    def authorize(artifact: Artifact) -> int:
        path = _authorize_path(artifact.artifact_id)
        return _get_as(owner, path).status_code

    assert [response.status_code for response in get_files()] == [200] * 3

    team.delete()
    unknown = _get_file("unknown")
    assert unknown.status_code == 404
    for response in [
        *get_files(),
        # logging in can't help, so it isn't offered
        _get_file(private_artifact.artifact_id),
        # got before the deletion
        _get_file(
            private_artifact.artifact_id,
            _exchange(unused_code, private_artifact.artifact_id).json()["access_token"],
        ),
    ]:
        assert response.status_code == 404
        assert response.json() == unknown.json()
    assert authorize(public) == authorize(private_artifact) == 404

    team.undelete()
    assert [response.status_code for response in get_files()] == [200] * 3
    assert authorize(public) == authorize(private_artifact) == 302


def test_deleted_workspace_gives_no_access(volumes, owner, team):
    """Not even to its owner, who made them."""
    for public_access in (
        WorkflowAccessLevel.VIEW_ONLY,
        WorkflowAccessLevel.FIND_AND_VIEW,
    ):
        Artifact.objects.create(
            workspace=team,
            created_by=owner,
            workspace_access=WorkflowAccessLevel.EDIT,
            public_access=public_access,
        )

    def assert_access(expected: bool):
        for artifact in Artifact.objects.all():
            # loaded anew, as a deleted one is too
            assert artifact.workspace == team
            for can in (can_view_artifact, can_edit_artifact, can_share_artifact):
                assert can(artifact, owner) == expected, can
        assert get_findable_artifacts(owner, team).exists() == expected

    assert_access(True)
    team.delete()
    assert_access(False)
    for artifact in Artifact.objects.all():
        with pytest.raises(UserError, match="not found in this workspace"):
            artifact_volumes.get_sandbox_volumes([artifact.artifact_id], owner, team)
    assert not volumes

    team.undelete()
    assert_access(True)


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
    # Modal's API, so that this goes through its event loop as the real request does
    get_file = AsyncMock(return_value=MagicMock(get_urls=["https://m/1"]))
    modal_client = MagicMock()
    modal_client.stub.VolumeGetFile2 = get_file
    with (
        patch.object(artifact_volumes, "get_volume_id", return_value="vo-1"),
        patch("modal.client._Client.from_env", AsyncMock(return_value=modal_client)),
    ):
        assert artifact_volumes.get_download_urls(artifact, "a/b.js") == ["https://m/1"]
        (request,) = get_file.await_args.args
        assert (request.volume_id, request.path) == ("vo-1", "a/b.js")
        for path in (".git/HEAD", "a/.git/config", "a/../.git/HEAD"):
            assert artifact_volumes.get_download_urls(artifact, path) is None
        get_file.assert_awaited_once()

        get_file.side_effect = NotFoundError("no such file")
        assert artifact_volumes.get_download_urls(artifact, "nope.js") is None
        # a folder, then a failure that isn't about the file
        for error in (InvalidError("is a folder"), ConflictError("is a folder")):
            get_file.side_effect = error
            assert artifact_volumes.get_download_urls(artifact, "a") is None
        get_file.side_effect = ServiceError("unavailable")
        with pytest.raises(ServiceError):
            artifact_volumes.get_download_urls(artifact, "a")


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
