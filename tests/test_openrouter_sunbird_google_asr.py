from unittest.mock import MagicMock, patch

import pytest

from daras_ai_v2 import settings
from daras_ai_v2.asr import (
    GEMINI_TRANSCRIBE_SUPPORTED,
    AsrModels,
    asr_supported_languages,
    run_asr,
)
from daras_ai_v2.exceptions import UserError
from daras_ai_v2.language_filters import (
    are_languages_same,
    normalised_lang_in_collection,
)

WAV_PATH = f"speech-test/{settings.GCS_PUBLIC_MEDIA_PATH}/a.wav"
WAV_URL = f"https://storage.googleapis.com/{WAV_PATH}"
WAV = (WAV_URL, 32_044, 1.0)


@pytest.fixture(autouse=True)
def api_keys(monkeypatch):
    monkeypatch.setattr(settings, "GCS_PUBLIC_BUCKET_NAME", "speech-test")
    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "or-test")
    monkeypatch.setattr(settings, "SUNBIRD_API_KEY", "sb-test")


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
                    },
                    "finishReason": "STOP",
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
    with google_auth(google_session({"candidates": [{"finishReason": "STOP"}]})):
        assert transcribe(MagicMock(), "gemini_transcribe_1") == ""


@pytest.mark.parametrize(
    "result, reason",
    [
        (
            {
                "candidates": [
                    {
                        "content": {"parts": [{"text": "hi"}]},
                        "finishReason": "MAX_TOKENS",
                    }
                ]
            },
            "MAX_TOKENS",
        ),
        ({"promptFeedback": {"blockReason": "SAFETY"}}, "SAFETY"),
        ({}, "None"),
    ],
)
def test_unfinished_gemini_transcribe_is_an_error(result, reason):
    with google_auth(google_session(result)), pytest.raises(UserError, match=reason):
        transcribe(MagicMock(), "gemini_transcribe_1")


@pytest.mark.parametrize(
    "tag, model, expected",
    [
        ("zh", "gemini_transcribe_1", "cmn-Hans-CN"),
        ("zh-TW", "gemini_transcribe_1", "cmn-Hans-CN"),
        ("yue", "gemini_transcribe_1", "yue-Hant-HK"),
        ("no", "gemini_transcribe_1", "nb-NO"),
        ("no", "mai_transcribe_2_5", "nb"),
        ("cmn", "mai_transcribe_2_5", "zh"),
        ("zh", "seamless_m4t_v2", "cmn"),
    ],
)
def test_equivalent_language_codes(tag, model, expected):
    languages = asr_supported_languages[AsrModels[model]]
    assert normalised_lang_in_collection(tag, languages) == expected
    assert are_languages_same(tag, expected)


def test_gemini_transcribe_languages_are_ordered():
    """The first code of a language is its default, so a set won't do."""
    assert isinstance(GEMINI_TRANSCRIBE_SUPPORTED, list)
    assert len(GEMINI_TRANSCRIBE_SUPPORTED) == len(set(GEMINI_TRANSCRIBE_SUPPORTED))


def transcribe(post, selected_model, language=None, **kwargs):
    audio = MagicMock(status_code=200, content=b"wav")
    with (
        patch("daras_ai_v2.asr.audio_url_to_wav_url", return_value=WAV),
        patch("daras_ai_v2.asr.safe_requests.get", return_value=audio),
        patch("daras_ai_v2.openrouter.requests.post", post),
        patch("usage_costs.cost_utils.record_cost_auto"),
    ):
        return run_asr(WAV_URL, selected_model, language, **kwargs)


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
