import importlib
import io
import struct
import wave
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from django.apps import apps

from ai_models.models import AIModelSpec
from bots.models import AppUser, SavedRun
from daras_ai_v2.asr import (
    TranslationModels,
    run_translate,
    AKS_ASR_MODELS,
    asr_model_ids,
    AsrModels,
    audio_bytes_to_wav,
    get_asr_pricing_key,
    run_asr,
    wav_duration_seconds,
)
from daras_ai_v2.base import BasePage
from daras_ai_v2.base_v2 import format_credits_as_dollars
from daras_ai_v2.text_to_speech_settings_widgets import TextToSpeechProviders
from gooey_gui.core.state import set_session_state
from recipes.Lipsync import LipsyncPage
from recipes.LipsyncTTS import LipsyncTTSPage
from recipes.TextToSpeech import TextToSpeechPage, get_tts_pricing_key
from recipes.VideoBots import VideoBotsPage
from recipes.asr_page import AsrPage
from usage_costs.cost_utils import record_cost_auto
from usage_costs.models import ModelCategory, ModelPricing, ModelSku, UsageCost
from usage_costs.twilio_usage_cost import IVRPlatformMedium

GOOGLE = TextToSpeechProviders.GOOGLE_TTS
CHARACTERS = ModelSku.characters
INTRON = dict(intron_asr=MagicMock(return_value={"audio_transcript": "hi"}))


@pytest.fixture
def asr_tts_pricing(transactional_db):
    """The pricing rows the data migration adds; tests run without migrations."""
    schema_editor = SimpleNamespace(connection=SimpleNamespace(alias="default"))
    pricing = importlib.import_module("usage_costs.migrations.0047_asr_tts_pricing")
    pricing.add_asr_tts_pricing(apps, schema_editor)
    pricing = importlib.import_module("usage_costs.migrations.0048_translation_pricing")
    pricing.add_translation_pricing(apps, schema_editor)
    pricing = importlib.import_module(
        "usage_costs.migrations.0049_saaras_v4_scribe_v3_sarvam_translate_pricing"
    )
    pricing.add_pricing(apps, schema_editor)
    pricing = importlib.import_module(
        "usage_costs.migrations.0051_openrouter_gemini_bulbul_v4_pricing"
    )
    pricing.add_pricing(apps, schema_editor)


@pytest.fixture
def user(transactional_db):
    return AppUser.objects.create(uid="test_user", is_anonymous=False, balance=0)


# ASR


@pytest.mark.parametrize("metadata_bytes", [0, 1_000_000])
def test_wav_duration_is_read_by_ffprobe(tmp_path, metadata_bytes):
    """Metadata chunks don't count as audio."""
    path = tmp_path / "audio.wav"
    path.write_bytes(wav_bytes(10, metadata_bytes))
    assert wav_duration_seconds(str(path)) == pytest.approx(10)


def wav_bytes(seconds: float, metadata_bytes: int) -> bytes:
    """A 16 kHz mono 16-bit wav of silence, with a metadata chunk before it."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(16_000)
        f.writeframes(b"\0\0" * int(16_000 * seconds))
    data = buf.getvalue()
    if not metadata_bytes:
        return data
    chunk = b"LIST" + struct.pack("<I", metadata_bytes) + b"\0" * metadata_bytes
    data = data[:36] + chunk + data[36:]
    return data[:4] + struct.pack("<I", len(data) - 8) + data[8:]


def test_a_wav_with_no_audio_has_no_duration():
    """An empty voice message converts without an error."""
    data = wav_bytes(0, 0)
    assert audio_bytes_to_wav(data) == (data, len(data), 0)


def test_api_asr_records_and_charges_audio_seconds(asr_tts_pricing, user):
    page, sr = make_page(AsrPage, user, {"selected_model": "intron"})
    assert asr_run(sr, "intron", 600, **INTRON) == "hi"
    [cost] = UsageCost.objects.filter(saved_run=sr)
    assert cost.pricing.model_id == "intron-voice"
    assert cost.pricing.sku == ModelSku.audio_seconds
    # 10 minutes at $0.17
    assert float(cost.dollar_amount) == pytest.approx(1.70)
    assert page.get_price_roundoff(sr.state) == 170


def test_modal_asr_records_gpu_time(asr_tts_pricing, user):
    _, sr = make_page(AsrPage, user)
    sravaani = MagicMock()
    sravaani.return_value.run.remote.return_value = {"text": "hi"}
    with (
        patch("modal.Cls.from_name", return_value=sravaani),
        # an hour of GPU time
        patch("daras_ai_v2.asr.time.monotonic", side_effect=[0.0, 3600.0]),
    ):
        assert asr_run(sr, "sravaani_v1", 90) == "hi"
    [cost] = UsageCost.objects.filter(saved_run=sr)
    assert cost.pricing.sku == ModelSku.gpu_ms
    assert float(cost.dollar_amount) == pytest.approx(1.10)


@pytest.mark.parametrize(
    "selected_model, patches, reported",
    [
        # call_celery_task records its GPU time against the queue
        (
            "whisper_large_v2",
            dict(call_celery_task=MagicMock(return_value={"text": "hi"})),
            False,
        ),
        # no published price: keeps the per-word price, and Sentry hears of it
        (
            "ghana_nlp_asr_v2",
            dict(
                requests=MagicMock(
                    **{"post.return_value.json.return_value": {"text": "hi"}}
                ),
                raise_for_status=MagicMock(),
            ),
            True,
        ),
    ],
)
def test_asr_without_a_minute_price_records_nothing(
    asr_tts_pricing, user, selected_model, patches, reported
):
    _, sr = make_page(AsrPage, user)
    with patch("sentry_sdk.capture_message") as capture_message:
        assert asr_run(sr, selected_model, 90, **patches) == "hi"
    assert not UsageCost.objects.filter(saved_run=sr).exists()
    assert capture_message.called == reported


def test_mansa_is_sent_the_wav_duration(asr_tts_pricing, user):
    _, sr = make_page(AsrPage, user)
    mansa = MagicMock()
    mansa.return_value.json.return_value = {"data": {"transcript": "hi"}}
    audio = MagicMock(content=b"\0", status_code=200)
    with patch("daras_ai_v2.asr.requests.get", return_value=audio):
        assert asr_run(sr, "mansa", 6, "en", _call_mansa_transcribe=mansa) == "hi"
    assert mansa.call_args.kwargs["json"]["durationSeconds"] == 6


def test_every_asr_model_is_billed():
    """A model is billed by run_asr, or on our AKS GPUs by call_celery_task."""
    models = set(AsrModels) - AsrModels._deprecated()
    assert models <= asr_model_ids.keys()
    assert {
        model for model in models if not get_asr_pricing_key(model)
    } == AKS_ASR_MODELS


def test_asr_models_have_a_price_row(asr_tts_pricing):
    no_published_price = {
        AsrModels.ghana_nlp_asr_v2,
        AsrModels.mansa,
        AsrModels.sunflower_asr,
    }
    for model in set(AsrModels) - AsrModels._deprecated() - AKS_ASR_MODELS:
        model_id, sku = get_asr_pricing_key(model)
        has_price = ModelPricing.objects.filter(model_id=model_id, sku=sku).exists()
        assert has_price == (model not in no_published_price), model


@pytest.mark.parametrize(
    "selected_model, expected",
    [
        # $0.17 a minute
        ("intron", "17 credits per minute of audio (Intron Voice)"),
        ("sravaani_v1", "1.83 credits per minute of GPU time (SraVaani 1.0)"),
        ("mms_1b_all", "6.12 credits per minute of GPU time (MMS 1B)"),
        ("whisper_large_v2", "Billed by GPU time"),
        # no published price
        ("ghana_nlp_asr_v2", "1 credit for 25 words ≈ 0.04 per word"),
    ],
)
def test_asr_cost_note(asr_tts_pricing, user, selected_model, expected):
    page, _ = make_page(AsrPage, user)
    set_session_state({"selected_model": selected_model})
    assert page.get_cost_note() == expected


# TTS


@pytest.mark.parametrize(
    "provider, state, expected",
    [
        (TextToSpeechProviders.OPEN_AI, {}, ("tts-1", CHARACTERS)),
        (
            TextToSpeechProviders.OPEN_AI,
            {"openai_tts_model": "gpt_4_o_mini"},
            ("gpt-4o-mini-tts", CHARACTERS),
        ),
        (TextToSpeechProviders.GEMINI_TTS, {}, ("gemini-3.8-flash-tts", CHARACTERS)),
        (TextToSpeechProviders.SARVAM, {}, ("bulbul:v3", CHARACTERS)),
        (
            TextToSpeechProviders.SARVAM,
            {"sarvam_tts_model": "bulbul_v4_flash"},
            ("bulbul:v4-flash", CHARACTERS),
        ),
        (TextToSpeechProviders.OPENROUTER, {}, ("elevenlabs/eleven-v4", CHARACTERS)),
        (
            TextToSpeechProviders.OPENROUTER,
            {"openrouter_tts_model": "eleven_v4_turbo"},
            ("elevenlabs/eleven-v4-turbo", CHARACTERS),
        ),
        (TextToSpeechProviders.INTRON, {}, ("sahara-v2.5", CHARACTERS)),
        # on Modal
        (TextToSpeechProviders.MMS_TTS, {}, ("mms-tts", ModelSku.gpu_ms)),
        (GOOGLE, {}, ("Neural2", CHARACTERS)),
        (GOOGLE, {"google_voice_name": "en-IN-Chirp3-HD-Aoede"}, ("Chirp3-HD", CHARACTERS)),
        (GOOGLE, {"google_voice_name": "cmn-CN-Wavenet-A"}, ("Wavenet", CHARACTERS)),
        (GOOGLE, {"google_voice_name": "en-US-Journey-D"}, ("Chirp3-HD", CHARACTERS)),
        (GOOGLE, {"google_voice_name": " en-US-Studio-O "}, ("Studio", CHARACTERS)),
    ],
)  # fmt: skip
def test_tts_pricing_key(asr_tts_pricing, provider, state, expected):
    assert get_tts_pricing_key(provider, state) == expected
    model_id, sku = expected
    assert ModelPricing.objects.filter(model_id=model_id, sku=sku).exists()


@pytest.mark.parametrize(
    "provider, state, expected",
    [
        # no published price: no price row
        (TextToSpeechProviders.GHANA_NLP, {}, ("ghana-nlp-tts", CHARACTERS)),
        (TextToSpeechProviders.UBERDUCK, {}, ("uberduck", CHARACTERS)),
        (TextToSpeechProviders.SUNBIRD, {}, ("sunflower-tts", CHARACTERS)),
        # keeps its own price
        (TextToSpeechProviders.ELEVEN_LABS, {}, None),
        # call_celery_task bills its GPU time
        (TextToSpeechProviders.BARK, {}, None),
        # a type with no price of its own: the run keeps the flat price
        (GOOGLE, {"google_voice_name": "en-US-News-K"}, None),
    ],
)
def test_tts_without_a_price_row(asr_tts_pricing, provider, state, expected):
    assert get_tts_pricing_key(provider, state) == expected
    if expected:
        model_id, sku = expected
        assert not ModelPricing.objects.filter(model_id=model_id, sku=sku).exists()


@pytest.mark.parametrize(
    "voice, model_id",
    [("en-US-Ava:DragonHDLatestNeural", "neural-hd"), ("en-US-JennyNeural", "neural")],
)
def test_azure_hd_voices_have_their_own_price(asr_tts_pricing, voice, model_id):
    """The price comes from the voice name, so the cost note of the page does
    not depend on Azure's voice list."""
    with patch("recipes.TextToSpeech.azure_tts_voices") as azure_tts_voices:
        pricing_key = get_tts_pricing_key(
            TextToSpeechProviders.AZURE_TTS, {"azure_voice_name": voice}
        )
    assert not azure_tts_voices.called
    assert pricing_key == (model_id, CHARACTERS)
    assert ModelPricing.objects.filter(model_id=model_id, sku=CHARACTERS).exists()


@pytest.mark.parametrize(
    "state, expected",
    [
        # $160 for 1M characters
        (
            {"tts_provider": "GOOGLE_TTS", "google_voice_name": "en-US-Studio-O"},
            "16 credits per 1,000 characters (Google Studio)",
        ),
        ({"tts_provider": "MMS_TTS"}, "Billed by the GPU time of the speech"),
        ({"tts_provider": "BARK"}, "Billed by the GPU time of the speech"),
        # no published price
        ({"tts_provider": "GHANA_NLP"}, ""),
    ],
)
def test_tts_cost_note(asr_tts_pricing, user, state, expected):
    page, _ = make_page(TextToSpeechPage, user)
    set_session_state(state)
    assert page.get_cost_note() == expected


def test_tts_run_records_and_is_charged_its_characters(asr_tts_pricing, user):
    state = {
        "tts_provider": "GOOGLE_TTS",
        "google_voice_name": "en-US-Studio-O",
        "text_prompt": "x" * 100_000,
    }
    page, sr = make_page(TextToSpeechPage, user, state)
    with (
        patch("celeryapp.tasks.get_running_saved_run", return_value=sr),
        patch("google.cloud.texttospeech.TextToSpeechClient"),
        patch("recipes.TextToSpeech.upload_file_from_bytes", return_value="url"),
    ):
        list(page.run(state))
    [cost] = UsageCost.objects.filter(saved_run=sr)
    assert cost.pricing.model_id == "Studio"
    # $160 for 1M characters: $16 for 100K
    assert page.get_price_roundoff(state) == 1600


@pytest.mark.parametrize(
    "state, expected",
    [
        # 0.079 credits a character
        ({"tts_provider": "ELEVEN_LABS", "text_prompt": "x" * 1000}, 79),
        # no published price
        ({"tts_provider": "GHANA_NLP", "text_prompt": "hello"}, TextToSpeechPage.price),
    ],
)
def test_tts_without_recorded_usage_keeps_its_old_price(
    asr_tts_pricing, user, state, expected
):
    page, _ = make_page(TextToSpeechPage, user, state)
    assert page.get_price_roundoff(state) == expected


def test_charge_rounds_away_float_noise(asr_tts_pricing, user):
    page, _ = make_page(TextToSpeechPage, user)
    with patch.object(TextToSpeechPage, "get_raw_price", return_value=3.0000000001):
        assert page.get_price_roundoff({}) == 3


# Lipsync


@pytest.mark.parametrize(
    "state, expected",
    [
        ({"tts_provider": "ELEVEN_LABS"}, True),
        # Lipsync doesn't charge for these
        ({"tts_provider": "GOOGLE_TTS"}, False),
        ({}, False),
    ],
)
def test_lipsync_notes_show_only_a_tts_price_it_charges(
    asr_tts_pricing, user, state, expected
):
    page, _ = make_page(LipsyncTTSPage, user)
    set_session_state(state)
    notes = page.additional_notes()
    assert "Lipsync cost:" in notes
    assert ("TTS cost:" in notes) == expected


@pytest.mark.parametrize("api_key, tts_credits", [("test-key", 0), (None, 79)])
def test_lipsync_charges_tts_only_without_the_users_own_key(user, api_key, tts_credits):
    import gooey_gui as gui
    from managed_secrets.models import ManagedSecret

    page, _ = make_page(LipsyncTTSPage, user)
    set_session_state(
        dict(
            tts_provider="ELEVEN_LABS",
            elevenlabs_api_key=api_key,
            elevenlabs_voice_id="voice",
            text_prompt="x" * 1000,
        )
    )
    with (
        patch.object(
            ManagedSecret.objects, "get", side_effect=ManagedSecret.DoesNotExist
        ),
        patch.object(BasePage, "is_current_user_paying", return_value=True),
        patch("recipes.LipsyncTTS.safety_checker"),
        patch("recipes.TextToSpeech.settings.ELEVEN_LABS_API_KEY", "our-key"),
        patch("recipes.TextToSpeech.requests.post") as post,
        patch("recipes.TextToSpeech.upload_file_from_bytes", return_value="url"),
        patch.object(LipsyncPage, "run", return_value=iter(())),
    ):
        post.return_value.status_code = 200
        list(page.run(gui.session_state))
    assert post.call_args.kwargs["headers"]["xi-api-key"] == (api_key or "our-key")
    lipsync = LipsyncPage.get_raw_price(page, gui.session_state)
    assert page.get_raw_price(gui.session_state) - lipsync == pytest.approx(tts_credits)


# Agent


def test_agent_notes_group_usage_by_label(asr_tts_pricing, user):
    page, sr = make_page(VideoBotsPage, user, {"tts_provider": "GOOGLE_TTS"})
    with patch("celeryapp.tasks.get_running_saved_run", return_value=sr):
        for name, tokens in [("claude_sonnet_5", 100), ("claude_sonnet_5_eu", 200)]:
            AIModelSpec.objects.create(
                name=name,
                model_id=name,
                label="Claude Sonnet 5",
                category=AIModelSpec.Categories.llm,
            )
            ModelPricing.objects.create(
                model_id=name,
                model_name=name,
                sku=ModelSku.llm_prompt,
                category=ModelCategory.LLM,
                provider=1,
                unit_cost="0.01",
                unit_quantity=100,
            )
            record_cost_auto(name, ModelSku.llm_prompt, tokens)
        record_cost_auto("chirp_3", ModelSku.audio_seconds, 600)
        record_cost_auto("Studio", ModelSku.characters, 100_000)
    # 10 minutes at $0.016, and 100K characters at $160 / 1M
    expected = {"Claude Sonnet 5": 3, "Chirp 3": 16, "Google Studio": 1600}
    set_session_state({"selected_model": "claude_sonnet_5"})
    parts = dict(page.get_cost_parts())
    assert parts == {**expected, "Per run": page.PROFIT_CREDITS}


def test_agent_ivr_only_keeps_base_credit_without_agrillm_surcharge(user):
    state = {"selected_model": "agrillm_qwen3_30b", "input_audio": "wss://example.com"}
    page, sr = make_page(VideoBotsPage, user, state)
    set_session_state(state)
    pricing = ModelPricing.objects.create(
        model_id=IVRPlatformMedium.twilio_voice.value,
        model_name="Twilio",
        sku=ModelSku.ivr_call,
        category=ModelCategory.IVR,
        provider=1,
        unit_cost="0.01",
        unit_quantity=60,
    )
    with patch("celeryapp.tasks.get_running_saved_run", return_value=sr):
        for _ in range(2):
            record_cost_auto(pricing.model_id, pricing.sku, 60)
    # Each minute costs 1.5 credits, rounded up separately.
    assert dict(page.get_cost_parts()) == {
        "LLM": 1,
        "2 min call": 4,
        "Per run": page.PROFIT_CREDITS,
    }
    assert page.get_raw_price(state) == 5 + page.PROFIT_CREDITS


@pytest.mark.parametrize(
    "api_key, asr_seconds, expected",
    [
        # no usage recorded: 1 credit, 3 per run, 7.9 for 100 characters
        (None, 0, 1 + 3 + 7.9),
        # the user's own ElevenLabs key: no TTS charge
        ("my-key", 0, 1 + 3),
        # 10 minutes of Chirp 3 recorded: 16 credits, as a Decimal
        (None, 600, 16 + 3 + 7.9),
    ],
)
def test_elevenlabs_agent_pays_its_tts_by_characters(
    asr_tts_pricing, user, api_key, asr_seconds, expected
):
    state = {
        "tts_provider": "ELEVEN_LABS",
        "elevenlabs_api_key": api_key,
        "raw_tts_text": ["x" * 100],
    }
    page, sr = make_page(VideoBotsPage, user, state)
    if asr_seconds:
        with patch("celeryapp.tasks.get_running_saved_run", return_value=sr):
            record_cost_auto("chirp_3", ModelSku.audio_seconds, asr_seconds)
    assert float(page.get_raw_price(state)) == pytest.approx(expected)


def test_a_part_under_a_credit_shows_as_less_than_a_cent():
    assert format_credits_as_dollars(0.06) == "<$0.01"
    assert format_credits_as_dollars(3) == "$0.03"


def test_agent_keeps_custom_key_for_all_replies_without_saving_or_billing_it(user):
    import gooey_gui as gui
    from managed_secrets.models import ManagedSecret

    state = dict(
        tts_provider="ELEVEN_LABS",
        elevenlabs_api_key="test-key",
        elevenlabs_model="eleven_multilingual_v2",
        elevenlabs_voice_id="voice",
    )
    page, _ = make_page(VideoBotsPage, user)
    set_session_state(state)
    response = SimpleNamespace(raw_tts_text=["hello", "world"])
    with (
        patch.object(
            ManagedSecret.objects, "get", side_effect=ManagedSecret.DoesNotExist
        ),
        patch("recipes.TextToSpeech.requests.post") as post,
        patch("recipes.TextToSpeech.upload_file_from_bytes", return_value="url"),
    ):
        post.return_value.status_code = 200
        list(
            page.tts_step(
                SimpleNamespace(llm_is_audio_model=False),
                SimpleNamespace(**state),
                response,
            )
        )
    assert [call.kwargs["headers"]["xi-api-key"] for call in post.call_args_list] == [
        "test-key"
    ] * 2
    assert gui.session_state["elevenlabs_api_key"] == "****"
    assert (
        page.get_raw_price({**gui.session_state, "raw_tts_text": response.raw_tts_text})
        == 4
    )


@pytest.mark.parametrize(
    "key, preview", [("test-key", "****"), ("sk-abc012345678901234xyz", "sk-abc...xyz")]
)
def test_tts_run_with_a_raw_elevenlabs_key_is_not_charged(user, key, preview):
    import gooey_gui as gui
    from daras_ai_v2.exceptions import UserError
    from managed_secrets.models import ManagedSecret

    page, _ = make_page(TextToSpeechPage, user)
    set_session_state(
        dict(
            tts_provider="ELEVEN_LABS",
            elevenlabs_api_key=key,
            elevenlabs_voice_id="voice",
            text_prompt="x" * 100,
        )
    )
    with (
        patch.object(
            ManagedSecret.objects, "get", side_effect=ManagedSecret.DoesNotExist
        ),
        patch("recipes.TextToSpeech.requests.post") as post,
        patch("recipes.TextToSpeech.upload_file_from_bytes", return_value="url"),
    ):
        post.return_value.status_code = 200
        state = dict(gui.session_state)
        list(page.run(state))
        assert state["elevenlabs_api_key"] == preview
        assert gui.session_state["elevenlabs_api_key"] == preview
        assert TextToSpeechPage().get_raw_price(state) == 0
        with pytest.raises(UserError, match="masked preview"):
            list(page.run(state))
    post.assert_called_once()
    assert post.call_args.kwargs["headers"]["xi-api-key"] == key


# Translation


def test_translation_models_have_a_price_row(asr_tts_pricing):
    no_published_price = {TranslationModels.ghana_nlp, TranslationModels.sunflower}
    for model in TranslationModels:
        if model.is_asr_model or model in no_published_price:
            continue
        assert ModelPricing.objects.filter(
            model_id=model.model_id, sku=CHARACTERS
        ).exists()


@pytest.mark.parametrize(
    "model, source, quantities",
    [
        ("google", "fr", [1000, 1000]),
        # Hindi may be in Latin script, so it is also sent to detect_language
        ("google", "hi", [2000, 1000, 1000]),
        ("lelapa", "zul_Latn", [1000, 1000]),
        # no published price
        ("ghana_nlp", "tw", []),
        # already in the target language: nothing is sent
        ("google", "en", []),
    ],
)
def test_translation_records_what_the_provider_charges(
    transactional_db, asr_tts_pricing, user, model, source, quantities
):
    _, sr = make_page(AsrPage, user)
    translate(sr, ["x" * 1000] * 2, model, source)
    recorded = UsageCost.objects.filter(saved_run=sr).values_list("quantity", flat=True)
    assert sorted(recorded) == sorted(quantities)


def test_asr_page_charges_its_translation(transactional_db, asr_tts_pricing, user):
    page, sr = make_page(AsrPage, user)
    asr_run(sr, "intron", 600, **INTRON)
    translate(sr, ["x" * 10_000], "google", "fr")
    # 10 minutes at $0.17, and 10K characters at $20 / 1M
    assert page.get_price_roundoff({"output_text": ["hi"]}) == 170 + 20


def test_asr_without_a_price_keeps_its_word_price_when_translated(
    transactional_db, asr_tts_pricing, user
):
    """The translation must not replace the charge for the transcription."""
    page, sr = make_page(AsrPage, user)
    translate(sr, ["x" * 100], "google", "fr")
    assert page.get_price_roundoff({"output_text": ["word " * 999 + "word"]}) == 40


def test_agent_pays_for_and_lists_its_translation(
    transactional_db, asr_tts_pricing, user
):
    page, sr = make_page(VideoBotsPage, user)
    translate(sr, ["x" * 10_000], "google", "fr")
    assert float(page.get_raw_price({})) == 20 + page.PROFIT_CREDITS
    set_session_state({"selected_model": "gpt_4_o"})
    assert dict(page.get_cost_parts())["Google Translate"] == 20


def test_asr_cost_note_shows_the_translation_price(asr_tts_pricing, user):
    page, _ = make_page(AsrPage, user)
    set_session_state({"selected_model": "intron", "translation_model": "google"})
    assert page.get_cost_note() == (
        "17 credits per minute of audio (Intron Voice)"
        " + 2 credits per 1,000 characters (Google Translate)"
    )


def translate(sr, texts, model, source):
    """Run a translation to English with the provider calls mocked, as `sr`."""
    languages = {"en": "English", "fr": "French", "hi": "Hindi", "tw": "Twi"}
    session = MagicMock()
    session.post.return_value.json.return_value = {
        "translations": [{"translatedText": "hi"}]
    }
    response = MagicMock(status_code=200)
    response.json.return_value = {"translation": [{"translated_text": "hi"}]}
    client = MagicMock()
    client.return_value.detect_language.side_effect = lambda texts: [
        {"language": source} for _ in texts
    ]
    with (
        patch("celeryapp.tasks.get_running_saved_run", return_value=sr),
        patch("google.cloud.translate_v2.Client", client),
        patch.multiple(
            "daras_ai_v2.asr",
            google_translate_target_languages=lambda: languages,
            ghana_nlp_translate_target_languages=lambda: languages,
            get_google_auth_session=lambda: (session, "project"),
            raise_for_status=MagicMock(),
        ),
        patch("daras_ai_v2.asr.requests.post", return_value=response),
        patch("daras_ai_v2.asr._call_ghana_nlp_raw", return_value="hi"),
    ):
        run_translate(texts, "en", source, model=model)


def make_page(page_cls, user, state=None):
    """A saved run of the page's workflow, and the page that shows it."""
    sr = SavedRun.objects.create(
        workflow=page_cls.workflow, run_id="run", uid=user.uid, state=state or {}
    )
    page = page_cls(user=user, query_params=dict(run_id=sr.run_id, uid=user.uid))
    return page, sr


def asr_run(sr, selected_model: str, seconds: float, language=None, **patches):
    """Run ASR on a wav of `seconds`, with the provider calls in `patches`
    mocked, as the running saved run `sr`."""
    wav = ("gs://bucket/audio.wav", 44 + int(32_000 * seconds), seconds)
    with (
        patch("celeryapp.tasks.get_running_saved_run", return_value=sr),
        patch("daras_ai_v2.asr.audio_url_to_wav_url", return_value=wav),
        patch.multiple("daras_ai_v2.asr", **patches) if patches else nullcontext(),
    ):
        return run_asr("https://example.com/a.mp3", selected_model, language=language)
