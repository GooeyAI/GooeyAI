from __future__ import annotations

import time

import aifail
import requests
from furl import furl

from daras_ai_v2 import settings
from daras_ai_v2.exceptions import UserError, raise_for_status
from daras_ai_v2.speech.types import AsrRequest

INTRON_TTS_MAX_INPUT_CHARS = 4_096

INTRON_SUPPORTED = {
    "af", "ak", "am", "ar", "bem", "bg", "cs", "da", "de", "el", "en", "es", "et", "ff", "fi", "fr", "gaa", "ha",
    "hr", "hu", "ig", "it", "lg", "lt", "lv", "mt", "nl", "nso", "nyn", "om", "pcm", "pl", "pt", "ro", "ru", "rw",
    "sk", "sl", "sn", "st", "sv", "sw", "tn", "tw", "uk", "wo", "xh", "yo", "zu",
}  # fmt: skip

INTRON_TTS_LANGUAGES = {
    "af": "Afrikaans",
    "am": "Amharic",
    "en": "English",
    "ha": "Hausa",
    "ig": "Igbo",
    "rw": "Kinyarwanda",
    "lg": "Luganda",
    "om": "Oromo",
    "pcm": "Pidgin",
    "sn": "Shona",
    "sw": "Swahili",
    "wo": "Wolof",
    "yo": "Yoruba",
}

# https://docs.voice.intron.io/docs/tts/supported-languages-and-accents
INTRON_TTS_ACCENTS = {
    "af": ["afrikaans"],
    "am": ["amharic"],
    "en": ["afrikaans", "hausa", "igbo", "luganda", "sepedi", "swahili", "setswana", "xhosa", "yoruba", "zulu"],
    "ha": ["hausa"],
    "ig": ["igbo"],
    "rw": ["kinyarwanda"],
    "lg": ["luganda"],
    "om": ["oromo"],
    "pcm": ["pidgin"],
    "sn": ["shona"],
    "sw": ["swahili"],
    "wo": ["wolof"],
    "yo": ["yoruba"],
}  # fmt: skip

INTRON_TTS_GENDERS = {"female": "Female", "male": "Male"}


def intron_asr(request: AsrRequest) -> dict:
    result = _intron_transcribe(request.audio_url, request.language)
    return {"text": result.get("audio_transcript", "").strip()}


def _intron_transcribe(audio_url: str, language: str | None) -> dict:
    if not settings.INTRON_API_KEY:
        raise UserError("Intron ASR is not configured: missing INTRON_API_KEY")

    intron_base_url = furl("https://infer.voice.intron.io")
    audio_r = requests.get(audio_url)
    raise_for_status(audio_r, is_user_url=True)

    data = {"audio_file_name": "audio.wav"}
    if language:
        data["use_language_asr_input"] = language
    content_type = audio_r.headers.get("content-type") or "application/octet-stream"
    upload_url = str(intron_base_url / "file/v1/upload/sync")

    response = _upload_intron_audio(
        upload_url=upload_url,
        data=data,
        audio_content=audio_r.content,
        content_type=content_type,
    )

    response_data = response.json().get("data") or {}
    file_id = response_data.get("file_id")
    if response_data.get("audio_transcript", "").strip() or not file_id:
        return response_data

    deadline = time.monotonic() + (15 * 60)
    while time.monotonic() < deadline:
        status_url = str(intron_base_url / "file/v1/status" / file_id)
        response = requests.get(
            status_url,
            headers={"Authorization": f"Bearer {settings.INTRON_API_KEY}"},
        )
        raise_for_status(response)
        status_data = response.json().get("data") or {}
        if status_data.get("audio_transcript", "").strip():
            return status_data
        if status_data.get("processing_status") == "FILE_TRANSCRIBED":
            return status_data
        time.sleep(1)

    raise TimeoutError(
        "Intron ASR timed out while waiting for the transcription to complete."
    )


@aifail.retry_if(aifail.http_should_retry)
def _upload_intron_audio(
    *,
    upload_url: str,
    data: dict,
    audio_content: bytes,
    content_type: str,
) -> requests.Response:
    response = requests.post(
        upload_url,
        headers={"Authorization": f"Bearer {settings.INTRON_API_KEY}"},
        data=data,
        files={"audio_file_blob": ("audio.wav", audio_content, content_type)},
    )
    raise_for_status(response)
    return response


def intron_tts(text: str, tts_settings: dict) -> bytes:
    """The speech as a wav."""
    if not settings.INTRON_API_KEY:
        raise UserError("Intron TTS is not configured: missing INTRON_API_KEY")

    if len(text) > INTRON_TTS_MAX_INPUT_CHARS:
        raise UserError(
            f"Sahara v2.5 accepts at most {INTRON_TTS_MAX_INPUT_CHARS:,} "
            "characters per request."
        )

    language = tts_settings.get("intron_tts_language") or "en"
    accents = INTRON_TTS_ACCENTS.get(language)
    if not accents:
        raise UserError(f"Unsupported Intron language: {language!r}")
    accent = tts_settings.get("intron_tts_accent") or accents[0]
    if accent not in accents:
        raise UserError(
            f"Unsupported Intron accent {accent!r} for language {language!r}"
        )
    gender = tts_settings.get("intron_tts_gender") or "female"
    if gender not in INTRON_TTS_GENDERS:
        raise UserError(f"Unsupported Intron voice gender: {gender!r}")

    audio_path = _intron_synthesize(
        text=text, language=language, accent=accent, gender=gender
    )
    response = requests.get(audio_path)
    raise_for_status(response)
    return response.content


def _intron_synthesize(*, text: str, language: str, accent: str, gender: str) -> str:
    response = _generate_intron_tts(
        json={
            "text": text,
            "voice_language": language,
            "voice_accent": accent,
            "voice_gender": gender,
        }
    )
    data = response.json().get("data") or {}
    if data.get("audio_path"):
        return data["audio_path"]

    # the generate request times out with a 503 after 120s, poll the status endpoint with the returned text_id
    text_id = data.get("text_id")
    if not text_id:
        raise ValueError("Intron TTS returned no audio.")
    deadline = time.monotonic() + (15 * 60)
    while time.monotonic() < deadline:
        response = requests.get(
            f"https://infer.voice.intron.io/tts/v1/status/{text_id}",
            headers={"Authorization": f"Bearer {settings.INTRON_API_KEY}"},
        )
        raise_for_status(response)
        status_data = response.json().get("data") or {}
        match status_data.get("processing_status"):
            case "TTS_TEXT_AUDIO_GENERATED":
                return status_data["audio_path"]
            case "TTS_TEXT_AUDIO_PROCESSING_FAILED":
                raise ValueError("Intron TTS failed to generate audio.")
        time.sleep(1)

    raise TimeoutError("Intron TTS timed out while waiting for the audio to generate.")


@aifail.retry_if(aifail.http_should_retry)
def _generate_intron_tts(*, json: dict) -> requests.Response:
    response = requests.post(
        "https://infer.voice.intron.io/tts/v1/generate",
        headers={"Authorization": f"Bearer {settings.INTRON_API_KEY}"},
        json=json,
    )
    # a 503 carrying a text_id means generation is still in progress, don't retry it
    if response.status_code == 503 and '"text_id"' in response.text:
        return response
    raise_for_status(response)
    return response
