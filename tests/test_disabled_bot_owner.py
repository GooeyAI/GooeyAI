from types import SimpleNamespace

import gooey_gui as gui
import pytest
from furl import furl
from gooey_gui.core.renderer import NestingCtx, RenderTreeNode
from starlette.testclient import TestClient

from app_users.models import AppUser
from auth.token_authentication import DISABLED_ACCOUNT_ERROR_MESSAGE
from bots.admin import disable_web_integrations, enable_web_integrations
from bots.models import BotIntegration, Platform, SavedRun, Workflow
from bots.models.convo_msg import ConvoBlockedStatus
from daras_ai_v2 import bots
from daras_ai_v2.bots import WEB_DISABLED_ERROR
from daras_ai_v2.integrations_tab import web_disabled_setting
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


def test_disabled_web_integration_replies_without_running(bi, owner):
    sr = SavedRun.objects.create(workflow=Workflow.VIDEO_BOTS, uid=owner.uid)
    bi.saved_run = sr
    bi.web_disabled = True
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
    assert WEB_DISABLED_ERROR in r.text
    assert list(SavedRun.objects.all()) == [sr]


def test_admin_actions_toggle_only_web_integrations(bi, owner):
    whatsapp_bi = BotIntegration.objects.create(
        name="whatsapp bot", platform=Platform.WHATSAPP, created_by=owner
    )
    modeladmin = SimpleNamespace(message_user=lambda request, message: None)
    qs = BotIntegration.objects.filter(id__in=[bi.id, whatsapp_bi.id])

    disable_web_integrations(modeladmin, None, qs)
    bi.refresh_from_db()
    whatsapp_bi.refresh_from_db()
    assert bi.web_disabled
    assert not whatsapp_bi.web_disabled

    enable_web_integrations(modeladmin, None, qs)
    bi.refresh_from_db()
    assert not bi.web_disabled


@pytest.mark.parametrize("web_disabled", [False, True])
def test_toggle_button_saves_only_web_disabled(bi, monkeypatch, web_disabled):
    bi.web_disabled = web_disabled
    bi.save()
    monkeypatch.setattr(gui, "button", lambda *args, **kwargs: True)
    monkeypatch.setattr(gui, "rerun", lambda: None)

    bi.name = "unsaved name"
    with NestingCtx(RenderTreeNode(name="root")):
        web_disabled_setting(bi)

    bi.refresh_from_db()
    assert bi.web_disabled is not web_disabled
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
