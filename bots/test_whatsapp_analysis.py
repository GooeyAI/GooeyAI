import datetime
import json
from unittest.mock import patch

import plotly.graph_objects as go
import pytest
import pytz
from django.db.models.functions import TruncDay
from django.utils import timezone

from app_users.models import AppUser
from bots.models import (
    BotIntegration,
    BotIntegrationAnalysisRun,
    Conversation,
    Feedback,
    Message,
    Platform,
    SavedRun,
)
from bots.tasks import msg_analysis
from daras_ai_v2.bots import build_system_vars
from recipes.VideoBotsStats import exec_export_fn, get_tabular_data
from widgets.copilot_stats_plots import plot_active_users
from workspaces.models import Workspace

BSUID = "GH.1234567890123456"
OTHER_BSUID = "GH.9876543210987654"
pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("phone", ["", "+14155552671"])
def test_chat_exports_and_analysis_tables(phone):
    bi, convo, answer = interleaved_chats(phone)
    Feedback.objects.create(message=answer, rating=Feedback.Rating.POSITIVE)
    messages = Message.objects.filter(conversation__bot_integration=bi)
    [row] = messages.to_json()
    assert "wa_bsuid" not in row
    assert row["name"] == (convo.wa_phone_number.as_international if phone else BSUID)
    assert row["user_message"] == "First question"
    for details in [
        "Messages",
        "Conversations",
        "Feedback Positive",
        "Answered Successfully",
    ]:
        df = get_tabular_data(
            bi=bi,
            tz=pytz.utc,
            conversations=bi.conversations.all(),
            messages=messages,
            details=details,
            sort_by="Name",
        )
        assert "WhatsApp BSUID" not in df.columns
        assert row["name"] in df["Name"].values
        assert row["name"] in df.to_csv(index=False)
        if details == "Feedback Positive":
            assert df.iloc[0]["Question (EN)"] == "First question"
        if details == "Answered Successfully":
            assert df.iloc[0]["User Message (EN)"] == "First question"


def test_scheduled_export_includes_bsuid():
    bi, _, _ = interleaved_chats()
    bi.workspace = Workspace(created_by=AppUser())
    with (
        patch(
            "recipes.VideoBotsStats.upload_file_from_bytes",
            return_value="https://example.com/messages.json",
        ) as upload,
        patch.object(SavedRun, "submit_api_call"),
    ):
        exec_export_fn(bi, SavedRun(), None)
    [row] = json.loads(upload.call_args.kwargs["data"])
    assert row["name"] == BSUID
    assert row["user_message"] == "First question"


def test_non_whatsapp_export_keeps_existing_columns():
    bi = BotIntegration.objects.create(platform=Platform.WEB)
    convo = bi.conversations.create(web_user_id="web-user")
    convo.messages.create(role="user", content="Question")
    convo.messages.create(role="assistant", content="Answer")
    [row] = convo.messages.to_json()
    assert "wa_bsuid" not in row
    df = get_tabular_data(
        bi=bi,
        tz=pytz.utc,
        conversations=bi.conversations.all(),
        messages=convo.messages.all(),
        details="Messages",
        sort_by="Name",
    )
    assert "WhatsApp BSUID" not in df.columns


def test_analysis_inherits_saved_bsuid_and_correct_question():
    bi, convo, answer = interleaved_chats()
    system_vars, _ = build_system_vars(convo, "wamid.test", None)
    answer.saved_run = SavedRun.objects.create(state={"variables": system_vars})
    answer.save(update_fields=["saved_run"])
    # Reanalysis should use the identity recorded at the time of the message.
    convo.wa_bsuid = None
    convo.save(update_fields=["wa_bsuid"])
    analysis = BotIntegrationAnalysisRun.objects.create(
        bot_integration=bi,
        saved_run=SavedRun.objects.create(
            state={"variables": {"user_wa_bsuid": "placeholder"}}
        ),
    )
    result = SavedRun.objects.create(state={"output_text": {"model": ['{"score": 1}']}})
    with (
        patch.object(
            SavedRun, "submit_api_call", return_value=(None, result)
        ) as submit,
        patch.object(SavedRun, "wait_for_celery_result"),
    ):
        msg_analysis(msg_id=answer.pk, anal_id=analysis.pk, countdown=None)
    variables = submit.call_args.kwargs["request_body"]["variables"]
    assert variables["user_wa_bsuid"] == BSUID
    assert variables["user_msg"] == "First question"
    assert variables["user_msg_local"] == "First local question"
    answer.refresh_from_db()
    assert answer.analysis_result["score"] == 1


def test_active_users_counts_distinct_private_senders():
    bi, _, answer = interleaved_chats()
    other = bi.conversations.get(wa_bsuid=OTHER_BSUID)
    other.messages.create(role="assistant", content="Second answer")
    assert bi.conversations.distinct_by_user_id().order_by().count() == 2
    messages = Message.objects.filter(conversation__bot_integration=bi)
    assert messages.distinct_by_user_id().order_by().count() == 2
    fig = go.Figure(layout_grid_rows=1)
    plot_active_users(
        fig,
        bi,
        answer.created_at - datetime.timedelta(minutes=1),
        timezone.now(),
        TruncDay,
        "D",
    )
    assert sum(fig.data[0].y) == 2


def interleaved_chats(phone=""):
    bi = BotIntegration.objects.create(platform=Platform.WHATSAPP, name="Test bot")
    convo = Conversation.objects.create(
        bot_integration=bi, wa_bsuid=BSUID, wa_phone_number=phone
    )
    other = Conversation.objects.create(bot_integration=bi, wa_bsuid=OTHER_BSUID)
    convo.messages.create(
        role="user", content="First question", display_content="First local question"
    )
    other.messages.create(role="user", content="Other question")
    answer = convo.messages.create(
        role="assistant", content="Answer", analysis_result={"Answered": True}
    )
    return bi, convo, answer
