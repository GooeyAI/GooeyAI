from unittest.mock import MagicMock, patch

import pytest

from daras_ai_v2.asr import AsrModels, run_asr, run_translate
from daras_ai_v2.exceptions import UserError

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
        patch("daras_ai_v2.asr.audio_url_to_wav_url", return_value=WAV),
        patch("daras_ai_v2.asr.sarvam_saaras_asr", return_value={"text": text}) as asr,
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
        patch("daras_ai_v2.asr.audio_url_to_wav_url", return_value=WAV),
        patch("daras_ai_v2.asr.requests.get", return_value=MagicMock(status_code=200)),
        patch("daras_ai_v2.asr.requests.post", return_value=response) as post,
    ):
        assert run_asr(WAV[0], selected_model, "hin") == "hi"
    assert post.call_args.kwargs["data"] == {
        "model_id": model_id,
        "language_code": "hin",
    }


@pytest.mark.parametrize(
    "model, model_id, max_len",
    [
        ("sarvam_mayura_v1", "mayura:v1", 1000),
        ("sarvam_translate_v1", "sarvam-translate:v1", 2000),
    ],
)
def test_sarvam_translation_splits_at_the_models_limit(model, model_id, max_len):
    sent = sarvam_translate(["I am going home. " * 300], "hi", "en", model)
    assert len(sent) > 1
    for body in sent:
        assert body["model"] == model_id
        assert body["source_language_code"] == "en-IN"
        assert body["target_language_code"] == "hi-IN"
    assert max_len / 2 < max(len(body["input"]) for body in sent) <= max_len


def test_sarvam_translate_covers_languages_mayura_lacks():
    [body] = sarvam_translate(["hello"], "mai", "en", "sarvam_translate_v1")
    assert body["target_language_code"] == "mai-IN"
    with pytest.raises(UserError):
        sarvam_translate(["hello"], "mai", "en", "sarvam_mayura_v1")


@pytest.mark.parametrize("source", [None, "auto"])
def test_only_mayura_detects_the_source_language(source):
    [body] = sarvam_translate(["hello"], "hi", source, "sarvam_mayura_v1")
    assert body["source_language_code"] == "auto"
    with pytest.raises(UserError, match="requires a source language"):
        sarvam_translate(["hello"], "hi", source, "sarvam_translate_v1")


def test_saaras_v4_can_translate_speech():
    assert AsrModels.saaras_v4.supports_speech_translation()


def sarvam_translate(texts, target, source, model) -> list[dict]:
    """The request bodies sent to Sarvam for a translation."""
    response = MagicMock(status_code=200)
    response.json.return_value = {"translated_text": "hi"}
    with (
        patch("daras_ai_v2.asr.requests.post", return_value=response) as post,
        patch("daras_ai_v2.asr.record_translation_cost"),
    ):
        run_translate(texts, target, source, model=model)
    return [call.kwargs["json"] for call in post.call_args_list]
