from unittest.mock import MagicMock, patch

import pytest

from daras_ai_v2 import settings
from daras_ai_v2.asr import (
    GEMINI_TRANSCRIBE_SUPPORTED,
    download_audio_within,
    run_asr,
    run_translate,
)
from daras_ai_v2.exceptions import UserError
from daras_ai_v2.text_to_speech_settings_widgets import TextToSpeechProviders
from recipes.TextToSpeech import TextToSpeechPage
from usage_costs.models import ModelSku

WAV_PATH = f"{settings.GS_BUCKET_NAME}/{settings.GS_MEDIA_PATH}/a.wav"
WAV_URL = f"https://storage.googleapis.com/{WAV_PATH}"
WAV = (WAV_URL, 32_044, 1.0)
SPEECH_URL = "https://example.com/speech.mp3"


@pytest.fixture(autouse=True)
def api_keys(monkeypatch):
    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "or-test")
    monkeypatch.setattr(settings, "SUNBIRD_API_KEY", "sb-test")
    monkeypatch.setattr(settings, "SARVAM_API_KEY", "sv-test")


# ASR


@pytest.mark.parametrize(
    "selected_model, model_id",
    [
        ("mai_transcribe_2_5", "microsoft/mai-transcribe-2.5"),
        ("cohere_transcribe_2", "cohere/transcribe-2"),
        ("nemotron_3_5_transcribe", "nvidia/nemotron-3.5-transcribe"),
    ],
)
def test_openrouter_asr_request(selected_model, model_id):
    post = mock_post({"text": "hi"})
    assert transcribe(post, selected_model, "fr-CA") == "hi"
    assert post.call_args.args == ("https://openrouter.ai/api/v1/audio/transcriptions",)
    assert post.call_args.kwargs["headers"] == {"Authorization": "Bearer or-test"}
    assert post.call_args.kwargs["files"] == {"file": ("audio.wav", b"wav")}
    assert post.call_args.kwargs["data"] == {
        "model": model_id,
        "response_format": "json",
        "language": "fr",
    }


@pytest.mark.parametrize(
    "timed",
    [
        {"segments": [{"start": 0, "end": 1.5, "text": "hi", "speaker": 2}]},
        {"words": [{"start": 0, "end": 1.5, "word": "hi", "speaker": 2}]},
    ],
)
def test_openrouter_asr_timestamps(timed):
    post = mock_post({"text": "hi", **timed})
    assert transcribe(post, "cohere_transcribe_2", output_format="json") == {
        "text": "hi",
        "chunks": [{"timestamp": (0, 1.5), "text": "hi", "speaker": 2}],
    }
    assert post.call_args.kwargs["data"]["response_format"] == "verbose_json"


def test_openrouter_needs_a_key(monkeypatch):
    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "")
    with pytest.raises(UserError, match="OPENROUTER_API_KEY"):
        transcribe(mock_post({}), "cohere_transcribe_2")


def test_sunflower_asr():
    post = mock_post(
        {
            "audio_transcription": "hi",
            "segments": [{"start": 0, "end": 1, "text": "hi"}],
        }
    )
    assert transcribe(post, "sunflower_asr", "lg", output_format="json") == {
        "text": "hi",
        "chunks": [{"timestamp": (0, 1), "text": "hi", "speaker": None}],
    }
    assert post.call_args.kwargs["data"] == {"language": "lug", "timestamps": "true"}


def test_sunflower_asr_rejects_what_it_would_get_wrong():
    with pytest.raises(UserError, match="requires a language"):
        transcribe(mock_post({}), "sunflower_asr", None)
    with pytest.raises(UserError, match="too long"):
        transcribe(mock_post({"was_audio_trimmed": True}), "sunflower_asr", "lug")


def test_gemini_transcribe():
    words = [{"word": "hi", "endOffset": "0.400s"}]
    session = google_session(
        {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {"text": "hi", "audioTranscription": {"words": words}}
                        ]
                    }
                }
            ]
        }
    )
    with google_auth(session):
        assert transcribe(
            MagicMock(), "gemini_transcribe_1", "en", output_format="json"
        ) == {
            "text": "hi",
            "chunks": [{"timestamp": (0, 0.4), "text": "hi", "speaker": None}],
        }
    body = session.post.call_args.kwargs["json"]
    assert body["generation_config"]["audio_transcription_config"] == {
        "language_codes": ["en-US"],
        "word_timestamp": True,
    }
    [part] = body["contents"][0]["parts"]
    assert part["file_data"]["file_uri"] == f"gs://{WAV_PATH}"


def test_gemini_transcribe_of_silence():
    with google_auth(google_session({"candidates": [{}]})):
        assert transcribe(MagicMock(), "gemini_transcribe_1") == ""


def test_gemini_transcribe_languages_are_ordered():
    """The first code of a language is its default, so a set won't do."""
    assert isinstance(GEMINI_TRANSCRIBE_SUPPORTED, list)
    assert len(GEMINI_TRANSCRIBE_SUPPORTED) == len(set(GEMINI_TRANSCRIBE_SUPPORTED))


def test_big_audio_is_sent_as_mp3():
    response = MagicMock(status_code=200, content=b"wav")
    with (
        patch("daras_ai_v2.asr.requests.get", return_value=response),
        patch("daras_ai_v2.asr.ffmpeg") as ffmpeg,
    ):
        assert download_audio_within(WAV_URL, 10, 1_000_000)[0] == "audio.wav"
        assert not ffmpeg.called
        assert download_audio_within(WAV_URL, 2_000_000, 1_000_000)[0] == "audio.mp3"
        assert ffmpeg.called


# translation


def test_google_llm_translate_bills_input_and_output():
    session = google_session({"translations": [{"translatedText": "habari"}]})
    with google_auth(session), patch("usage_costs.cost_utils.record_cost_auto") as cost:
        assert run_translate(["hello"], "sw", "en-US", model="google_llm") == ["habari"]
    body = session.post.call_args.kwargs["json"]
    assert body["model"].endswith("us-central1/models/general/translation-llm")
    assert body["source_language_code"] == "en"
    cost.assert_called_once_with("google-translate-llm", ModelSku.characters, 11)


@pytest.mark.parametrize("source, sent", [("en", "eng"), ("auto", None), (None, None)])
def test_sunflower_translate(source, sent):
    post = mock_post({"output": {"translated_text": "gyebale"}})
    with patch("daras_ai_v2.sunbird.requests.post", post):
        assert run_translate(["hello"], "lg", source, model="sunflower") == ["gyebale"]
    body = post.call_args.kwargs["json"]
    assert body["target_language"] == "lug"
    assert body.get("source_language") == sent


# TTS


def test_openrouter_tts():
    post = MagicMock(return_value=MagicMock(status_code=200, content=b"mp3"))
    with patch("daras_ai_v2.openrouter.requests.post", post):
        speak(tts_provider="OPENROUTER", openrouter_tts_voice="sarah")
    assert post.call_args.kwargs["json"] == {
        "model": "elevenlabs/eleven-v4",
        "input": "hello",
        "voice": "sarah",
        "response_format": "mp3",
    }


def test_elevenlabs_voices_on_openrouter_need_a_paying_user():
    with pytest.raises(UserError, match="purchase"):
        speak(tts_provider="OPENROUTER", paying=False)


@pytest.mark.parametrize(
    "model, path",
    [
        ("eleven_v4", "text-to-dialogue"),
        ("eleven_multilingual_v2", "text-to-speech/v1"),
    ],
)
def test_elevenlabs_endpoint(model, path):
    post = MagicMock(return_value=MagicMock(status_code=200, content=b"mp3"))
    with patch("recipes.TextToSpeech.requests.post", post):
        speak(
            tts_provider="ELEVEN_LABS",
            elevenlabs_model=model,
            elevenlabs_voice_id="v1",
        )
    assert post.call_args.args == (f"https://api.elevenlabs.io/v1/{path}",)
    assert post.call_args.kwargs["json"]["model_id"] == model


def test_sunbird_tts_defaults_to_the_first_voice_of_the_language():
    post = mock_post({"audio_url": SPEECH_URL})
    get = MagicMock(return_value=MagicMock(status_code=200, content=b"wav"))
    with (
        patch("daras_ai_v2.sunbird.requests.post", post),
        patch("daras_ai_v2.sunbird.requests.get", get),
    ):
        speak(tts_provider="SUNBIRD", sunbird_tts_language="lg")
    assert post.call_args.kwargs["json"]["language"] == "lug"
    assert post.call_args.kwargs["json"]["voice"] == "Namuli"


@pytest.mark.parametrize(
    "state, error",
    [
        (dict(sarvam_tts_speaker="shubh"), "speaker"),
        (dict(sarvam_tts_language="ml-IN"), "language"),
    ],
)
def test_bulbul_v4_rejects_what_only_v3_has(state, error):
    with pytest.raises(UserError, match=error):
        speak(tts_provider="SARVAM", sarvam_tts_model="bulbul_v4_flash", **state)


# helpers


def transcribe(post, selected_model, language=None, **kwargs):
    audio = MagicMock(status_code=200, content=b"wav")
    with (
        patch("daras_ai_v2.asr.audio_url_to_wav_url", return_value=WAV),
        patch("daras_ai_v2.asr.requests.get", return_value=audio),
        patch("daras_ai_v2.openrouter.requests.post", post),
        patch("usage_costs.cost_utils.record_cost_auto"),
    ):
        return run_asr(WAV_URL, selected_model, language, **kwargs)


def speak(*, tts_provider: str, paying: bool = True, **state):
    page = TextToSpeechPage()
    with (
        patch.object(page, "is_current_user_paying", return_value=paying),
        patch.object(page, "is_current_user_admin", return_value=False),
        patch("recipes.TextToSpeech.upload_file_from_bytes", return_value=SPEECH_URL),
        patch("usage_costs.cost_utils.record_cost_auto"),
    ):
        state |= {
            "text_prompt": "hello",
            "tts_provider": TextToSpeechProviders[tts_provider].name,
        }
        list(page.run(state))
    assert state["audio_url"] == SPEECH_URL


def mock_post(result: dict) -> MagicMock:
    response = MagicMock(status_code=200)
    response.json.return_value = result
    return MagicMock(return_value=response)


def google_session(result: dict) -> MagicMock:
    return MagicMock(post=mock_post(result))


def google_auth(session: MagicMock):
    return patch(
        "daras_ai_v2.asr.get_google_auth_session", return_value=(session, "project")
    )
