from __future__ import annotations

import requests
from furl import furl

from daras_ai_v2 import settings
from daras_ai_v2.custom_enum import GooeyEnum
from daras_ai_v2.exceptions import raise_for_status
from daras_ai_v2.speech.audio import download_audio
from daras_ai_v2.speech.types import AsrRequest

GHANA_API_AUTH_HEADERS = {"Ocp-Apim-Subscription-Key": str(settings.GHANA_NLP_SUBKEY)}

GHANA_NLP_ASR_V2_SUPPORTED = {
    "tw": "Twi",
    "gaa": "Ga",
    "dag": "Dagbani",
    "yo": "Yoruba",
    "ee": "Ewe",
    "ki": "Kikuyu",
}


class GHANA_NLP_TTS_LANGUAGES(GooeyEnum):
    tw = "Twi"


def ghana_nlp_asr(request: AsrRequest) -> dict:
    r = requests.post(
        furl(
            "https://translation-api.ghananlp.org/asr/v2/transcribe",
            query_params=dict(language=request.language),
        ),
        headers={
            "Content-Type": "audio/wav",
            "Cache-Control": "no-cache",
            **GHANA_API_AUTH_HEADERS,
        },
        data=download_audio(request.audio_url),
    )
    raise_for_status(r)
    return r.json()


def ghana_nlp_tts(text: str, tts_settings: dict) -> bytes:
    """The speech as a wav."""
    response = requests.post(
        "https://translation-api.ghananlp.org/tts/v1/tts",
        headers=GHANA_API_AUTH_HEADERS,
        json={
            "text": text,
            "language": tts_settings.get(
                "ghana_nlp_tts_language", GHANA_NLP_TTS_LANGUAGES.tw.name
            ),
        },
    )
    raise_for_status(response)
    return response.content
