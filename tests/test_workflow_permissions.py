import pytest

import gooey_gui as gui
from app_users.models import AppUser
from bots.models import BotIntegration, PublishedRun, SavedRun, WorkflowAccessLevel
from daras_ai_v2.crypto import get_random_doc_id
from daras_ai_v2.exceptions import UserError
from functions.gooey_builder_deploy_tool import DeployWorkflowLLMTool
from functions.gooey_builder_tools import get_current_builder_tools
from functions.gooey_builder_workflow_tools import (
    WORKFLOW_URL_KEY,
    FetchWorkflowStateLLMTool,
    SaveAsNewWorkflowLLMTool,
)
from recipes.VideoBots_v2 import VideoBotsPageV2
from workspaces.models import Workspace, WorkspaceMembership, WorkspaceRole
from workspaces.widgets import set_current_workspace


@pytest.fixture
def creator(transactional_db) -> AppUser:
    VideoBotsPageV2.get_root_pr()
    return _make_user("creator")


@pytest.fixture
def stranger(transactional_db) -> AppUser:
    return _make_user("stranger")


@pytest.fixture
def team(creator) -> Workspace:
    """A team that `creator` belongs to as a plain member."""
    team = Workspace(name="Team", created_by=_make_user("team-owner"), balance=0)
    team.create_with_owner()
    _join(team, creator)
    return team


def test_only_the_owner_can_change_sharing(creator, stranger):
    workspace = _personal_workspace(creator)
    pr = _make_pr(creator, workspace, public_access=WorkflowAccessLevel.FIND_AND_VIEW)
    state = {"share-modal": True, "published-run-personal-permission": "1"}

    _render(stranger, pr, state)
    pr.refresh_from_db()
    assert pr.public_access == WorkflowAccessLevel.FIND_AND_VIEW

    _render(creator, pr, state)
    pr.refresh_from_db()
    assert pr.public_access == WorkflowAccessLevel.VIEW_ONLY


def test_edit_and_delete_need_a_current_membership(creator, team):
    member, admin = _make_user("member"), _make_user("admin")
    _join(team, member)
    _join(team, admin, role=WorkspaceRole.ADMIN)
    pr = _make_pr(creator, team)

    # (can edit, can delete)
    assert _permissions(creator, pr) == (True, True)
    assert _permissions(admin, pr) == (True, True)
    assert _permissions(member, pr) == (False, False)
    pr.workspace_access = WorkflowAccessLevel.EDIT
    assert _permissions(member, pr) == (True, False)

    for user in (creator, admin, member):
        _leave(team, user)
        assert _permissions(user, pr) == (False, False)


def test_removed_creator_cannot_save_to_the_team(creator, team):
    pr = _make_pr(creator, team, public_access=WorkflowAccessLevel.FIND_AND_VIEW)

    _render(creator, pr, _save_state(team, title="by a member"), workspace=team)
    pr.refresh_from_db()
    assert pr.title == "by a member"

    _leave(team, creator)
    _render(creator, pr, _save_state(team, title="after leaving"))
    pr.refresh_from_db()
    assert pr.title == "by a member"
    # nor save a new workflow into it
    assert PublishedRun.objects.filter(workspace=team).count() == 1


def test_builder_tools_need_view_access(creator, stranger):
    pr = _make_pr(creator, _personal_workspace(creator))
    url = pr.get_app_url()
    by_owner, by_stranger = _make_builder_sr(creator), _make_builder_sr(stranger)

    for use_url in (_fetch_state, _save_as_new, _bind):
        with pytest.raises(UserError) as exc:
            use_url(by_stranger, url)
        assert url not in str(exc.value)
    assert not PublishedRun.objects.filter(created_by=stranger).exists()

    assert _fetch_state(by_owner, url)["state"] == {"input_prompt": "secret"}
    assert _save_as_new(by_owner, url)["success"]
    assert _bind(by_owner, url)["run_workflow"].pr == pr


def test_builder_tools_give_the_same_error_for_a_missing_workflow(creator, stranger):
    pr = _make_pr(creator, _personal_workspace(creator))
    builder_sr = _make_builder_sr(stranger)
    errors = set()
    for url in (
        pr.get_app_url(),
        VideoBotsPageV2.app_url(example_id="missing"),
        "https://example.com/<b>nope</b>/",
    ):
        with pytest.raises(UserError) as exc:
            _fetch_state(builder_sr, url)
        errors.add(str(exc.value))
    assert len(errors) == 1


def test_builder_deploys_as_its_own_user(creator, stranger):
    workspace = _personal_workspace(creator)
    pr = _make_pr(creator, workspace, public_access=WorkflowAccessLevel.FIND_AND_VIEW)

    # the owner's bot goes on the original
    assert _deploy(creator, pr)["success"]
    owners_bot = BotIntegration.objects.get()
    assert (owners_bot.created_by, owners_bot.workspace) == (creator, workspace)
    assert owners_bot.published_run == pr

    # a stranger's goes on their own copy, in their own workspace
    assert _deploy(stranger, pr)["success"]
    bot = BotIntegration.objects.exclude(id=owners_bot.id).get()
    assert (bot.created_by, bot.workspace) == (stranger, _personal_workspace(stranger))
    copy = bot.published_run
    assert copy != pr
    assert (copy.created_by, copy.workspace) == (stranger, bot.workspace)
    assert PublishedRun.objects.filter(workspace=workspace).get() == pr


def test_builder_lists_only_its_own_workspace_deployments(creator, stranger):
    workspace = _personal_workspace(creator)
    pr = _make_pr(creator, workspace, public_access=WorkflowAccessLevel.FIND_AND_VIEW)
    url = _deploy(creator, pr)["deployment_url"]

    assert url in _deploy_tool(creator, pr).description
    assert url not in _deploy_tool(stranger, pr).description


def _deploy(user: AppUser, pr: PublishedRun) -> dict:
    return _deploy_tool(user, pr).call(platform="WEB")


def _deploy_tool(user: AppUser, pr: PublishedRun) -> DeployWorkflowLLMTool:
    return _bind(_make_builder_sr(user), pr.get_app_url())["deploy_workflow"]


def _permissions(user: AppUser, pr: PublishedRun) -> tuple[bool, bool]:
    kwargs = dict(workspace=pr.workspace, user=user, pr=pr)
    return (
        WorkflowAccessLevel.can_user_edit_published_run(**kwargs),
        WorkflowAccessLevel.can_user_delete_published_run(**kwargs),
    )


def _render(
    user: AppUser, pr: PublishedRun, state: dict, workspace: Workspace | None = None
):
    """Post `state` to the workflow's page, as `user`."""
    user = AppUser.objects.get(id=user.id)  # drop cached_workspaces
    session = {}
    set_current_workspace(session, (workspace or _personal_workspace(user)).id)
    page = VideoBotsPageV2(
        user=user,
        request_session=session,
        query_params=dict(example_id=pr.published_run_id),
    )
    try:
        gui.renderer(page._handle_top_bar_actions, state=pr.saved_run.state | state)
    except gui.RedirectException:
        pass


def _save_state(workspace: Workspace, *, title: str) -> dict:
    return {
        "publish-modal": True,
        "published_run_workspace": workspace.id,
        "published_run_title": title,
        "save_published_run": True,
    }


def _fetch_state(builder_sr: SavedRun, url: str) -> dict:
    return FetchWorkflowStateLLMTool(VideoBotsPageV2, builder_sr).call(url)


def _save_as_new(builder_sr: SavedRun, url: str) -> dict:
    tool = SaveAsNewWorkflowLLMTool(None, None, None, builder_sr)
    return tool.call(run_url=url, background=True)


def _bind(builder_sr: SavedRun, url: str) -> dict:
    gui.set_session_state({"variables": {WORKFLOW_URL_KEY: url}})
    return get_current_builder_tools(builder_sr)


def _make_user(uid: str) -> AppUser:
    return AppUser.objects.create(
        uid=uid, email=f"{uid}@example.com", is_anonymous=False, balance=0
    )


def _personal_workspace(user: AppUser) -> Workspace:
    return user.get_or_create_personal_workspace()[0]


def _join(team: Workspace, user: AppUser, role: WorkspaceRole = WorkspaceRole.MEMBER):
    WorkspaceMembership.objects.create(workspace=team, user=user, role=role)


def _leave(team: Workspace, user: AppUser):
    team.memberships.get(user=user).delete()


def _make_builder_sr(user: AppUser) -> SavedRun:
    return _make_sr(user, _personal_workspace(user), state={})


def _make_pr(
    user: AppUser,
    workspace: Workspace,
    public_access: WorkflowAccessLevel = WorkflowAccessLevel.VIEW_ONLY,
) -> PublishedRun:
    pr = PublishedRun.objects.create_with_version(
        workflow=VideoBotsPageV2.workflow,
        published_run_id=get_random_doc_id(),
        saved_run=_make_sr(user, workspace, state={"input_prompt": "secret"}),
        user=user,
        workspace=workspace,
        title="Original",
        public_access=public_access,
    )
    pr.workspace_access = WorkflowAccessLevel.FIND_AND_VIEW
    pr.save()
    return pr


def _make_sr(user: AppUser, workspace: Workspace, state: dict) -> SavedRun:
    return SavedRun.objects.create(
        workflow=VideoBotsPageV2.workflow,
        run_id=get_random_doc_id(),
        uid=user.uid,
        workspace=workspace,
        state=state,
    )
