from unittest.mock import MagicMock, patch

import pytest

from daras_ai_v2.speech.asr import AsrModels, run_asr

WAV = ("https://example.com/a.wav", 32_044, 1.0)


@pytest.mark.parametrize(
    "selected_model, model_id",
    [("saaras_v3", "saaras:v3"), ("saaras_v4", "saaras:v4")],
)
@pytest.mark.parametrize(
    "target, mode, text", [(None, "transcribe", "नमस्ते"), ("en", "translate", "hello")]
)
def test_saaras_sends_its_model_id(selected_model, model_id, target, mode, text):
    with (
        patch("daras_ai_v2.speech.asr.audio_url_to_wav_url", return_value=WAV),
        patch("daras_ai_v2.settings.SARVAM_API_KEY", "test"),
        patch("daras_ai_v2.speech.sarvam.download_audio", return_value=b"audio"),
        patch(
            "daras_ai_v2.speech.sarvam._saaras_batch_asr",
            return_value={"transcript": text},
        ) as asr,
    ):
        assert (
            run_asr(WAV[0], selected_model, "hi", speech_translation_target=target)
            == text
        )
    assert asr.call_args.kwargs["model_id"] == model_id
    assert asr.call_args.kwargs["language_code"] == "hi-IN"
    assert asr.call_args.kwargs["mode"] == mode


@pytest.mark.parametrize(
    "selected_model, model_id",
    [("elevenlabs", "scribe_v1"), ("elevenlabs_scribe_v3", "scribe_v3")],
)
def test_scribe_sends_its_model_id(selected_model, model_id):
    response = MagicMock(status_code=200)
    response.json.return_value = {"text": "hi", "words": []}
    with (
        patch("daras_ai_v2.speech.asr.audio_url_to_wav_url", return_value=WAV),
        patch(
            "daras_ai_v2.speech.audio.requests.get",
            return_value=MagicMock(status_code=200),
        ),
        patch(
            "daras_ai_v2.speech.elevenlabs.requests.post", return_value=response
        ) as post,
    ):
        assert run_asr(WAV[0], selected_model, "hin") == "hi"
    assert post.call_args.kwargs["data"] == {
        "model_id": model_id,
        "language_code": "hin",
    }


def test_saaras_v4_can_translate_speech():
    assert AsrModels.saaras_v4.supports_speech_translation()
