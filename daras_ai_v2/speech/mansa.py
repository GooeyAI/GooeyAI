from __future__ import annotations

import base64

import aifail
import requests

from daras_ai_v2 import settings
from daras_ai_v2.exceptions import UserError, raise_for_status
from daras_ai_v2.speech.audio import download_audio
from daras_ai_v2.speech.types import AsrRequest

# https://platform.mymansa.ai/docs/transcribe
MANSA_ASR_SUPPORTED = {
    "af": "Afrikaans", "am": "Amharic", "arq": "Arabic (Algerian)", "arz": "Arabic (Egyptian)",
    "ayl": "Arabic (Libyan)", "ary": "Arabic (Moroccan)", "ar": "Arabic (Standard)", "apd": "Arabic (Sudanese)",
    "aeb": "Arabic (Tunisian)", "bm": "Bambara", "bem": "Bemba", "ny": "Chichewa", "en": "English", "ee": "Ewe",
    "ha": "Hausa", "ig": "Igbo", "rw": "Kinyarwanda", "rn": "Kirundi", "ln": "Lingala", "lg": "Luganda",
    "mg": "Malagasy", "plt": "Malagasy (Plateau)", "om": "Oromo", "nso": "Sepedi", "sn": "Shona", "so": "Somali",
    "sw": "Swahili", "ti": "Tigrinya", "ts": "Tsonga", "tn": "Tswana", "tw": "Twi", "xh": "Xhosa", "yo": "Yoruba",
    "zu": "Zulu",
}  # fmt: skip


def mansa_asr(request: AsrRequest) -> str:
    language = request.get_supported_language()
    if not language:
        raise UserError("Mansa Transcribe requires a spoken language.")
    r = _call_mansa_transcribe(
        json={
            "audioBase64": base64.b64encode(download_audio(request.audio_url)).decode(),
            "language": MANSA_ASR_SUPPORTED[language],
            "mimeType": "audio/wav",
            "filename": "audio.wav",
            "durationSeconds": max(request.duration, 1),
        },
    )
    return r.json()["data"]["transcript"]


@aifail.retry_if(aifail.http_should_retry)
def _call_mansa_transcribe(*, json: dict) -> requests.Response:
    response = requests.post(
        "https://api.mymansa.ai/v1/transcribe",
        headers={"Authorization": f"Bearer {settings.MANSA_API_KEY}"},
        json=json,
    )
    raise_for_status(response)
    return response
