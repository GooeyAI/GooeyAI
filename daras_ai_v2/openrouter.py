import aifail
import requests

from daras_ai_v2 import settings
from daras_ai_v2.exceptions import UserError, raise_for_status

# https://openrouter.ai/docs/guides/overview/multimodal/stt
OPENROUTER_MAX_UPLOAD_BYTES = 25_000_000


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
