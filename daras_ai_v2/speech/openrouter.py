from __future__ import annotations

import aifail
import requests

from daras_ai_v2 import settings
from daras_ai_v2.custom_enum import GooeyEnum
from daras_ai_v2.exceptions import UserError, raise_for_status
from daras_ai_v2.speech.audio import download_audio_within
from daras_ai_v2.speech.types import AsrRequest

# https://openrouter.ai/docs/guides/overview/multimodal/stt
OPENROUTER_MAX_UPLOAD_BYTES = 25_000_000

# https://cohere.com/blog/transcribe-2
COHERE_TRANSCRIBE_2_SUPPORTED = {
    "ar", "de", "el", "en", "es", "fr", "it", "ja", "ko", "nl", "pl", "pt", "vi", "zh",
}  # fmt: skip

# https://learn.microsoft.com/en-us/azure/ai-services/speech-service/mai-transcribe
MAI_TRANSCRIBE_SUPPORTED = {
    "af", "ar", "as", "az", "bg", "bn", "bs", "ca", "cs", "cy", "da", "de", "el", "en", "es", "et", "fa", "fi", "fil",
    "fr", "gl", "gu", "he", "hi", "hr", "hu", "hy", "id", "is", "it", "ja", "jv", "kk", "kn", "ko", "lt", "lv", "mk",
    "ml", "mr", "ms", "my", "nb", "ne", "nl", "or", "pa", "pl", "pt", "ro", "ru", "sk", "sl", "sr", "sv", "sw", "ta",
    "te", "th", "tr", "uk", "ur", "vi", "yue", "zh",
}  # fmt: skip

# https://huggingface.co/nvidia/NVIDIA-Nemotron-3.5-Transcribe-30B-A4B
NEMOTRON_TRANSCRIBE_SUPPORTED = {
    "ar", "bg", "bn", "cs", "da", "de", "el", "en", "es", "et", "fi", "fr", "he", "hi", "hr", "hu", "id", "it", "ja",
    "ko", "lt", "lv", "mr", "mt", "nl", "pl", "pt", "ro", "ru", "sk", "sl", "sv", "ta", "te", "th", "tl", "tr", "uk",
    "vi", "zh",
}  # fmt: skip

OPENROUTER_TTS_VOICES = {
    "george": "George", "sarah": "Sarah", "adam": "Adam", "alice": "Alice", "bella": "Bella", "bill": "Bill",
    "brian": "Brian", "callum": "Callum", "charlie": "Charlie", "chris": "Chris", "daniel": "Daniel", "eric": "Eric",
    "harry": "Harry", "jessica": "Jessica", "laura": "Laura", "liam": "Liam", "lily": "Lily", "matilda": "Matilda",
    "river": "River", "roger": "Roger", "will": "Will",
}  # fmt: skip


class OpenRouterTTSModels(GooeyEnum):
    eleven_v4 = "elevenlabs/eleven-v4"
    eleven_v4_turbo = "elevenlabs/eleven-v4-turbo"


DEFAULT_OPENROUTER_TTS_MODEL = OpenRouterTTSModels.eleven_v4


def openrouter_asr(request: AsrRequest) -> dict:
    """A model that has no timestamps rejects with_timestamps with a 400."""
    data = {"model": request.model_id, "response_format": "json"}
    language = request.get_supported_language()
    if language:
        data["language"] = language
    if request.with_timestamps:
        data["response_format"] = "verbose_json"
        data["timestamp_granularities[]"] = ["segment", "word"]
    file = download_audio_within(
        request.audio_url, request.size, OPENROUTER_MAX_UPLOAD_BYTES
    )
    result = _openrouter_post(
        "/audio/transcriptions", data=data, files={"file": file}
    ).json()
    chunks = [
        {
            "timestamp": (chunk["start"], chunk["end"]),
            "text": chunk.get("text") or chunk.get("word") or "",
            "speaker": chunk.get("speaker"),
        }
        for chunk in result.get("segments") or result.get("words") or []
    ]
    return {"text": result["text"], "chunks": chunks}


def openrouter_tts(text: str, tts_settings: dict) -> bytes:
    """The speech as an mp3."""
    voice = tts_settings.get("openrouter_tts_voice") or "george"
    if voice not in OPENROUTER_TTS_VOICES:
        raise UserError(f"Unsupported OpenRouter voice: {voice!r}")

    audio = _openrouter_post(
        "/audio/speech",
        json={
            "model": get_openrouter_tts_model(tts_settings).value,
            "input": text,
            "voice": voice,
            "response_format": "mp3",
        },
    ).content
    if not audio:
        raise ValueError("OpenRouter returned no audio.")
    return audio


def get_openrouter_tts_model(tts_settings: dict) -> OpenRouterTTSModels:
    return (
        OpenRouterTTSModels.get(tts_settings.get("openrouter_tts_model"))
        or DEFAULT_OPENROUTER_TTS_MODEL
    )


@aifail.retry_if(aifail.http_should_retry)
def _openrouter_post(path: str, **kwargs) -> requests.Response:
    if not settings.OPENROUTER_API_KEY:
        raise UserError("OpenRouter is not configured: missing OPENROUTER_API_KEY")
    response = requests.post(
        settings.OPENROUTER_BASE_URL + path,
        headers={"Authorization": f"Bearer {settings.OPENROUTER_API_KEY}"},
        **kwargs,
    )
    raise_for_status(response)
    return response
