from __future__ import annotations

import requests
from furl import furl

from daras_ai_v2 import settings
from daras_ai_v2.custom_enum import GooeyEnum
from daras_ai_v2.exceptions import raise_for_status
from daras_ai_v2.redis_cache import redis_cache_decorator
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


@redis_cache_decorator(ex=settings.REDIS_MODELS_CACHE_EXPIRY)
def ghana_nlp_translate_target_languages():
    """
    Get list of supported languages for Ghana NLP Translation.
    :return: Dictionary of language codes and display names.
    Reference: https://translation.ghananlp.org/api-details#api=ghananlp-translation-webservice-api
    """
    r = requests.get(
        "https://translation-api.ghananlp.org/v1/languages",
        headers=GHANA_API_AUTH_HEADERS,
    )
    raise_for_status(r)
    return r.json().get("languages") or {}


def ghana_nlp_translate(text: str, source_language: str, target_language: str) -> str:
    r = requests.post(
        "https://translation-api.ghananlp.org/v1/translate",
        headers=GHANA_API_AUTH_HEADERS,
        json={"in": text, "lang": source_language + "-" + target_language},
    )
    raise_for_status(r)
    return r.json()
