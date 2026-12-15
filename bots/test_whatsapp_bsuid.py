from unittest.mock import patch

import pytest
from starlette.background import BackgroundTasks

from bots.models import BotIntegration, Platform
from bots.tasks import send_broadcast_msg
from daras_ai_v2.bots import BotIntegrationLookupFailed, _handle_interactive_msg
from daras_ai_v2.facebook_bots import (
    WhatsappBot,
    block_wa_number,
    retrieve_wa_media_by_id,
    unblock_wa_number,
)
from number_cycling.models import SharedPhoneNumber
from routers.facebook_api import fb_webhook

BSUID = "GH.1234567890123456"
PHONE = "14155552671"
METADATA = {"phone_number_id": "123456"}
pytestmark = pytest.mark.django_db


def test_webhook_surfaces_missing_whatsapp_sender():
    value = {"metadata": METADATA, "messages": [message()]}
    with pytest.raises(ValueError, match="Missing WhatsApp sender"):
        fb_webhook(
            BackgroundTasks(),
            {
                "object": "whatsapp_business_account",
                "entry": [{"changes": [{"value": value}]}],
            },
        )


@patch("daras_ai_v2.facebook_bots.requests.post")
def test_bsuid_webhook_and_broadcast(post):
    post.return_value.status_code = 200
    post.return_value.json.return_value = {"messages": [{"id": "sent"}]}
    bi = BotIntegration.objects.create(
        platform=Platform.WHATSAPP, wa_phone_number_id="123456"
    )
    tasks = BackgroundTasks()
    value = {
        "metadata": METADATA,
        "messages": [{"type": "unsupported"}, message(from_user_id=BSUID)],
    }
    response = fb_webhook(
        tasks,
        {
            "object": "whatsapp_business_account",
            "entry": [{"changes": [{"value": value}]}],
        },
    )
    assert response.status_code == 200
    [task] = tasks.tasks
    bot = task.args[0]
    assert bot.convo.unique_user_id() == BSUID
    assert not bot.convo.wa_phone_number
    assert bot._send_msg(text="Hello " * 300) == "sent"
    assert post.call_count > 1
    chunks = post.call_count
    with patch("bots.tasks.save_msg_pair_to_db"):
        send_broadcast_msg(bi_id=bi.pk, convo_ids=[bot.convo.pk], text="Hello")
    assert post.call_count == chunks + 1
    for call in post.call_args_list:
        assert call.args[0] == "https://graph.facebook.com/v27.0/123456/messages"
        payload = call.kwargs["json"]
        assert "preview_url" not in payload
        assert payload["text"]["preview_url"] is True
        assert payload["recipient"] == BSUID
        assert "to" not in payload


@pytest.mark.parametrize("phone_first", [True, False])
@patch("daras_ai_v2.facebook_bots.requests.post")
def test_link_whatsapp_sender(post, phone_first):
    post.return_value.status_code = 200
    post.return_value.json.return_value = {"messages": [{"id": "sent"}]}
    shared = SharedPhoneNumber.objects.create(
        platform=Platform.WHATSAPP,
        wa_phone_number_id="123456",
        wa_phone_number="+16502530000",
    )
    BotIntegration.objects.create(
        platform=Platform.WHATSAPP, shared_phone_number=shared, extension_number=12345
    )
    phone = {"from": PHONE}
    private = {"from_user_id": BSUID}
    first = phone if phone_first else private
    bot = WhatsappBot(message("/extension 12345 hello", **first), METADATA)
    assert bot.get_input_text() == "hello"
    for sender in [phone | private, phone, private]:
        current = WhatsappBot(message(**sender), METADATA)
        assert current.convo.pk == bot.convo.pk
        assert current.convo.wa_phone_number.as_e164 == "+" + PHONE
        assert current.convo.wa_bsuid == BSUID
        current._send_msg(text="hello")
        assert (
            post.call_args.args[0] == "https://graph.facebook.com/v27.0/123456/messages"
        )
        payload = post.call_args.kwargs["json"]
        if "from" in sender:
            assert payload["to"] == PHONE
            assert "recipient" not in payload
        else:
            assert payload["recipient"] == BSUID
            assert "to" not in payload
    with pytest.raises(BotIntegrationLookupFailed):
        WhatsappBot(message("/disconnect", **private), METADATA)
    assert not shared.users.exists()


@patch("daras_ai_v2.facebook_bots.requests.post")
def test_bsuid_reply_button_round_trip(post):
    post.return_value.status_code = 200
    post.return_value.json.return_value = {"messages": [{"id": "wamid.buttons"}]}
    BotIntegration.objects.create(
        platform=Platform.WHATSAPP, wa_phone_number_id="123456"
    )
    bot = WhatsappBot(message(from_user_id=BSUID), METADATA)
    sent_id = bot.send_msg(text="Continue? <button>Yes</button>")
    payload = post.call_args.kwargs["json"]
    assert sent_id == "wamid.buttons"
    assert payload["recipient"] == BSUID
    assert "to" not in payload
    [button] = payload["interactive"]["action"]["buttons"]
    pressed = WhatsappBot(
        {
            "id": "wamid.press",
            "type": "interactive",
            "from_user_id": BSUID,
            "context": {"id": sent_id},
            "interactive": {"type": "button_reply", "button_reply": button["reply"]},
        },
        METADATA,
    )
    assert pressed.convo.pk == bot.convo.pk
    assert pressed.get_interactive_msg_info().context_msg_id == sent_id
    assert _handle_interactive_msg(pressed) == "Yes"


@patch("daras_ai_v2.facebook_bots.requests")
def test_whatsapp_graph_endpoints(requests):
    BotIntegration.objects.create(
        platform=Platform.WHATSAPP, wa_phone_number_id="123456"
    )
    bot = WhatsappBot(message(from_user_id=BSUID), METADATA)
    bot.mark_read()
    requests.post.assert_called_once()
    assert (
        requests.post.call_args.args[0]
        == "https://graph.facebook.com/v27.0/123456/messages"
    )
    assert requests.post.call_args.kwargs["json"] == {
        "messaging_product": "whatsapp",
        "status": "read",
        "message_id": "wamid.test",
        "typing_indicator": {"type": "text"},
    }

    block_wa_number("123456", PHONE)
    unblock_wa_number("123456", PHONE)
    for call in [requests.post.call_args, requests.delete.call_args]:
        assert call.args[0] == "https://graph.facebook.com/v27.0/123456/block_users"
        assert call.kwargs["json"]["block_users"] == [{"user": PHONE}]

    requests.get.return_value.status_code = 200
    requests.get.return_value.json.return_value = {
        "url": "https://example.com/media",
        "mime_type": "audio/ogg",
    }
    requests.get.return_value.content = b"audio"
    assert retrieve_wa_media_by_id("789") == (b"audio", "audio/ogg")
    assert [call.args[0] for call in requests.get.call_args_list] == [
        "https://graph.facebook.com/v27.0/789",
        "https://example.com/media",
    ]


def test_existing_phone_and_bsuid_histories_stay_separate():
    BotIntegration.objects.create(
        platform=Platform.WHATSAPP, wa_phone_number_id="123456"
    )
    phone = {"from": PHONE}
    by_phone = WhatsappBot(message(**phone), METADATA).convo
    by_id = WhatsappBot(message(from_user_id=BSUID), METADATA).convo
    both = WhatsappBot(message(from_user_id=BSUID, **phone), METADATA).convo
    assert both.pk == by_id.pk
    assert not both.wa_phone_number
    by_phone.refresh_from_db()
    assert not by_phone.wa_bsuid


def test_distinct_bsuid_does_not_inherit_phone_history():
    BotIntegration.objects.create(
        platform=Platform.WHATSAPP, wa_phone_number_id="123456"
    )
    phone = {"from": PHONE}
    original = WhatsappBot(message(from_user_id=BSUID, **phone), METADATA)
    other = WhatsappBot(message(from_user_id="GH.9876543210987654", **phone), METADATA)
    assert original.convo.pk != other.convo.pk
    assert not other.convo.wa_phone_number
    assert (
        WhatsappBot(message(from_user_id=BSUID), METADATA).convo.pk == original.convo.pk
    )


def message(body="hello", **sender):
    return {"type": "text", "id": "wamid.test", "text": {"body": body}, **sender}
