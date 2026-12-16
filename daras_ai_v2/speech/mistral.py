from __future__ import annotations

from daras_ai_v2 import settings
from daras_ai_v2.speech.audio import download_audio
from daras_ai_v2.speech.types import AsrRequest

VOXTRAL_SUPPORTED = {
    "en", "zh", "hi", "es", "ar", "fr", "pt", "ru", "de", "ja", "ko", "it", "nl"
}  # fmt: skip


def voxtral_asr(request: AsrRequest) -> str:
    from daras_ai_v2.language_model import get_openai_client

    audio = download_audio(request.audio_url)
    client = get_openai_client(
        request.model_id,
        base_url="https://api.mistral.ai/v1/",
        api_key=settings.MISTRAL_API_KEY,
    )
    return client.audio.transcriptions.create(
        model=request.model_id,
        file=(request.audio_url, audio),
        language=request.language,
    ).text
