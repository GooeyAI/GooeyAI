from __future__ import annotations

import requests

from daras_ai_v2 import settings
from daras_ai_v2.exceptions import UserError, raise_for_status
from daras_ai_v2.speech.audio import download_audio
from daras_ai_v2.speech.types import AsrRequest

# Eleven Labs Scribe v1 and v3 - support 99 languages with 3-letter ISO codes
ELEVENLABS_SUPPORTED = {
    "afr", "amh", "ara", "hye", "asm", "ast", "aze", "bel", "ben", "bos", "bul", "mya", "yue", "cat", "ceb", "nya",
    "hrv", "ces", "dan", "nld", "eng", "est", "fil", "fin", "fra", "ful", "glg", "lug", "kat", "deu", "ell", "guj",
    "hau", "heb", "hin", "hun", "isl", "ibo", "ind", "gle", "ita", "jpn", "jav", "kea", "kan", "kaz", "khm", "kor",
    "kur", "kir", "lao", "lav", "lin", "lit", "luo", "ltz", "mkd", "msa", "mal", "mlt", "zho", "mri", "mar", "mon",
    "nep", "nso", "nor", "oci", "ori", "pus", "fas", "pol", "por", "pan", "ron", "rus", "srp", "sna", "snd", "slk",
    "slv", "som", "spa", "swa", "swe", "tam", "tgk", "tel", "tha", "tur", "ukr", "umb", "urd", "uzb", "vie", "cym",
    "wol", "xho", "zul",
}  # fmt: skip

ELEVEN_LABS_TTS_SUPPORTED_LANGUAGES = [
    ("English", "en"), ("Japanese", "ja"), ("Chinese", "zh"), ("German", "de"), ("Hindi", "hi"), ("French", "fr"),
    ("Korean", "ko"), ("Portuguese", "pt"), ("Italian", "it"), ("Spanish", "es"), ("Indonesian", "id"),
    ("Dutch", "nl"), ("Turkish", "tr"), ("Filipino", "fil"), ("Polish", "pl"), ("Swedish", "sv"),
    ("Bulgarian", "bg"), ("Romanian", "ro"), ("Arabic", "ar"), ("Czech", "cs"), ("Greek", "el"),
    ("Finnish", "fi"), ("Croatian", "hr"), ("Malay", "ms"), ("Slovak", "sk"), ("Danish", "da"),
    ("Tamil", "ta"), ("Ukrainian", "uk"), ("Russian", "ru"),
]  # fmt: skip

# https://elevenlabs.io/docs/overview/models#supported-languages
ELEVEN_V4_TTS_SUPPORTED_LANGUAGES: list[str] = [
    "af", "am", "ar", "as", "ast", "az", "be", "bg", "bn", "bs", "ca", "ceb", "ckb", "cs", "cy", "da", "de",
    "el", "en", "es", "et", "fa", "ff", "fi", "fil", "fr", "gl", "gu", "ha", "he", "hi", "hr", "hu", "hy", "id",
    "is", "it", "ja", "jv", "ka", "kam", "kk", "kn", "ko", "ky", "lb", "lg", "ln", "lo", "lt", "lv", "mi", "mk",
    "ml", "mn", "mr", "ms", "mt", "my", "ne", "nl", "no", "oc", "or", "pa", "pl", "ps", "pt", "ro", "ru", "sd",
    "sk", "sl", "sn", "so", "sr", "sv", "sw", "ta", "te", "tg", "th", "tr", "uk", "ur", "uz", "vi", "wo", "yue",
    "zh", "zu",
]  # fmt: skip

ELEVEN_LABS_MODELS = {
    "eleven_multilingual_v2": "Multilingual V2 - High quality speech in 29 languages",
    "eleven_turbo_v2": "English V2 - Very low latency text-to-speech",
    "eleven_monolingual_v1": "English V1 - Low latency text-to-speech",
    "eleven_multilingual_v1": "Multilingual V1",
    "eleven_v4": "Eleven V4 - Most expressive speech in 90+ languages",
}

# This exists only for backwards compatiblity
OLD_ELEVEN_LABS_VOICES = { "Rachel": "21m00Tcm4TlvDq8ikWAM", "Clyde": "2EiwWnXFnvU5JabPnv8n", "Domi": "AZnzlk1XvdvUeBnXmlld", "Dave": "CYw3kZ02Hs0563khs1Fj", "Fin": "D38z5RcWu1voky8WS1ja", "Bella": "EXAVITQu4vr4xnSDxMaL", "Antoni": "ErXwobaYiN019PkySvjV", "Thomas": "GBv7mTt0atIp3Br8iCZE", "Charlie": "IKne3meq5aSn9XLyUdCD", "Emily": "LcfcDJNUP1GQjkzn1xUU", "Elli": "MF3mGyEYCl7XYWbV9V6O", "Callum": "N2lVS1w4EtoT3dr4eOWO", "Patrick": "ODq5zmih8GrVes37Dizd", "Harry": "SOYHLrjzK2X1ezoPC6cr", "Liam": "TX3LPaxmHKxFdv7VOQHJ", "Dorothy": "ThT5KcBeYPX3keUQqHPh", "Josh": "TxGEqnHWrfWFTfGW9XjX", "Arnold": "VR6AewLTigWG4xSOukaG", "Charlotte": "XB0fDUnXU5powFXDhCwa", "Matilda": "XrExE9yKIg1WjnnlVkGX", "Matthew": "Yko7PKHZNXotIFUBG7I9", "James": "ZQe5CZNOzWyzPSCn5a3c", "Joseph": "Zlb1dXrM653N07WRdFW3", "Jeremy": "bVMeCyTHy58xNoL34h3p", "Michael": "flq6f7yk4E4fJM5XTYuZ", "Ethan": "g5CIjZEefAph4nQFvHAz", "Gigi": "jBpfuIE2acCO8z3wKNLl", "Freya": "jsCqWAovK2LkecY7zXl4", "Grace": "oWAxZDx7w5VEj9dCyTzz", "Daniel": "onwK4e9ZLuTAKqWW03F9", "Serena": "pMsXgVXv3BLzUgSXRplE", "Adam": "pNInz6obpgDQGcFmaJgB", "Nicole": "piTKgcLEGmPE4e6mEKli", "Jessie": "t0jbNlBVZ17f02VDIeMI", "Ryan": "wViXBPUzp2ZZixB1xQuM", "Sam": "yoZ06aMxZJJ28mfd3POQ", "Glinda": "z9fAnlkpzviPz146aGWa", "Giovanni": "zcAOhNBS3c14rBihAFp1", "Mimi": "zrHiDhphv9ZnVXBqCLjz" }  # fmt:skip


def elevenlabs_asr(request: AsrRequest) -> dict:
    data = {"model_id": request.model_id}
    if request.language:
        data["language_code"] = request.language
    response = requests.post(
        "https://api.elevenlabs.io/v1/speech-to-text",
        headers={"xi-api-key": settings.ELEVEN_LABS_API_KEY},
        data=data,
        files={"file": download_audio(request.audio_url)},
    )
    raise_for_status(response)

    result = response.json()
    chunks = [
        {
            "timestamp": (word["start"], word["end"]),
            "text": word["text"],
            "speaker": (
                word.get("speaker_id", 0) if word.get("type") == "word" else None
            ),
        }
        for word in result.get("words", [])
    ]
    return {"text": result["text"], "chunks": chunks}


def elevenlabs_tts(text: str, tts_settings: dict) -> bytes:
    """The speech as an mp3."""
    model = _get_voice_model(tts_settings)
    voice_id = _get_voice_id(tts_settings)

    if model == "eleven_v4":
        # only the dialogue API serves v4, and its voice settings differ
        url = "https://api.elevenlabs.io/v1/text-to-dialogue"
        body = {"inputs": [{"text": text, "voice_id": voice_id}]}
    else:
        url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
        voice_settings = _get_voice_settings(tts_settings, model)
        body = {"text": text, "voice_settings": voice_settings}
    response = requests.post(
        url,
        headers={
            "xi-api-key": tts_settings["elevenlabs_api_key"],
            "Accept": "audio/mpeg",
        },
        json={"model_id": model, **body},
    )
    if response.status_code == 400 and '"voice_not_found"' in response.text:
        raise UserError(
            f"ElevenLabs Voice {voice_id} not found. If you're trying to use a custom voice, please provide your elevenlabs_api_key."
        )
    raise_for_status(response)
    return response.content


def _get_voice_model(tts_settings: dict) -> str:
    default_model = next(iter(ELEVEN_LABS_MODELS))
    model = tts_settings.get("elevenlabs_model", default_model)
    assert model in ELEVEN_LABS_MODELS, f"Invalid model: {model}"
    return model


def _get_voice_id(tts_settings: dict) -> str:
    if voice_id := tts_settings.get("elevenlabs_voice_id"):
        return voice_id

    # default to first in the mapping
    default_voice_name = next(iter(OLD_ELEVEN_LABS_VOICES))
    voice_name = tts_settings.get("elevenlabs_voice_name", default_voice_name)
    assert voice_name in OLD_ELEVEN_LABS_VOICES, f"Invalid voice_name: {voice_name}"
    return OLD_ELEVEN_LABS_VOICES[voice_name]


def _get_voice_settings(tts_settings: dict, model: str) -> dict:
    voice_settings = {
        "stability": tts_settings.get("elevenlabs_stability") or 0.5,
        "similarity_boost": tts_settings.get("elevenlabs_similarity_boost") or 0.75,
    }
    if model == "eleven_multilingual_v2":
        voice_settings["style"] = tts_settings.get("elevenlabs_style") or 0
        voice_settings["speaker_boost"] = tts_settings.get(
            "elevenlabs_speaker_boost", True
        )
    return voice_settings


def elevenlabs_voices(api_key: str) -> list[dict]:
    r = requests.get(
        "https://api.elevenlabs.io/v1/voices",
        headers={"Accept": "application/json", "xi-api-key": api_key},
    )
    raise_for_status(r)
    return r.json()["voices"]
