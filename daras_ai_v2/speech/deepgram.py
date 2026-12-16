from __future__ import annotations

import requests

from daras_ai_v2 import settings
from daras_ai_v2.exceptions import raise_for_status
from daras_ai_v2.speech.types import AsrRequest

# https://deepgram.com/product/languages for the "general" model:
# DEEPGRAM_SUPPORTED = {"nl","en","en-AU","en-US","en-GB","en-NZ","en-IN","fr","fr-CA","de","hi","hi-Latn","id","it","ja","ko","cmn-Hans-CN","cmn-Hant-TW","no","pl","pt","pt-PT","pt-BR","ru","es","es-419","sv","tr","uk"}  # fmt: skip
# but we only have the Nova tier so these are our languages (https://developers.deepgram.com/docs/models-languages-overview):
DEEPGRAM_SUPPORTED = {"en", "en-US", "en-AU", "en-GB", "en-NZ", "en-IN", "es", "es-419"}  # fmt: skip


def deepgram_asr(request: AsrRequest) -> str:
    r = requests.post(
        "https://api.deepgram.com/v1/listen",
        headers={
            "Authorization": f"Token {settings.DEEPGRAM_API_KEY}",
        },
        params={
            "tier": request.model_id,
            "model": "general",  # "phonecall"
            "diarize": "true",
            "language": request.language,
            "detect_language": "true" if request.language else "false",
            "punctuate": "true",
        },
        json={
            "url": request.audio_url,
        },
    )
    raise_for_status(r)
    result = r.json()["results"]["channels"][0]["alternatives"][0]

    chunk = None
    chunks = []
    for word in result["words"]:
        if not chunk or word["speaker"] != chunk["speaker"]:
            chunk = {"speaker": word["speaker"], "text": word["word"]}
            chunks.append(chunk)
        else:
            chunk["text"] += " " + word["word"]
    return "\n".join(f"Speaker {chunk['speaker']}: {chunk['text']}" for chunk in chunks)
