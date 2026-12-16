from __future__ import annotations

import aifail
import requests

from daras_ai_v2 import settings
from daras_ai_v2.exceptions import UserError, raise_for_status
from daras_ai_v2.language_filters import normalised_lang_in_collection
from daras_ai_v2.speech.audio import download_audio_within
from daras_ai_v2.speech.types import AsrRequest

SUNBIRD_MAX_UPLOAD_BYTES = 25_000_000
SUNBIRD_TTS_MAX_INPUT_CHARS = 2_000

# https://docs.sunbird.ai/guides/speech-to-text
SUNFLOWER_ASR_SUPPORTED = {
    "ach", "afr", "aka", "amh", "bam", "bem", "ber", "cgg", "dag", "dga", "eng", "ewe", "fra", "ful", "hau", "ibo",
    "kab", "kau", "kik", "kin", "kln", "koo", "kpo", "led", "lgg", "lin", "lth", "lug", "luo", "luy", "mlg", "myx",
    "nbl", "nya", "nyn", "orm", "pcm", "ruc", "rwm", "sna", "som", "sot", "swa", "teo", "tsn", "ttj", "wol", "xho",
    "xog", "yor", "zul",
}  # fmt: skip

# the first voice of a language is its default
# https://docs.sunbird.ai/guides/text-to-speech
SUNBIRD_TTS_VOICES = {
    "ach": ["Akello", "Okello", "Opio", "Oola", "Aber"],
    "afr": ["Ilse"],
    "eng": ["Grace", "Olivia", "Daniel"],
    "ewe": ["Kossi"],
    "ful": ["Aissatou", "Mariama", "Ibrahima"],
    "hau": ["Zainab", "Sani", "Maryam", "Hadiza"],
    "ibo": ["Chukwuemeka", "Obinna", "Chinedu"],
    "kik": ["Mwangi", "Nyambura"],
    "kin": ["Keza"],
    "lin": ["Nzambe"],
    "lug": ["Namuli", "Kato", "Nakato", "Wasswa", "Babirye", "Kizza", "Ssemanda", "Nalukwago"],
    "nyn": ["Grace", "Tumusiime", "Byaruhanga", "Kabasinga", "Rukundo"],
    "swa": ["Rehema", "Salim"],
    "teo": ["Apio"],
    "xho": ["Thembeka"],
    "yor": ["Olumide", "Bisola", "Ayodeji"],
}  # fmt: skip


def sunbird_asr(request: AsrRequest) -> dict:
    language = request.get_supported_language()
    if not language:
        raise UserError("Sunflower ASR (Sunbird AI) requires a language.")
    result = _sunbird_post(
        "/tasks/audio/transcriptions",
        data={
            "language": language,
            "timestamps": str(request.with_timestamps).lower(),
        },
        files={
            "audio": download_audio_within(
                request.audio_url, request.size, SUNBIRD_MAX_UPLOAD_BYTES
            )
        },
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


def sunbird_tts(text: str, tts_settings: dict) -> bytes:
    """The speech as a wav."""
    if len(text) > SUNBIRD_TTS_MAX_INPUT_CHARS:
        raise UserError(
            f"Sunflower TTS accepts at most {SUNBIRD_TTS_MAX_INPUT_CHARS:,} "
            "characters per request."
        )

    language = normalised_lang_in_collection(
        tts_settings.get("sunbird_tts_language") or "eng", SUNBIRD_TTS_VOICES
    )
    voices = SUNBIRD_TTS_VOICES[language]
    voice = tts_settings.get("sunbird_tts_voice") or voices[0]
    if voice not in voices:
        raise UserError(
            f"Unsupported Sunbird voice {voice!r} for language {language!r}"
        )

    result = _sunbird_post(
        "/tasks/audio/speech",
        json={
            "text": text,
            "language": language,
            "voice": voice,
            "response_mode": "url",
        },
    )
    response = requests.get(result["audio_url"])
    raise_for_status(response)
    return response.content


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
