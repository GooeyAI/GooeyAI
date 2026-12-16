from __future__ import annotations

import requests

from daras_ai_v2 import settings
from daras_ai_v2.exceptions import raise_for_status
from daras_ai_v2.speech.audio import download_audio
from daras_ai_v2.speech.types import AsrRequest

# https://docs.lelapa.ai/getting-started/language-support
LELAPA_ASR_SUPPORTED = {"eng", "afr", "zul", "sot", "fra"}


def lelapa_asr(request: AsrRequest) -> str:
    r = requests.post(
        "https://vulavula-services.lelapa.ai/api/v2alpha/transcribe/sync/file",
        headers={"X-CLIENT-TOKEN": settings.LELAPA_API_KEY},
        files={"file": download_audio(request.audio_url)},
        params={"lang_code": request.language} if request.language else None,
    )
    raise_for_status(r)
    return r.json()["transcription_text"]
