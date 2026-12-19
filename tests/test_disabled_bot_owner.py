from types import SimpleNamespace

import gooey_gui as gui
import pytest
from furl import furl
from gooey_gui.core.renderer import NestingCtx, RenderTreeNode
from starlette.testclient import TestClient

from app_users.models import AppUser
from auth.token_authentication import DISABLED_ACCOUNT_ERROR_MESSAGE
from bots.admin import disable_bot_integrations, enable_bot_integrations
from bots.models import BotIntegration, Platform, SavedRun, Workflow
from bots.models.convo_msg import ConvoBlockedStatus
from daras_ai_v2 import bots
from daras_ai_v2.bots import BOT_DISABLED_ERROR
from daras_ai_v2.exceptions import UserError
from daras_ai_v2.integrations_tab import disabled_setting
from recipes.VideoBots import VideoBotsPage
from routers import twilio_api
from server import app
from workspaces.models import Workspace

client = TestClient(app)


@pytest.fixture
def owner(transactional_db):
    return AppUser.objects.create(uid="owner_uid", is_anonymous=False)


@pytest.fixture
def bi(owner):
    workspace = Workspace.objects.create(created_by=owner, is_personal=True)
    return BotIntegration.objects.create(
        name="test bot", platform=Platform.WEB, created_by=owner, workspace=workspace
    )


def test_stream_rejects_disabled_owner(bi, owner):
    owner.is_disabled = True
    owner.save()

    r = client.post(
        "/v3/integrations/stream/",
        json={"integration_id": bi.api_integration_id(), "input_text": "hi"},
        follow_redirects=False,
    )
    assert r.is_success, r.text

    r = client.get(str(furl(r.headers["Location"]).path), follow_redirects=False)
    assert r.status_code == 403, r.text
    assert r.json()["detail"] == DISABLED_ACCOUNT_ERROR_MESSAGE
    assert not bi.conversations.exists()


@pytest.mark.parametrize("platform", [p for p in Platform if p != Platform.WEB])
def test_stream_rejects_non_web_integration(bi, platform):
    bi.platform = platform
    bi.save()

    r = client.post(
        "/v3/integrations/stream/",
        json={"integration_id": bi.api_integration_id(), "input_text": "hi"},
        follow_redirects=False,
    )
    assert r.is_success, r.text

    r = client.get(str(furl(r.headers["Location"]).path), follow_redirects=False)
    assert r.status_code == 404, r.text
    assert not bi.conversations.exists()


def test_disabled_web_bot_replies_without_running(bi, owner):
    sr = SavedRun.objects.create(workflow=Workflow.VIDEO_BOTS, uid=owner.uid)
    bi.saved_run = sr
    bi.is_disabled = True
    bi.save()

    r = client.post(
        "/v3/integrations/stream/",
        json={"integration_id": bi.api_integration_id(), "input_prompt": "hi"},
        follow_redirects=False,
    )
    assert r.is_success, r.text

    r = client.get(str(furl(r.headers["Location"]).path), follow_redirects=False)
    assert r.is_success, r.text
    assert '"type":"conversation_start"' in r.text
    assert BOT_DISABLED_ERROR in r.text
    assert list(SavedRun.objects.all()) == [sr]


@pytest.mark.parametrize("platform", list(Platform))
def test_msg_handler_tells_user_bot_is_disabled(bi, platform):
    bi.platform = platform
    bi.is_disabled = True
    bi.save()

    sent = []
    bot = SimpleNamespace(
        bi=bi, page_cls=VideoBotsPage, send_msg=lambda **kwargs: sent.append(kwargs)
    )
    bots.msg_handler_raw(bot)
    assert sent == [dict(text=BOT_DISABLED_ERROR)]


@pytest.mark.parametrize("twilio_use_missed_call", [False, True])
@pytest.mark.parametrize("path", ["/__/twilio/voice/", "/__/twilio/voice/ws/"])
def test_twilio_call_tells_user_bot_is_disabled(
    twilio_bi, monkeypatch, path, twilio_use_missed_call
):
    twilio_bi.twilio_use_missed_call = twilio_use_missed_call
    twilio_bi.save()
    called_back = []
    monkeypatch.setattr(
        twilio_api, "callback_after_missed_call", lambda **kw: called_back.append(kw)
    )

    r = client.post(
        path,
        data=dict(
            AccountSid="test_account",
            CallSid="test_call",
            From="+12125552368",
            To="+13613043404",
        ),
    )
    assert r.is_success, r.text
    assert f"<Response><Say>{BOT_DISABLED_ERROR}</Say></Response>" in r.text
    assert not called_back


def test_livekit_call_refuses_disabled_bot(twilio_bi):
    from livekit_agent import LivekitVoice

    with pytest.raises(UserError) as exc_info:
        LivekitVoice(
            {
                "sip.trunkPhoneNumber": "+13613043404",
                "sip.phoneNumber": "+12125552368",
            },
            input_text="/extension ",
        )
    assert exc_info.value.message == BOT_DISABLED_ERROR
    assert not twilio_bi.conversations.exists()


@pytest.fixture
def twilio_bi(bi):
    bi.platform = Platform.TWILIO
    bi.twilio_phone_number = "+13613043404"
    bi.twilio_account_sid = "test_account"
    bi.is_disabled = True
    bi.save()
    return bi


def test_admin_actions_toggle_is_disabled(bi):
    modeladmin = SimpleNamespace(message_user=lambda request, message: None)
    qs = BotIntegration.objects.filter(id=bi.id)

    disable_bot_integrations(modeladmin, None, qs)
    bi.refresh_from_db()
    assert bi.is_disabled

    enable_bot_integrations(modeladmin, None, qs)
    bi.refresh_from_db()
    assert not bi.is_disabled


@pytest.mark.parametrize("is_disabled", [False, True])
def test_toggle_button_saves_only_is_disabled(bi, monkeypatch, is_disabled):
    bi.is_disabled = is_disabled
    bi.save()
    monkeypatch.setattr(gui, "button", lambda *args, **kwargs: True)
    monkeypatch.setattr(gui, "rerun", lambda: None)

    bi.name = "unsaved name"
    with NestingCtx(RenderTreeNode(name="root")):
        disabled_setting(bi)

    bi.refresh_from_db()
    assert bi.is_disabled is not is_disabled
    assert bi.name == "test bot"


def test_msg_handler_skips_disabled_owner(bi, owner, monkeypatch):
    calls = []
    monkeypatch.setattr(bots, "msg_handler_raw", calls.append)
    bot = SimpleNamespace(
        convo=SimpleNamespace(blocked_status=ConvoBlockedStatus.NORMAL), bi=bi
    )

    owner.is_disabled = True
    owner.save()
    bots.msg_handler(bot)
    assert calls == []


def test_is_owner_disabled(bi, owner):
    assert not bi.is_owner_disabled()

    # a different (disabled) creator inside an active workspace
    creator = AppUser.objects.create(
        uid="creator_uid", is_anonymous=False, is_disabled=True
    )
    bi.created_by = creator
    assert bi.is_owner_disabled()

    # an active creator inside a disabled owner's workspace
    creator.is_disabled = False
    owner.is_disabled = True
    bi.workspace.created_by = owner
    assert bi.is_owner_disabled()

    bi.created_by = None
    bi.workspace = None
    assert not bi.is_owner_disabled()
