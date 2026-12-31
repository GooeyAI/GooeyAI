import datetime
import json
import pickle
import typing
import uuid
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from types import SimpleNamespace
from unittest import mock
from urllib.parse import quote

import gooey_gui as gui
import pytest
from django.contrib import admin
from django.db import connection, transaction
from fastapi import HTTPException
from google.api_core.exceptions import NotFound, ServiceUnavailable
from starlette.testclient import TestClient

import files.tasks
from api_keys.models import ApiKey
from app_users.models import AppUser, AppUserTransaction
from bots.admin import SavedRunAdmin
from bots.delete_run import (
    RunDeleteRefused,
    delete_run,
    get_output_files,
    preview_run_delete,
)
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
    SavedRunDeleted,
    Workflow,
)
from bots.tasks import exec_scheduled_runs, msg_analysis
from celeryapp.tasks import runner_task
from daras_ai_v2 import settings
from daras_ai_v2.bots import BOT_UNAVAILABLE_ERROR, msg_handler
from daras_ai_v2.exceptions import UserError
from daras_ai_v2.preview_img import PreviewSizes
from daras_ai_v2.workflow_url_input import LinkedRunNotFound, url_to_runs
from files.models import FileMetadata, UploadedFile
from functions.inbuilt_tools import UpdateConversationTitleLLMTool
from functions.models import CalledFunction, FunctionTrigger
from payments.models import Subscription
from payments.plans import PricingPlan
from recipes.CompareLLM import CompareLLMPage
from recipes.CompareText2Img import CompareText2ImgPage
from recipes.VideoBots import VideoBotsPage, run_conversation_title_generator
from recipes.VideoBotsStats import jsonable_exec_export_fn
from routers.api import submit_api_call
from routers.onedrive_api import load_sr_from_state
from server import app
from widgets.workflow_queries import recent_run_ids
from workspaces.models import Workspace, WorkspaceMembership, WorkspaceRole

BUCKET = "test-bucket"
OLD = datetime.datetime(2025, 1, 2, tzinfo=datetime.timezone.utc)

client = TestClient(app)


@pytest.fixture(autouse=True)
def storage(monkeypatch):
    """Never touch a real bucket or redis."""
    storage = mock.MagicMock()
    monkeypatch.setattr(settings, "GCS_PUBLIC_BUCKET_NAME", BUCKET)
    monkeypatch.setattr("files.tasks.storage", storage)
    monkeypatch.setattr("files.signals.storage", storage)
    monkeypatch.setattr("gooey_gui.realtime_push", mock.Mock())
    return storage


@pytest.fixture
def asha(transactional_db) -> AppUser:
    return _make_user("asha")


@pytest.fixture
def bob(transactional_db) -> AppUser:
    return _make_user("bob")


@pytest.fixture
def staff(transactional_db, monkeypatch) -> AppUser:
    monkeypatch.setattr(settings, "ADMIN_EMAILS", ["staff@example.com"])
    return _make_user("staff")


def test_delete_clears_content_and_keeps_the_rest(asha):
    txn = AppUserTransaction.objects.create(
        workspace=_workspace(asha), invoice_id="inv", amount=-7, end_balance=0
    )
    sr = _make_run(
        asha,
        price=7,
        transaction=txn,
        error_msg="quotes the input",
        error_params={"a": 1},
        error_traceback="tb",
        page_title="t",
        page_notes="n",
        redirect_url="u",
        platform=Platform.WHATSAPP,
        user_message_id="wamid",
        error_code=500,
        error_type="ValueError",
    )

    delete_run(sr, user=asha)

    before, sr = sr, _reload(sr)
    assert sr.is_deleted
    assert (sr.state, sr.error_params) == ({}, {})
    for field in "error_msg error_traceback run_status page_title page_notes redirect_url".split():
        assert getattr(sr, field) == "", field
    for field in "price transaction_id uid workspace_id surface platform user_message_id error_code error_type".split():
        assert getattr(sr, field) == getattr(before, field), field
    assert (sr.created_at, sr.updated_at) == (OLD, OLD)


def test_second_delete_is_a_noop(asha, bob):
    sr = _make_run(asha)
    delete_run(sr, user=asha)
    _publish(sr, bob, lock=False)

    with mock.patch("bots.delete_run.purge_deleted_runs") as purge:
        delete_run(sr, user=asha)

    purge.delay.assert_not_called()
    assert SavedRun.objects.count() == 1


def test_who_can_delete(asha, bob, staff):
    team = _make_team(asha)
    admin = _make_user("admin")
    member = _make_user("member")
    _join(team, admin, WorkspaceRole.ADMIN)
    _join(team, member, WorkspaceRole.MEMBER)

    for user, allowed in [
        (asha, True),
        (admin, True),
        (staff, True),
        (member, False),
        (bob, False),
    ]:
        sr = _make_run(asha, workspace=team)
        if allowed:
            delete_run(sr, user=user)
        else:
            _assert_refused(sr, user, "permission")
        assert _reload(sr).is_deleted == allowed


@pytest.mark.parametrize(
    "fields, message",
    [
        (dict(run_status="Running..."), "This run is still running"),
        (dict(is_flagged=True), "reviewing"),
    ],
)
def test_running_and_flagged_need_a_gooey_admin(asha, staff, fields, message):
    sr = _make_run(asha, **fields)
    _assert_refused(sr, asha, message)
    delete_run(sr, user=staff)
    assert _reload(sr).is_deleted


def test_deployed_run_is_refused(asha, staff):
    bi = _make_bot(asha)
    convo = Conversation.objects.create(bot_integration=bi)
    by_surface = _make_run(asha, surface=SavedRun.Surface.deployment)
    by_thread = _make_run(
        asha, message_thread=MessageThread.objects.create(bot_conversation=convo)
    )
    # from before runs had a surface
    by_message = _make_run(asha)
    Message.objects.bulk_create([Message(conversation=convo, saved_run=by_message)])

    for sr in (by_surface, by_thread, by_message):
        _assert_refused(sr, staff, "deployed bot")


def test_root_recipe_runs_are_refused(asha, staff):
    root = VideoBotsPage.get_root_pr()
    _assert_refused(root.saved_run, staff, "recipe page")
    old = _make_run(asha)
    _add_version(root, old, staff)
    _add_version(root, _make_run(staff), staff)
    _assert_refused(old, staff, "recipe page")


@pytest.mark.parametrize("old_version", [False, True])
def test_own_workflow_is_refused(asha, bob, staff, old_version):
    sr = _make_run(asha)
    pr = _publish(sr, asha, title="Farmer Bot")
    _publish(sr, bob)
    if old_version:
        _add_version(pr, _make_run(asha), asha)

    for user, whose in ((asha, "your"), (staff, "the")):
        with pytest.raises(RunDeleteRefused) as exc:
            delete_run(sr, user=user)
        assert exc.value.message == (
            f"This run is saved in {whose} workflow 'Farmer Bot'. "
            "Delete that workflow first, then delete this run."
        )
    # nothing was copied either
    assert not sr.children.exists()

    pr.delete()
    delete_run(sr, user=asha)
    assert _reload(sr).is_deleted


def test_others_get_their_own_copy(asha, bob):
    team = _make_team(asha)
    carol = _make_user("carol")
    sr = _make_run(asha, workspace=team, price=9, surface=SavedRun.Surface.api)
    state = sr.state
    # a teammate (two versions sharing the run) and a stranger on a newer version
    teammate_pr = _publish(sr, carol, workspace=team)
    _add_version(teammate_pr, sr, carol)
    stranger_pr = _publish(sr, bob)
    newer = _make_run(bob)
    _add_version(stranger_pr, newer, bob)
    PublishedRun.objects.update(updated_at=OLD)
    versions = teammate_pr.versions.count()

    delete_run(sr, user=asha)

    teammate_pr.refresh_from_db()
    stranger_pr.refresh_from_db()
    assert teammate_pr.updated_at == stranger_pr.updated_at == OLD
    assert teammate_pr.versions.count() == versions
    assert [v.saved_run_id for v in teammate_pr.versions.all()] == [
        teammate_pr.saved_run_id
    ] * versions
    assert all(v.changed_by == carol for v in teammate_pr.versions.all())
    assert stranger_pr.saved_run_id == newer.id

    copies = {copy.uid: copy for copy in sr.children.all()}
    assert copies.keys() == {"carol", "bob"}
    assert teammate_pr.saved_run_id == copies["carol"].id
    assert stranger_pr.versions.earliest().saved_run_id == copies["bob"].id
    assert copies["carol"].workspace_id == team.id
    assert copies["bob"].workspace_id == _workspace(bob).id
    for copy in copies.values():
        assert not copy.is_deleted
        assert copy.state == state
        assert (copy.price, copy.transaction_id) == (0, None)
        assert copy.surface == sr.surface
        assert (copy.created_at, copy.updated_at) == (OLD, OLD)


@pytest.mark.parametrize("can_open", [False, True])
def test_others_bot_gets_no_copy_of_a_run_it_cannot_open(asha, bob, can_open):
    # runs of a paid workspace are private
    team = _make_team(asha)
    team.subscription = Subscription.objects.create(plan=PricingPlan.PRO.db_value)
    team.save()
    if can_open:
        _join(team, bob, WorkspaceRole.MEMBER)
    sr = _make_run(asha, workspace=team)
    bot = _make_bot(bob, saved_run=sr)
    script = BotIntegrationAnalysisRun.objects.create(
        bot_integration=_make_bot(bob), saved_run=sr
    )

    preview = preview_run_delete(sr, user=asha)
    assert preview.others_get_a_copy == can_open
    assert preview.stopped == ([] if can_open else [bot, script])
    delete_run(sr, user=asha)

    assert _reload(sr).is_deleted
    assert sr.children.count() == int(can_open)
    for link in [bot, script]:
        link.refresh_from_db()
        assert (link.saved_run_id == sr.id) == (not can_open)


def test_workflow_of_a_removed_account_goes_to_the_workspace_owner(asha, bob):
    sr = _make_run(asha)
    pr = _publish(sr, bob)
    PublishedRun.objects.update(created_by=None)
    delete_run(sr, user=asha)
    pr.refresh_from_db()
    assert pr.saved_run.uid == bob.uid


def test_others_bot_and_scripts_get_a_copy(asha, bob):
    sr = _make_run(asha)
    bi = _make_bot(bob, saved_run=sr)
    analysis = BotIntegrationAnalysisRun.objects.create(
        bot_integration=bi, saved_run=sr
    )
    scheduled = BotIntegrationScheduledRun.objects.create(
        bot_integration=bi, saved_run=sr
    )
    preview = preview_run_delete(sr, user=asha)
    assert (preview.others_get_a_copy, preview.stopped) == (True, [])

    delete_run(sr, user=asha)

    copy = sr.children.get()
    assert copy.uid == bob.uid
    for link in (bi, analysis, scheduled):
        link.refresh_from_db()
        assert link.saved_run_id == copy.id
    assert not bi.is_linked_to_deleted_run()


def test_own_bot_and_scripts_stop(asha):
    sr = _make_run(asha)
    bi = _make_bot(asha, saved_run=sr)
    analysis = BotIntegrationAnalysisRun.objects.create(
        bot_integration=bi, saved_run=sr
    )
    scheduled = BotIntegrationScheduledRun.objects.create(
        bot_integration=bi, saved_run=sr
    )
    # this one runs on its published workflow, not on the run
    _make_bot(asha, saved_run=sr, published_run=_publish(_make_run(asha), asha))
    preview = preview_run_delete(sr, user=asha)
    assert not preview.others_get_a_copy
    assert preview.stopped == [bi, analysis, scheduled]

    delete_run(sr, user=asha)
    assert not sr.children.exists()

    bi.refresh_from_db()
    assert bi.is_linked_to_deleted_run()
    sent = []
    bot = SimpleNamespace(
        convo=Conversation.objects.create(bot_integration=bi),
        bi=bi,
        send_msg=lambda **kwargs: sent.append(kwargs),
    )
    msg_handler(bot)
    assert sent == [dict(text=BOT_UNAVAILABLE_ERROR)]

    Message.objects.bulk_create([Message(conversation=bot.convo, role="assistant")])
    with (
        mock.patch.object(SavedRun, "submit_api_call") as submit,
        mock.patch("bots.tasks.exec_export_fn") as export,
    ):
        msg_analysis(
            msg_id=Message.objects.get().id, anal_id=analysis.id, countdown=None
        )
        exec_scheduled_runs()
    submit.assert_not_called()
    export.assert_not_called()


def test_bot_with_a_published_workflow_stays_live(asha):
    leftover = _make_run(asha)
    live = _publish(_make_run(asha), asha)
    bi = _make_bot(asha, saved_run=leftover, published_run=live)
    delete_run(leftover, user=asha)
    bi.refresh_from_db()
    assert bi.saved_run_id == leftover.id
    assert not bi.is_linked_to_deleted_run()


@pytest.mark.parametrize("path", ["voice/", "voice/ws/"])
def test_phone_bot_says_it_is_unavailable(asha, path):
    sr = _make_run(asha)
    _make_bot(
        asha,
        saved_run=sr,
        twilio_phone_number="+13613043404",
        twilio_account_sid="AC1",
    )
    delete_run(sr, user=asha)
    r = client.post(
        f"/__/twilio/{path}",
        data=dict(
            AccountSid="AC1",
            CallSid="CA1",
            From="+12125552368",
            To="+13613043404",
        ),
    )
    assert f"<Say>{BOT_UNAVAILABLE_ERROR}</Say>" in r.text


def test_livekit_call_is_refused(asha):
    livekit_agent = pytest.importorskip("livekit_agent")
    sr = _make_run(asha)
    _make_bot(asha, saved_run=sr, twilio_phone_number="+13613043404")
    delete_run(sr, user=asha)
    call = {
        "sip.trunkPhoneNumber": "+13613043404",
        "sip.phoneNumber": "+12125552368",
    }
    with pytest.raises(UserError, match=BOT_UNAVAILABLE_ERROR):
        livekit_agent.LivekitVoice(call, "")


def test_broadcast_is_refused_before_anything_is_sent(asha):
    sr = _make_run(asha)
    bi = _make_bot(asha, saved_run=sr)
    Conversation.objects.create(bot_integration=bi)
    _, key = ApiKey.objects.create_api_key(_workspace(asha), created_by=asha)
    delete_run(sr, user=asha)
    with mock.patch("routers.broadcast_api.send_broadcast_msgs_chunked") as send:
        r = client.post(
            f"/v2/{VideoBotsPage.canonical_slug()}/broadcast/send/",
            params=dict(run_id=sr.run_id),
            json=dict(text="hi", integration_id=None),
            headers={"Authorization": f"Bearer {key}"},
        )
    assert (r.status_code, r.json()["detail"]) == (400, BOT_UNAVAILABLE_ERROR)
    send.assert_not_called()


def test_deleted_script_does_not_stop_other_schedules(asha, bob):
    gone, kept = _make_run(asha), _make_run(bob)
    for user, sr in [(asha, gone), (bob, kept)]:
        BotIntegrationScheduledRun.objects.create(
            bot_integration=_make_bot(user), saved_run=sr
        )
    delete_run(gone, user=asha)
    with mock.patch("bots.tasks.exec_export_fn", return_value=(None, kept)) as export:
        exec_scheduled_runs()
    assert [call.kwargs["fn_sr"] for call in export.call_args_list] == [kept]


def test_run_now_uploads_nothing_for_a_deleted_script(asha):
    sr = _make_run(asha)
    bi = _make_bot(asha)
    delete_run(sr, user=asha)
    with (
        mock.patch("recipes.VideoBotsStats.upload_file_from_bytes") as upload,
        pytest.raises(SavedRunDeleted),
    ):
        jsonable_exec_export_fn(bi.id, sr.id, None)
    upload.assert_not_called()


def test_whole_chat_is_deleted(asha, bob):
    thread, runs = _make_chat(asha)
    pr = _publish(runs[0], bob)

    delete_run(runs[1], user=asha)

    thread.refresh_from_db()
    assert thread.title == ""
    assert thread.last_run_id == runs[-1].id
    assert all(_reload(sr).is_deleted for sr in runs)
    pr.refresh_from_db()
    assert pr.saved_run.state and pr.saved_run.message_thread_id is None


def test_hidden_copies_made_for_the_chat_title_are_cleared(asha, bob, monkeypatch):
    generator = _publish(_make_run(bob), bob)
    monkeypatch.setattr(
        settings, "CONVERSATION_TITLE_EXAMPLE_ID", generator.published_run_id
    )
    _, runs = _make_chat(asha)
    _, other_chat = _make_chat(asha)
    with mock.patch.object(VideoBotsPage, "call_runner_task"):
        # the last one is for a copy that staff save as a workflow
        for sr in [*runs, other_chat[0], runs[0]]:
            run_conversation_title_generator(sr, asha)
    *copies, other, saved = SavedRun.objects.filter(
        surface=SavedRun.Surface.internal
    ).order_by("id")
    _publish(saved, bob)
    # sent before signing in, which moves the chat to another user but not the copy
    SavedRun.objects.filter(id=copies[0].id).update(uid="guest")
    assert len(copies) == 3
    assert "my phone number" in json.dumps(copies[0].state["variables"])
    SavedRun.objects.filter(surface=SavedRun.Surface.internal).update(
        created_at=OLD + datetime.timedelta(seconds=2)
    )

    delete_run(runs[0], user=asha)

    for copy in copies:
        assert (_reload(copy).is_deleted, _reload(copy).state) == (True, {})
    for kept in (other, saved):
        assert not _reload(kept).is_deleted
        assert _reload(kept).state


@pytest.mark.parametrize("run_id", [None, ""])
def test_message_without_a_run_id_clears_no_other_title_copy(asha, bob, run_id):
    _, runs = _make_chat(asha)
    SavedRun.objects.filter(id=runs[0].id).update(run_id=run_id)
    web_url = "https://gooey.ai/agent/?run_id=other"
    other = _make_run(
        bob,
        surface=SavedRun.Surface.internal,
        state=dict(variables=dict(web_url=web_url)),
    )
    delete_run(runs[1], user=asha)
    assert _reload(runs[0]).is_deleted
    assert not _reload(other).is_deleted


@pytest.mark.parametrize(
    "fields, message",
    [
        (dict(run_status="Running..."), "This chat is still running"),
        (dict(is_flagged=True), "reviewing"),
        (dict(uid="someone-else"), "messages from someone else"),
        ({}, "This chat is saved in your workflow 'Farmer Bot'"),
    ],
)
def test_chat_is_refused_as_a_whole(asha, bob, fields, message):
    thread, runs = _make_chat(asha)
    _publish(runs[0], bob)
    if fields:
        SavedRun.objects.filter(id=runs[2].id).update(**fields, workspace=None)
    else:
        _publish(runs[2], asha, title="Farmer Bot")

    _assert_refused(runs[0], asha, message)

    thread.refresh_from_db()
    assert thread.title
    assert not SavedRun.objects.filter(is_deleted=True).exists()
    assert not runs[0].children.exists()


def test_tool_runs_are_deleted_one_level_deep(asha):
    sr, tool, nested, saved = [_make_run(asha) for _ in range(4)]
    _call_tool(sr, tool)
    _call_tool(tool, nested)
    _call_tool(sr, saved)
    _publish(saved, asha)

    delete_run(sr, user=asha)

    assert _reload(tool).is_deleted
    assert not _reload(nested).is_deleted
    assert not _reload(saved).is_deleted


def test_running_tool_blocks_the_delete(asha, staff):
    sr, tool = _make_run(asha), _make_run(asha, run_status="Running...")
    _call_tool(sr, tool)
    _assert_refused(sr, asha, "A tool is still running")
    delete_run(sr, user=staff)
    assert _reload(tool).is_deleted


def test_ask_gooey_chat_is_refused_but_not_what_it_built(asha, staff):
    prompt = _make_run(asha, surface=SavedRun.Surface.builder_prompt)
    child = _make_run(
        asha,
        surface=SavedRun.Surface.builder_child,
        parent_builder_saved_run=prompt,
    )
    _assert_refused(prompt, staff, "Ask Gooey")
    delete_run(child, user=asha)
    assert _reload(child).is_deleted
    assert _reload(prompt).state


def test_only_files_that_the_run_made_are_deleted(asha, storage):
    sr = _make_run(asha)
    _make_output("generated", sr)
    # also when the output names them
    _make_output("recording", sr, is_user_uploaded=True)
    _make_output("foreign", sr, bucket_name="not-ours")
    other = _make_file("from another run", saved_run=_make_run(asha))
    sr = _reload(sr)
    sr.state["output_documents"].append(other.f_url)
    # a chat links to the documents of its bot
    sr.state["documents"] = [_make_file("document", is_user_uploaded=True).f_url]
    sr.save()

    delete_run(sr, user=asha)

    assert set(UploadedFile.objects.values_list("object_name", flat=True)) == {
        "document.png",
        "from another run.png",
        "recording.png",
        "foreign.png",
    }
    deleted = {call.args[0] for call in storage.bucket().blob.call_args_list}
    assert deleted == {
        "generated.png",
        *(f"thumbs/generated_{size}.png" for size in typing.get_args(PreviewSizes)),
    }
    assert mock.call("not-ours") not in storage.bucket.call_args_list


@pytest.mark.parametrize(
    "workflow, make_state",
    [
        # copies of a Google Drive document and of a glossary, cached for everyone
        (Workflow.VIDEO_BOTS, lambda url: dict(documents=[url])),
        (Workflow.VIDEO_BOTS, lambda url: dict(references=[dict(url=url)])),
        (Workflow.VIDEO_BOTS, lambda url: dict(output_text=[url])),
        (Workflow.VIDEO_BOTS, lambda url: dict(output_text=[f"see [it]({url})"])),
        (Workflow.VIDEO_BOTS, lambda url: dict(final_prompt=[dict(content=url)])),
        (
            Workflow.RELATED_QNA_MAKER_DOC,
            lambda url: dict(output_queries=[dict(references=[dict(url=url)])]),
        ),
        # a profile photo, cached for the email address
        (Workflow.EMAIL_FACE_INPAINTING, lambda url: dict(input_image=url)),
        # a tool returned the document, without the page number
        (
            Workflow.VIDEO_BOTS,
            lambda url: dict(
                references=[dict(url=url + "#page=1")], output_documents=[url]
            ),
        ),
        (Workflow.VIDEO_BOTS, lambda url: {}),
    ],
)
def test_shared_files_that_the_run_was_first_to_read_are_kept(
    asha, storage, workflow, make_state
):
    sr = _make_run(asha, workflow=workflow)
    shared = _make_file("shared", saved_run=sr)
    SavedRun.objects.filter(id=sr.id).update(state=make_state(shared.f_url))
    sr = _reload(sr)

    assert preview_run_delete(sr, user=asha).files == []
    delete_run(sr, user=asha)

    assert _reload(sr).is_deleted
    assert UploadedFile.objects.get() == shared
    storage.bucket.assert_not_called()


@pytest.mark.parametrize(
    "workflow, make_state",
    [
        (Workflow.VIDEO_BOTS, lambda url: dict(output_audio=[url])),
        (Workflow.COMPARE_TEXT2IMG, lambda url: dict(output_images=dict(m=[url]))),
        (Workflow.TEXT_TO_SPEECH, lambda url: dict(audio_url=url)),
        (Workflow.FACE_INPAINTING, lambda url: dict(face_mask=url)),
        (Workflow.FUNCTIONS, lambda url: dict(return_value=dict(a=[url]))),
        # some models encode the file name in another way
        (Workflow.LIPSYNC, lambda url: dict(output_video=url.replace("%20", " "))),
    ],
)
def test_files_in_any_output_field_are_deleted(asha, workflow, make_state):
    sr = _make_run(asha, workflow=workflow)
    made = _make_file("made by run", saved_run=sr)
    SavedRun.objects.filter(id=sr.id).update(state=make_state(made.f_url))
    delete_run(_reload(sr), user=asha)
    assert not UploadedFile.objects.exists()


def test_run_of_a_removed_account(asha, bob, staff):
    sr = _make_run(asha, uid="gone", workspace=None)
    pr = _publish(sr, bob)
    delete_run(sr, user=staff)
    pr.refresh_from_db()
    assert _reload(sr).is_deleted
    assert pr.saved_run.uid == bob.uid


def test_file_record_is_kept_until_the_object_is_gone(asha, storage):
    sr = _make_run(asha)
    stuck = _make_output("stuck", sr)
    gone = _make_output("gone", sr)

    def blob(name):
        error = ServiceUnavailable("down") if name == "stuck.png" else NotFound("gone")
        return mock.Mock(delete=mock.Mock(side_effect=error))

    storage.bucket().blob.side_effect = blob
    delete_run(sr, user=asha)
    # the delete itself is done, and the task gave up after its retries
    assert _reload(sr).is_deleted
    assert UploadedFile.objects.get() == stuck

    storage.bucket().blob.side_effect = None
    files.tasks.purge_deleted_runs([sr.id], [stuck.id, gone.id])
    assert not UploadedFile.objects.exists()


def test_purge_ignores_runs_that_are_not_deleted(asha, storage):
    sr = _make_run(asha)
    photo = _make_output("photo", sr)
    files.tasks.purge_deleted_runs([sr.id], [photo.id])
    assert UploadedFile.objects.exists()
    storage.bucket.assert_not_called()


def test_failed_delete_changes_nothing(asha, bob, storage):
    sr = _make_run(asha)
    _make_output("photo", sr)
    pr = _publish(sr, bob)
    with (
        # the last step before the commit
        mock.patch(
            "bots.delete_run.transaction.on_commit",
            side_effect=_fail_after(transaction.on_commit),
        ),
        pytest.raises(RuntimeError),
    ):
        delete_run(sr, user=asha)
    assert not _reload(sr).is_deleted
    pr.refresh_from_db()
    assert pr.saved_run_id == sr.id
    storage.bucket.assert_not_called()


@pytest.mark.parametrize(
    "outcome, expected_price",
    [("yield", 0), ("fail", 0), ("finish", 5)],
)
def test_late_worker_after_delete(asha, staff, outcome, expected_price):
    sr = _make_run(asha, workflow=Workflow.COMPARE_TEXT2IMG, run_status="Running...")

    def main(self, sr, state):
        delete_run(sr, user=staff)
        late = _make_file("late", saved_run=sr)
        state["output_images"] = {"model": [late.f_url]}
        if outcome == "fail":
            raise ValueError("secret")
        if outcome == "yield":
            yield "still going"
        yield from ()

    with (
        mock.patch.object(CompareText2ImgPage, "main", main),
        mock.patch.object(
            CompareText2ImgPage, "deduct_credits", return_value=(None, 5)
        ),
        mock.patch("celeryapp.tasks.post_runner_tasks"),
    ):
        runner_task(
            page_cls=CompareText2ImgPage,
            user_id=asha.id,
            run_id=sr.run_id,
            uid=sr.uid,
            channel="test",
        )

    sr = _reload(sr)
    assert sr.is_deleted
    assert sr.price == expected_price
    assert sr.state == sr.error_params == {}
    assert sr.error_msg == sr.error_traceback == sr.run_status == ""
    assert not UploadedFile.objects.exists()


def test_run_error_is_saved_after_the_db_connection_drops(asha):
    sr = _make_run(asha, workflow=Workflow.COMPARE_LLM, run_status="Running...")

    def main(self, sr, state):
        yield "waiting for a gpu"
        # django checks the connection once per step, so use it before it drops
        sr.refresh_from_db()
        connection.connection.close()
        raise ValueError("gpu failed")

    with (
        mock.patch.object(CompareLLMPage, "main", main),
        mock.patch("celeryapp.tasks.post_runner_tasks"),
    ):
        try:
            runner_task(
                page_cls=CompareLLMPage,
                user_id=asha.id,
                run_id=sr.run_id,
                uid=sr.uid,
                channel="test",
            )
        except Exception:
            pass  # the worker may still report the lost connection
    connection.close()
    assert "gpu failed" in _reload(sr).error_msg


@pytest.mark.parametrize("new_turn", [False, True])
def test_late_chat_writes_are_refused(asha, new_turn):
    thread, runs = _make_chat(asha)
    page = _make_page(runs[-1], asha)
    # like a tab that was open before the delete
    assert page.current_sr.state
    tool = UpdateConversationTitleLLMTool(None, {"web_url": "x"})
    delete_run(runs[0], user=asha)
    count = SavedRun.objects.count()

    with pytest.raises(SavedRunDeleted):
        if new_turn:
            gui.set_session_state({"input_prompt": "next", "messages": []})
            page.create_new_run(message_thread=thread)
        else:
            # the title generator looked the run up just before the delete
            with mock.patch(
                "daras_ai_v2.workflow_url_input.url_to_runs",
                return_value=(None, runs[-1], None),
            ):
                tool.call("my phone number")

    thread.refresh_from_db()
    assert thread.title == ""
    assert thread.last_run_id == runs[-1].id
    assert SavedRun.objects.count() == count


def test_new_turn_joins_a_chat_that_is_not_deleted(asha):
    thread, runs = _make_chat(asha)
    gui.set_session_state({"input_prompt": "next"})
    with mock.patch("recipes.VideoBots.run_conversation_title_generator"):
        sr = _make_page(runs[-1], asha).create_new_run(message_thread=thread)
    thread.refresh_from_db()
    assert (thread.last_run_id, thread.first_run_id) == (sr.id, runs[0].id)
    assert sr.message_thread_id == thread.id


def test_stale_copy_of_a_run_cannot_restore_it(asha):
    sr = _make_run(asha)
    stale = _reload(sr)
    delete_run(sr, user=asha)

    # e.g. a voice call that is still open
    with pytest.raises(SavedRunDeleted):
        stale.save()
    with pytest.raises(SavedRunDeleted):
        stale.save(update_fields=["state", "updated_at"])
    stale.price = 5
    stale.save(update_fields=["price", "transaction"])

    sr = _reload(sr)
    assert (sr.is_deleted, sr.state, sr.price) == (True, {}, 5)


def test_open_tab_cannot_publish_a_deleted_run(asha):
    sr = _make_run(asha, run_time=datetime.timedelta())
    page = _make_page(sr, asha)
    assert not page.current_sr.is_deleted
    delete_run(sr, user=asha)
    with (
        mock.patch.object(VideoBotsPage, "call_runner_task") as run,
        pytest.raises(SavedRunDeleted),
    ):
        page.publish_and_redirect()
    run.assert_not_called()
    assert _reload(sr).run_status == ""
    assert not PublishedRun.objects.filter(created_by=asha).exists()


def test_admin_rerun_skips_deleted_runs(asha):
    kept, gone = _make_run(asha), _make_run(asha)
    delete_run(gone, user=asha)
    model_admin = SavedRunAdmin(SavedRun, admin.site)
    with (
        mock.patch.object(VideoBotsPage, "call_runner_task") as run,
        mock.patch.object(model_admin, "message_user"),
    ):
        model_admin.rerun_tasks(None, SavedRun.objects.filter(uid=asha.uid))
    assert [call.args[0] for call in run.call_args_list] == [kept]


def test_deleted_run_cannot_be_published_or_run(asha, bob):
    sr = _make_run(asha)
    stale_pr = _publish(sr, bob)
    delete_run(sr, user=asha)

    with pytest.raises(SavedRunDeleted, match="This run was deleted"):
        _publish(sr, asha)
    with pytest.raises(SavedRunDeleted):
        _add_version(stale_pr, sr, bob)
    with pytest.raises(SavedRunDeleted):
        # loaded before the delete
        stale_pr.duplicate(user=bob, workspace=_workspace(bob), title="x", notes="")
    with pytest.raises(SavedRunDeleted):
        sr.set({"input_prompt": "back again"})
    with pytest.raises(Exception, match="404"):
        sr.submit_api_call(
            current_user=asha, workspace=_workspace(asha), request_body={}
        )
    assert _reload(sr).state == {}
    assert not PublishedRun.objects.filter(created_by=asha).exists()
    assert PublishedRun.objects.filter(created_by=bob).count() == 1


def test_publish_waits_for_a_concurrent_delete(asha, bob):
    sr = _make_run(asha)
    workspace = _workspace(bob)
    _assert_waits_for_delete(sr, asha, lambda: _publish(sr, bob))
    assert not workspace.publishedrun_set.exists()


def test_link_to_deleted_run(asha):
    sr = _make_run(asha)
    delete_run(sr, user=asha)
    with pytest.raises(LinkedRunNotFound) as exc:
        url_to_runs(sr.get_app_url())
    assert exc.value.message == "This run was deleted."


def test_page_and_api_status_are_404(asha):
    sr = _make_run(asha)
    _, key = ApiKey.objects.create_api_key(_workspace(asha), created_by=asha)
    status = dict(
        url=f"/v3/{VideoBotsPage.canonical_slug()}/status",
        params=dict(run_id=sr.run_id),
        headers={"Authorization": f"Bearer {key}"},
    )
    assert client.get(**status).status_code == 200

    delete_run(sr, user=asha)

    r = client.get(**status)
    assert r.status_code == 404

    path = sr.get_app_url().removeprefix(settings.APP_BASE_URL.rstrip("/"))
    path = "/" + path.lstrip("/")
    r = client.post(path, json={}, headers={"X-GOOEY-GUI-ROUTE": "1"})
    assert r.status_code == 404


def test_lookups_by_id_are_404(asha, force_authentication):
    sr = _make_run(asha)
    request = SimpleNamespace(query_params={"state": json.dumps(dict(sr_id=sr.id))})
    assert load_sr_from_state(request) == sr
    delete_run(sr, user=asha)
    with pytest.raises(HTTPException, match="404"):
        load_sr_from_state(request)

    # not deletable for now, but the page must not depend on that
    SavedRun.objects.filter(id=sr.id).update(surface=SavedRun.Surface.builder_prompt)
    r = client.post(
        f"/new/chat-{sr.run_id}/", json={}, headers={"X-GOOEY-GUI-ROUTE": "1"}
    )
    assert r.status_code == 404


def test_deleted_runs_are_not_listed(transactional_db, force_authentication):
    user = force_authentication
    kept, gone = _make_run(user), _make_run(user)
    delete_run(gone, user=user)
    assert recent_run_ids(user, _workspace(user), 10, include_builder_runs=True) == [
        kept.id
    ]
    r = client.post("/history/", json={}, headers={"X-GOOEY-GUI-ROUTE": "1"})
    assert r.status_code == 200
    assert kept.run_id in r.text
    assert gone.run_id not in r.text


def test_ask_gooey_chat_is_listed_after_its_run_is_deleted(asha):
    prompt = _make_run(asha, surface=SavedRun.Surface.builder_prompt)
    MessageThread.objects.create(first_run=prompt, last_run=prompt)
    child = _make_run(
        asha,
        surface=SavedRun.Surface.builder_child,
        parent_builder_saved_run=prompt,
    )

    def recent():
        return recent_run_ids(asha, _workspace(asha), 10, include_builder_runs=True)

    assert recent() == [child.id]
    delete_run(child, user=asha)
    assert recent() == [prompt.id]


def test_deleted_chat_is_not_listed(transactional_db, force_authentication):
    user = force_authentication
    pr = _publish(_make_run(user), user)
    thread, runs = _make_chat(user)
    SavedRun.objects.filter(message_thread=thread).update(
        parent_version=pr.versions.get()
    )
    url = "/__/agent/fetch-conversations"
    body = dict(run_url=pr.get_app_url())
    assert len(client.post(url, json=body).json()) == 1
    delete_run(runs[0], user=user)
    assert client.post(url, json=body).json() == []


def test_deleted_error_survives_celery():
    error = pickle.loads(pickle.dumps(SavedRunDeleted()))

    assert isinstance(error, SavedRunDeleted)
    assert (error.message, error.status_code) == ("This run was deleted.", 400)


def test_preview_lists_exactly_what_is_deleted(asha):
    _, runs = _make_chat(asha)
    tool, saved_tool = _make_run(asha), _make_run(asha)
    _call_tool(runs[0], tool)
    _call_tool(runs[0], saved_tool)
    _publish(saved_tool, asha)
    _make_output("result", runs[1])
    shown = _make_output("shown", runs[1])
    _make_output("upload", runs[1], is_user_uploaded=True)
    _make_file("cached", saved_run=runs[1])
    _make_output("tool result", tool)
    _make_output("saved tool result", saved_tool)
    root = VideoBotsPage.get_root_pr()
    root.saved_run.state = dict(input_images=[shown.f_url])
    root.saved_run.save()

    preview = preview_run_delete(runs[0], user=asha)
    assert preview.runs == runs
    assert preview.tool_runs == [tool]
    assert [f.object_name for f in preview.files] == ["result.png", "tool result.png"]

    before = set(UploadedFile.objects.values_list("id", flat=True))
    delete_run(runs[0], user=asha)
    after = set(UploadedFile.objects.values_list("id", flat=True))
    assert before - after == {f.id for f in preview.files}


def test_recipe_page_files_are_kept(staff):
    sr = _make_run(staff)
    # the last one has a space in its name, and a NUL in a link must not break the lookup
    names = ["other", "shown", "banner", "in notes"]
    for name in names:
        _make_output(name, sr)
    urls = [
        f"https://storage.googleapis.com/{BUCKET}/{quote(name)}.png" for name in names
    ]
    root = VideoBotsPage.get_root_pr()
    root.saved_run.state = dict(
        input_images=[urls[1] + "?x=1", f"https://storage.googleapis.com/{BUCKET}/%00"]
    )
    root.saved_run.save()
    root.banner_url = urls[2]
    root.notes = f"see ![pic]({urls[3]}), ok"
    root.save()

    delete_run(sr, user=staff)

    kept = UploadedFile.objects.values_list("object_name", flat=True)
    assert set(kept) == {f"{name}.png" for name in names[1:]}


@pytest.mark.parametrize("field", ["default_image", "meta_image"])
def test_recipe_card_images_are_kept(staff, field):
    sr = _make_run(staff)
    image = _make_output("card", sr)
    metadata = Workflow(sr.workflow).get_or_create_metadata()
    setattr(metadata, field, image.f_url)
    metadata.save()
    delete_run(sr, user=staff)
    assert UploadedFile.objects.get() == image


def test_image_with_a_preview_on_a_recipe_card_is_kept(staff):
    sr = _make_run(staff)
    image = _make_output("card", sr)
    metadata = Workflow(sr.workflow).get_or_create_metadata()
    metadata.default_image = image.f_url.replace("card.png", "thumbs/card_400x400.png")
    metadata.save()
    delete_run(sr, user=staff)
    assert UploadedFile.objects.get() == image


def test_late_worker_keeps_recipe_card_images(staff):
    sr = _make_run(staff, is_deleted=True, state={})
    image = _make_file("card", saved_run=sr)
    metadata = Workflow(sr.workflow).get_or_create_metadata()
    late_state = dict(output_documents=[image.f_url])
    assert get_output_files([sr], state=late_state) == [image]
    metadata.default_image = image.f_url
    metadata.save()
    assert get_output_files([sr], state=late_state) == []


def test_deleted_chat_starts_no_more_tools(asha):
    sr = _make_run(asha)
    delete_run(sr, user=asha)
    count = SavedRun.objects.count()
    with pytest.raises(SavedRunDeleted):
        submit_api_call(
            page_cls=CompareLLMPage,
            query_params={},
            current_user=asha,
            workspace=_workspace(asha),
            request_body=dict(input_prompt="my phone number"),
            called_fn=CalledFunction(saved_run=sr, trigger=1),
        )
    assert SavedRun.objects.count() == count


def test_private_workflow_title_is_hidden_from_a_team_admin(asha, bob):
    team = _make_team(bob)
    _join(team, asha, WorkspaceRole.MEMBER)
    sr = _make_run(asha, workspace=team)
    _publish(sr, asha, title="Secret")
    with pytest.raises(RunDeleteRefused) as exc:
        delete_run(sr, user=bob)
    assert "Secret" not in exc.value.message
    assert "a private workflow of its creator" in exc.value.message


def test_file_that_is_still_uploading_is_retried(asha, storage):
    sr = _make_run(asha)
    late = _make_output("late", sr, is_uploading=True)
    delete_run(sr, user=asha)
    assert UploadedFile.objects.get() == late
    storage.bucket().blob.assert_not_called()

    UploadedFile.objects.update(is_uploading=False)
    files.tasks.purge_deleted_runs([sr.id], [late.id])
    assert not UploadedFile.objects.exists()


def test_purge_runs_now_if_it_cant_be_queued(asha):
    sr = _make_run(asha)
    _make_output("photo", sr)
    with mock.patch.object(
        files.tasks.purge_deleted_runs, "delay", side_effect=OSError("offline")
    ):
        delete_run(sr, user=asha)
    assert _reload(sr).is_deleted
    assert not UploadedFile.objects.exists()
    gui.realtime_push.assert_called_once()


def test_copy_for_a_bot_without_a_workspace_stays_out_of_ours(asha, bob):
    sr = _make_run(asha)
    bot = _make_bot(bob, saved_run=sr)
    BotIntegration.objects.filter(id=bot.id).update(workspace=None)
    delete_run(sr, user=asha)
    bot.refresh_from_db()
    assert (bot.saved_run.uid, bot.saved_run.workspace_id) == (bob.uid, None)


def test_deleted_analysis_script_is_not_queued(asha):
    script = _make_run(asha, workflow=Workflow.COMPARE_LLM)
    bot = _make_bot(asha)
    kept = BotIntegrationAnalysisRun.objects.create(
        bot_integration=bot, published_run=_publish(_make_run(asha), asha)
    )
    BotIntegrationAnalysisRun.objects.create(bot_integration=bot, saved_run=script)
    delete_run(script, user=asha)
    with mock.patch("bots.signals.msg_analysis.apply_async") as apply_async:
        apply_async.return_value.id = "task"
        Message.objects.create(
            conversation=Conversation.objects.create(bot_integration=bot),
            role="assistant",
            content="hi",
            saved_run=_make_run(asha),
        )
    assert [c.kwargs["kwargs"]["anal_id"] for c in apply_async.call_args_list] == [
        kept.id
    ]


def test_deleted_tool_run_is_not_in_the_api_output(asha):
    parent = _make_run(asha, state=dict(functions=[dict(url="x")]))
    tool_run = _make_run(asha, workflow=Workflow.COMPARE_LLM)
    _call_tool(parent, tool_run)
    assert len(parent.api_output()["called_functions"]) == 1
    delete_run(tool_run, user=asha)
    assert parent.api_output()["called_functions"] == []


def test_stats_page_of_a_bot_linked_to_a_deleted_run(
    transactional_db, force_authentication
):
    sr = _make_run(force_authentication)
    bot = _make_bot(force_authentication, saved_run=sr)
    delete_run(sr, user=force_authentication)
    path = f"/{VideoBotsPage.canonical_slug()}/integrations/{bot.api_integration_id()}/stats/"
    r = client.post(path, json={}, headers={"X-GOOEY-GUI-ROUTE": "1"})
    assert r.status_code == 200
    assert "Linked to a deleted run" in r.text


def test_new_turn_waits_for_a_concurrent_delete(asha):
    thread, runs = _make_chat(asha)
    page = _make_page(runs[-1], asha)
    assert page.current_sr.state

    def reply():
        gui.set_session_state(dict(input_prompt="next"))
        return page.create_new_run(message_thread=thread)

    _assert_waits_for_delete(runs[0], asha, reply)
    assert thread.saved_runs.count() == 3


def _assert_waits_for_delete(sr: SavedRun, user: AppUser, fn):
    futures = []

    def start_meanwhile(run):
        if futures:
            return
        futures.append(pool.submit(run_in_thread))
        # must block on the row lock, and not get in between
        with pytest.raises(FutureTimeout):
            futures[0].result(timeout=0.5)

    def run_in_thread():
        try:
            return fn()
        finally:
            connection.close()

    with ThreadPoolExecutor(1) as pool:
        with mock.patch("bots.delete_run._give_others_a_copy", start_meanwhile):
            delete_run(sr, user=user)
        with pytest.raises(SavedRunDeleted):
            futures[0].result(timeout=5)


def _fail_after(func):
    def wrapper(*args, **kwargs):
        func(*args, **kwargs)
        raise RuntimeError

    return wrapper


def _make_user(name: str) -> AppUser:
    return AppUser.objects.create(
        uid=name, email=f"{name}@example.com", is_anonymous=False, balance=0
    )


def _make_team(owner: AppUser) -> Workspace:
    team = Workspace(name="Team", created_by=owner)
    team.create_with_owner()
    return team


def _join(team: Workspace, user: AppUser, role: WorkspaceRole):
    WorkspaceMembership.objects.create(workspace=team, user=user, role=role)


def _make_chat(user: AppUser) -> tuple[MessageThread, list[SavedRun]]:
    thread = MessageThread.objects.create(title="my phone number")
    runs = [_make_run(user, message_thread=thread) for _ in range(3)]
    thread.first_run, thread.last_run = runs[0], runs[-1]
    thread.save()
    return thread, runs


def _make_run(user: AppUser, **kwargs) -> SavedRun:
    kwargs = (
        dict(
            workflow=Workflow.VIDEO_BOTS,
            run_id=uuid.uuid4().hex,
            uid=user.uid,
            workspace=_workspace(user),
            state=dict(input_prompt="my phone number"),
            run_time=datetime.timedelta(seconds=1),
        )
        | kwargs
    )
    sr = SavedRun.objects.create(**kwargs)
    SavedRun.objects.filter(id=sr.id).update(created_at=OLD, updated_at=OLD)
    return _reload(sr)


def _make_page(sr: SavedRun, user: AppUser) -> VideoBotsPage:
    query_params = dict(run_id=sr.run_id, uid=sr.uid)
    return VideoBotsPage(
        user=user,
        request=SimpleNamespace(user=user, session={}, query_params=query_params),
        query_params=query_params,
    )


def _make_bot(user: AppUser, **kwargs) -> BotIntegration:
    return BotIntegration.objects.create(
        name="bot",
        platform=Platform.WEB,
        created_by=user,
        workspace=_workspace(user),
        **kwargs,
    )


def _make_output(name: str, sr: SavedRun, **kwargs) -> UploadedFile:
    """A file that the run made and returned."""
    uploaded_file = _make_file(name, saved_run=sr, **kwargs)
    sr = _reload(sr)
    sr.state.setdefault("output_documents", []).append(uploaded_file.f_url)
    SavedRun.objects.filter(id=sr.id).update(state=sr.state)
    return uploaded_file


def _make_file(name: str, ext: str = "png", **kwargs) -> UploadedFile:
    bucket = kwargs.setdefault("bucket_name", BUCKET)
    return UploadedFile.objects.create(
        metadata=FileMetadata.objects.create(name=name),
        f_url=f"https://storage.googleapis.com/{bucket}/{quote(name)}.{ext}",
        object_name=f"{name}.{ext}",
        **kwargs,
    )


def _publish(
    sr: SavedRun,
    user: AppUser,
    title: str = "workflow",
    workspace: Workspace | None = None,
    lock: bool = True,
) -> PublishedRun:
    kwargs = dict(
        workflow=sr.workflow,
        published_run_id=uuid.uuid4().hex[:12],
        workspace=workspace or _workspace(user),
        title=title,
    )
    if not lock:
        # a workflow that somehow points at a deleted run
        return PublishedRun.objects.create(saved_run=sr, created_by=user, **kwargs)
    return PublishedRun.objects.create_with_version(saved_run=sr, user=user, **kwargs)


def _add_version(pr: PublishedRun, sr: SavedRun, user: AppUser):
    pr.add_version(
        user=user, saved_run=sr, title=pr.title, notes="", photo_url="", tags=None
    )


def _call_tool(sr: SavedRun, tool_run: SavedRun):
    CalledFunction.objects.create(
        saved_run=sr, function_run=tool_run, trigger=FunctionTrigger.prompt.db_value
    )


def _assert_refused(sr: SavedRun, user: AppUser, message: str):
    with pytest.raises(RunDeleteRefused, match=message):
        delete_run(sr, user=user)
    assert not _reload(sr).is_deleted


def _reload(sr: SavedRun) -> SavedRun:
    return SavedRun.objects.get(id=sr.id)


def _workspace(user: AppUser) -> Workspace:
    return user.get_or_create_personal_workspace()[0]
