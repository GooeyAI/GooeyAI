from unittest import mock

import gooey_gui as gui
import pytest
import yarl
from starlette.testclient import TestClient

from bots.models import (
    BotIntegration,
    BotIntegrationAnalysisRun,
    BotIntegrationScheduledRun,
    Conversation,
    Message,
    MessageThread,
    Platform,
    PublishedRun,
    SavedRun,
)
from daras_ai_v2 import settings
from recipes.VideoBots import VideoBotsPage
from recipes.VideoBots_v2 import VideoBotsPageV2
from routers.root import RecipeTabs
from server import app
from tests.test_delete_run import (
    _add_version,
    _call_tool,
    _join,
    _make_bot,
    _make_chat,
    _make_run as _make_plain_run,
    _make_team,
    _make_user,
    _publish,
    _reload,
)
from workspaces.models import WorkspaceRole

client = TestClient(app)
MENU = "--menu-delete-run"


@pytest.fixture
def owner(transactional_db, force_authentication, monkeypatch):
    monkeypatch.setattr(settings, "ADMIN_EMAILS", [])
    monkeypatch.setattr("bots.delete_run.purge_deleted_runs.delay", mock.Mock())
    return force_authentication


def test_who_sees_delete_run(owner, monkeypatch):
    team = _make_team(owner)
    admin, member, staff = map(_make_user, ["admin", "member", "staff"])
    _join(team, admin, WorkspaceRole.ADMIN)
    _join(team, member, WorkspaceRole.MEMBER)
    monkeypatch.setattr(settings, "ADMIN_EMAILS", [staff.email])
    sr = _make_run(owner, workspace=team)
    for user in [owner, admin, staff]:
        assert MENU in _menu(sr, user)
    for user in [member, _make_user("stranger"), None]:
        assert MENU not in _menu(sr, user)


def test_hidden_for_a_run_outside_a_chat(owner):
    sr = _make_plain_run(owner)
    assert MENU not in _menu(sr, owner)
    assert MENU not in _options(sr, owner)
    assert _confirm(sr).status_code == 200
    assert not _reload(sr).is_deleted


def test_needs_explicit_run_and_uid(owner):
    sr = _make_run(owner)
    pr = _publish(sr, owner)
    for params in [{}, {"run_id": sr.run_id}, {"uid": sr.uid}]:
        page = VideoBotsPageV2(
            user=owner, query_params=dict(example_id=pr.published_run_id, **params)
        )
        assert MENU not in [item.key for item in page._title_menu_items()]


def test_hidden_for_deployed_and_ask_gooey_chats(owner):
    convo = Conversation.objects.create(bot_integration=_make_bot(owner))
    legacy = _make_run(owner)
    Message.objects.bulk_create([Message(conversation=convo, saved_run=legacy)])
    for sr in [
        legacy,
        _make_run(
            owner, message_thread=MessageThread.objects.create(bot_conversation=convo)
        ),
        _make_run(owner, surface=SavedRun.Surface.deployment),
        _make_run(owner, surface=SavedRun.Surface.analysis),
        _make_run(owner, surface=SavedRun.Surface.builder_prompt),
    ]:
        assert MENU not in _menu(sr, owner)
        assert MENU not in _options(sr, owner)


def test_both_layouts_distinguish_workflow_from_chat(owner):
    assert "Delete Chat" in _options(_make_run(owner), owner)
    pr = _publish(_make_run(owner), owner)
    sr = _make_run(owner, parent_version=pr.versions.latest())
    options = _options(sr, owner)
    assert "Delete Workflow" in options
    assert options.index("Delete Chat") < options.index("Version History")
    items = _menu(sr, owner)
    assert list(items.values())[-3:] == ["Duplicate", "Delete Chat", "Delete Workflow"]


def test_refusals_have_no_confirm_button(owner):
    saved = _make_run(owner)
    _publish(saved, owner, title="My workflow")
    recipe = _make_run(owner)
    root = VideoBotsPage.get_root_pr()
    _add_version(root, recipe, owner)
    tools = _make_run(owner)
    _call_tool(tools, _make_plain_run(owner, run_status="Running"))
    _, turns = _make_chat(owner)
    SavedRun.objects.filter(pk=turns[0].pk).update(run_status="Running")
    for sr, reason in [
        (_make_run(owner, run_status="Running"), "Wait for the run"),
        (_make_run(owner, is_flagged=True), "reviewing this run"),
        (saved, "My workflow"),
        (recipe, "recipe page"),
        (tools, "Wait for the tools"),
        (turns[-1], "Wait for the chat"),
    ]:
        assert MENU in _menu(sr, owner)
        body = _open_dialog(sr, owner)
        assert reason in body
        assert f"--delete-saved-run-modal:{sr.pk}:confirm" not in body
        assert not _reload(sr).is_deleted


def test_preview_warns_about_copies_and_names_only_own_bots(owner):
    sr = _make_run(owner)
    assert "keeps their own copy" not in _open_dialog(sr, owner)
    bob = _make_user("bob")
    _publish(sr, bob, title="Private title")
    BotIntegration.objects.filter(id=_make_bot(bob, saved_run=sr).id).update(
        name="Private bot"
    )
    bot = _make_bot(owner, saved_run=sr)
    BotIntegrationAnalysisRun.objects.create(bot_integration=bot, saved_run=sr)
    BotIntegrationScheduledRun.objects.create(bot_integration=bot, saved_run=sr)
    body = _open_dialog(sr, owner)
    assert "keeps their own copy." in body
    assert "Private title" not in body
    assert "Private bot" not in body
    assert "bot will stop working" in body
    assert "analysis script for bot" in body
    assert "scheduled script for bot" in body
    assert not _reload(sr).is_deleted


@pytest.mark.parametrize("v2", [False, True])
def test_confirm_deletes_chat_only_and_redirects_to_workflow(owner, monkeypatch, v2):
    monkeypatch.setattr(settings, "ENABLE_LAYOUT_V2", v2)
    pr = _publish(_make_run(owner), owner)
    sr = _make_run(owner, parent_version=pr.versions.latest())
    state = {"options-modal": True, MENU: True}
    if v2:
        state = {VideoBotsPageV2.SUBMIT_INTENT_KEY: {"kind": "menu", "item_key": MENU}}
    opened = _post(sr, state)
    key = f"--delete-saved-run-modal:{sr.pk}"
    assert f"{key}:confirm" in opened.text
    state = opened.json()["state"]
    cancelled = _post(sr, state | {f"{key}:close": True})
    assert f"{key}:confirm" not in cancelled.text
    assert not _reload(sr).is_deleted

    response = _post(sr, state | {f"{key}:confirm": True})
    assert response.status_code == 302
    assert response.headers["location"] == VideoBotsPage.app_url(
        tab=RecipeTabs.preview, example_id=pr.published_run_id
    )
    assert _reload(sr).is_deleted
    assert _confirm(sr).status_code == 404
    assert PublishedRun.objects.get(pk=pr.pk).saved_run_id == pr.saved_run_id


def test_no_warning_for_a_bot_on_a_tool_run_that_stays(owner):
    sr, tool = _make_run(owner), _make_plain_run(owner)
    _call_tool(sr, tool)
    bot = _make_bot(owner, saved_run=tool)
    assert "will stop working" in _open_dialog(sr, owner)
    # a tool run that the owner saved as a workflow is kept
    _publish(tool, owner)
    assert "will stop working" not in _open_dialog(sr, owner)
    _confirm(sr)
    bot.refresh_from_db()
    assert not bot.is_linked_to_deleted_run()


def test_refusal_does_not_render_a_title_or_call_it_yours(owner):
    team = _make_team(owner)
    member = _make_user("member")
    _join(team, member, WorkspaceRole.MEMBER)
    sr = _make_run(member, workspace=team)
    _publish(sr, member, title="<b>x</b>", workspace=team)
    body = _open_dialog(sr, owner)
    assert "saved in the workflow" in body
    assert "<b>x</b>" not in body


def test_bot_without_a_name(owner):
    sr = _make_run(owner)
    bot = _make_bot(owner, saved_run=sr)
    BotIntegration.objects.filter(id=bot.id).update(name="", platform=Platform.TELEGRAM)
    assert "A bot without a name will stop working" in _open_dialog(sr, owner)


def test_private_bot_name_is_hidden_from_a_team_admin(owner):
    team = _make_team(owner)
    member = _make_user("member")
    _join(team, member, WorkspaceRole.MEMBER)
    sr = _make_run(member, workspace=team)
    bot = _make_bot(member, saved_run=sr)
    BotIntegration.objects.filter(id=bot.id).update(name="Secret")
    body = _open_dialog(sr, owner)
    assert "will stop working" in body
    assert "Secret" not in body


def test_delete_chat_redirects_to_parent_preview(owner):
    pr = _publish(_make_run(owner), owner)
    thread, runs = _make_chat(owner)
    SavedRun.objects.filter(message_thread=thread).update(
        parent_version=pr.versions.latest()
    )
    sr = runs[-1]
    body = _open_dialog(sr, owner)
    assert "Delete this chat?" in body
    assert "All 3 messages and replies" in body
    assert _confirm(sr).headers["location"] == VideoBotsPage.app_url(
        tab=RecipeTabs.preview, example_id=pr.published_run_id
    )
    assert not thread.saved_runs.filter(is_deleted=False).exists()


def test_dialog_lists_tool_runs_and_says_files_stay(owner):
    sr, tool = _make_run(owner), _make_plain_run(owner)
    _call_tool(sr, tool)
    body = _open_dialog(sr, owner)
    assert "The message and its reply" in body
    assert "(tool run)" in body
    assert "Files in this chat are not deleted." in body


def test_chat_without_a_workflow_returns_to_recipe(owner):
    assert _confirm(_make_run(owner)).headers["location"] == VideoBotsPage.app_url(
        tab=RecipeTabs.preview
    )


def test_dialog_lists_its_messages(owner):
    thread, runs = _make_chat(owner)
    runs += [_make_run(owner, message_thread=thread) for _ in range(4)]
    for i, state in enumerate([dict(input_prompt="<b>hello</b>"), dict()]):
        SavedRun.objects.filter(id=runs[i].id).update(state=state)
    assert _menu(runs[-1], owner)[MENU] == "Delete Chat"
    assert "Delete Chat" in _options(runs[-1], owner)
    body = _open_dialog(runs[-1], owner)
    assert "All 7 messages and replies" in body
    assert "&lt;b&gt;hello&lt;/b&gt;" in body
    assert "(no text)" in body
    assert "my phone number" in body
    # the first and last 2, the last one is also the url of the page
    assert [run.run_id in body for run in runs[:-1]] == [True] * 2 + [False] * 3 + [
        True
    ]
    assert body.index(runs[1].run_id) < body.index("3 more messages")
    assert body.index("3 more messages") < body.index(runs[5].run_id)


def test_forged_confirm_by_stranger_does_nothing(owner):
    sr = _make_run(_make_user("stranger"))
    assert _confirm(sr).status_code == 200
    assert not _reload(sr).is_deleted


def test_refusal_on_confirm_stays_in_dialog(owner):
    sr = _make_run(owner)
    assert "Delete this chat?" in _open_dialog(sr, owner)
    _publish(sr, owner)
    response = _confirm(sr)
    assert "Delete that workflow first" in response.text
    assert f"--delete-saved-run-modal:{sr.pk}:confirm" not in response.text
    assert not _reload(sr).is_deleted


def _make_run(user, **kwargs):
    """A chat with one message."""
    kwargs.setdefault("message_thread", MessageThread.objects.create())
    return _make_plain_run(user, **kwargs)


def _menu(sr, user):
    page = VideoBotsPageV2(user=user, query_params=dict(run_id=sr.run_id, uid=sr.uid))
    return {item.key: item.label for item in page._title_menu_items()}


def _options(sr, user):
    page = VideoBotsPage(user=user, query_params=dict(run_id=sr.run_id, uid=sr.uid))
    return gui.renderer(
        page._render_options_button_with_dialog, state={"options-modal": True}
    ).body.decode()


def _open_dialog(sr, user):
    page = VideoBotsPageV2(user=user, query_params=dict(run_id=sr.run_id, uid=sr.uid))
    state = {page.SUBMIT_INTENT_KEY: {"kind": "menu", "item_key": MENU}}
    return gui.renderer(page._handle_top_bar_actions, state=state).body.decode()


def _confirm(sr):
    key = f"--delete-saved-run-modal:{sr.pk}"
    return _post(sr, {"options-modal": True, key: True, f"{key}:confirm": True})


def _post(sr, state):
    return client.post(
        str(yarl.URL(sr.get_app_url()).relative()),
        json={"state": state},
        headers={"X-GOOEY-GUI-ROUTE": "1"},
        follow_redirects=False,
    )
