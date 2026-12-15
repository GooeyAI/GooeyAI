import aifail
import requests

from daras_ai_v2 import settings
from daras_ai_v2.exceptions import UserError, raise_for_status

# https://openrouter.ai/docs/guides/overview/multimodal/stt
OPENROUTER_MAX_UPLOAD_BYTES = 25_000_000

OPENROUTER_TTS_VOICES = {
    "george": "George", "sarah": "Sarah", "adam": "Adam", "alice": "Alice", "bella": "Bella", "bill": "Bill",
    "brian": "Brian", "callum": "Callum", "charlie": "Charlie", "chris": "Chris", "daniel": "Daniel", "eric": "Eric",
    "harry": "Harry", "jessica": "Jessica", "laura": "Laura", "liam": "Liam", "lily": "Lily", "matilda": "Matilda",
    "river": "River", "roger": "Roger", "will": "Will",
}  # fmt: skip


def openrouter_asr(
    *,
    model_id: str,
    filename: str,
    audio: bytes,
    language: str | None,
    with_timestamps: bool,
) -> dict:
    """Transcribe the audio, as {text, chunks}. A model that has no timestamps
    rejects with_timestamps with a 400."""
    data = {"model": model_id, "response_format": "json"}
    if language:
        data["language"] = language
    if with_timestamps:
        data["response_format"] = "verbose_json"
        data["timestamp_granularities[]"] = ["segment", "word"]
    result = _openrouter_post(
        "/audio/transcriptions", data=data, files={"file": (filename, audio)}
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


def openrouter_tts(*, model_id: str, text: str, voice: str) -> bytes:
    """The speech as an mp3."""
    audio = _openrouter_post(
        "/audio/speech",
        json={
            "model": model_id,
            "input": text,
            "voice": voice,
            "response_format": "mp3",
        },
    ).content
    if not audio:
        raise ValueError("OpenRouter returned no audio.")
    return audio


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
