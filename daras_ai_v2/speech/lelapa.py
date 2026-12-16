from __future__ import annotations

import requests

from daras_ai_v2 import settings
from daras_ai_v2.exceptions import raise_for_status
from daras_ai_v2.speech.audio import download_audio
from daras_ai_v2.speech.types import AsrRequest

# https://docs.lelapa.ai/getting-started/language-support
LELAPA_ASR_SUPPORTED = {"eng", "afr", "zul", "sot", "fra"}

# https://docs.lelapa.ai/getting-started/language-support
LELAPA_MT_SUPPORTED = {"nso_Latn", "afr_Latn", "sot_Latn", "ssw_Latn", "tso_Latn", "tsn_Latn", "xho_Latn", "zul_Latn", "eng_Latn", "swh_Latn", "sna_Latn", "yor_Latn", "hau_Latn"}  # fmt: skip


def lelapa_asr(request: AsrRequest) -> str:
    r = requests.post(
        "https://vulavula-services.lelapa.ai/api/v2alpha/transcribe/sync/file",
        headers={"X-CLIENT-TOKEN": settings.LELAPA_API_KEY},
        files={"file": download_audio(request.audio_url)},
        params={"lang_code": request.language} if request.language else None,
    )
    raise_for_status(r)
    return r.json()["transcription_text"]


def lelapa_translate(text: str, source_language: str, target_language: str) -> str:
    r = requests.post(
        "https://vulavula-services.lelapa.ai/api/v1/translate/process",
        headers={"X-CLIENT-TOKEN": settings.LELAPA_API_KEY},
        json={
            "input_text": text,
            "source_lang": source_language,
            "target_lang": target_language,
        },
    )
    raise_for_status(r)
    return r.json()["translation"][0]["translated_text"]  # yes
