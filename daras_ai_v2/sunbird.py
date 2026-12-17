import aifail
import requests

from daras_ai_v2 import settings
from daras_ai_v2.exceptions import UserError, raise_for_status

SUNBIRD_MAX_UPLOAD_BYTES = 25_000_000

# https://docs.sunbird.ai/guides/speech-to-text
SUNFLOWER_ASR_SUPPORTED = {
    "ach", "afr", "aka", "amh", "bam", "bem", "ber", "cgg", "dag", "dga", "eng", "ewe", "fra", "ful", "hau", "ibo",
    "kab", "kau", "kik", "kin", "kln", "koo", "kpo", "led", "lgg", "lin", "lth", "lug", "luo", "luy", "mlg", "myx",
    "nbl", "nya", "nyn", "orm", "pcm", "ruc", "rwm", "sna", "som", "sot", "swa", "teo", "tsn", "ttj", "wol", "xho",
    "xog", "yor", "zul",
}  # fmt: skip


def sunbird_asr(
    *, filename: str, audio: bytes, language: str, with_timestamps: bool
) -> dict:
    """Transcribe the audio, as {text, chunks}."""
    result = _sunbird_post(
        "/tasks/audio/transcriptions",
        data={"language": language, "timestamps": str(with_timestamps).lower()},
        files={"audio": (filename, audio)},
    )
    if result.get("was_audio_trimmed"):
        raise UserError("The audio is too long for Sunflower ASR (Sunbird AI).")
    chunks = [
        {
            "timestamp": (segment["start"], segment["end"]),
            "text": segment["text"],
            "speaker": None,
        }
        for segment in result.get("segments") or []
    ]
    return {"text": result.get("audio_transcription") or "", "chunks": chunks}


@aifail.retry_if(aifail.http_should_retry)
def _sunbird_post(path: str, **kwargs) -> dict:
    if not settings.SUNBIRD_API_KEY:
        raise UserError("Sunbird AI is not configured: missing SUNBIRD_API_KEY")
    response = requests.post(
        "https://api.sunbird.ai" + path,
        headers={"Authorization": f"Bearer {settings.SUNBIRD_API_KEY}"},
        **kwargs,
    )
    raise_for_status(response)
    return response.json()
