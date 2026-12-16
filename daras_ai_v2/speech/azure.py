from __future__ import annotations

import datetime
from time import sleep

import requests
from furl import furl

from daras_ai_v2 import settings
from daras_ai_v2.exceptions import UserError, raise_for_status
from daras_ai_v2.redis_cache import redis_cache_decorator
from daras_ai_v2.speech.types import AsrRequest

# 20 mins timeout
MAX_POLLS = 200
POLL_INTERVAL = 6

DEFAULT_AZURE_VOICE_NAME = "en-US"

AZURE_SUPPORTED = {
    "af-ZA", "am-ET", "ar-AE", "ar-BH", "ar-DZ", "ar-EG", "ar-IL", "ar-IQ", "ar-JO", "ar-KW", "ar-LB", "ar-LY", "ar-MA",
    "ar-OM", "ar-PS", "ar-QA", "ar-SA", "ar-SY", "ar-TN", "ar-YE", "az-AZ", "bg-BG", "bn-IN", "bs-BA", "ca-ES", "cs-CZ",
    "cy-GB", "da-DK", "de-AT", "de-CH", "de-DE", "el-GR", "en-AU", "en-CA", "en-GB", "en-GH", "en-HK", "en-IE", "en-IN",
    "en-KE", "en-NG", "en-NZ", "en-PH", "en-SG", "en-TZ", "en-US", "en-ZA", "es-AR", "es-BO", "es-CL", "es-CO", "es-CR",
    "es-CU", "es-DO", "es-EC", "es-ES", "es-GQ", "es-GT", "es-HN", "es-MX", "es-NI", "es-PA", "es-PE", "es-PR", "es-PY",
    "es-SV", "es-US", "es-UY", "es-VE", "et-EE", "eu-ES", "fa-IR", "fi-FI", "fil-PH", "fr-BE", "fr-CA", "fr-CH",
    "fr-FR", "ga-IE", "gl-ES", "gu-IN", "he-IL", "hi-IN", "hr-HR", "hu-HU", "hy-AM", "id-ID", "is-IS", "it-CH", "it-IT",
    "ja-JP", "jv-ID", "ka-GE", "kk-KZ", "km-KH", "kn-IN", "ko-KR", "lo-LA", "lt-LT", "lv-LV", "mk-MK", "ml-IN", "mn-MN",
    "mr-IN", "ms-MY", "mt-MT", "my-MM", "nb-NO", "ne-NP", "nl-BE", "nl-NL", "pa-IN", "pl-PL", "ps-AF", "pt-BR", "pt-PT",
    "ro-RO", "ru-RU", "si-LK", "sk-SK", "sl-SI", "so-SO", "sq-AL", "sr-RS", "sv-SE", "sw-KE", "sw-TZ", "ta-IN", "te-IN",
    "th-TH", "tr-TR", "uk-UA", "ur-IN", "uz-UZ", "vi-VN", "wuu-CN", "yue-CN", "zh-CN", "zh-CN-shandong",
    "zh-CN-sichuan", "zh-HK", "zh-TW", "zu-ZA"
}  # fmt: skip


def azure_asr(request: AsrRequest) -> str:
    audio_url = request.audio_url
    # Start by initializing a request
    # https://eastus.dev.cognitive.microsoft.com/docs/services/speech-to-text-api-v3-1/operations/Transcriptions_Create
    language = request.language or "en-US"
    r = requests.post(
        str(furl(settings.AZURE_SPEECH_ENDPOINT) / "speechtotext/v3.1/transcriptions"),
        headers=azure_auth_header(),
        json={
            "contentUrls": [audio_url],
            "displayName": f"Gooey Transcription {datetime.datetime.now().isoformat()} {language=} {audio_url=}",
            "model": azure_get_latest_model(language),
            "properties": {
                "wordLevelTimestampsEnabled": False,
                "punctuationMode": "DictatedAndAutomatic",
                # "displayFormWordLevelTimestampsEnabled": True,
                # "diarizationEnabled": False,
                # "profanityFilterMode": "Masked",
            },
            "locale": language,
        },
    )
    raise_for_status(r)
    uri = r.json()["self"]

    # poll for results
    for _ in range(MAX_POLLS):
        r = requests.get(uri, headers=azure_auth_header())
        if not r.ok or not r.json()["status"] == "Succeeded":
            sleep(POLL_INTERVAL)
            continue
        r = requests.get(r.json()["links"]["files"], headers=azure_auth_header())
        raise_for_status(r)
        transcriptions = []
        for value in r.json()["values"]:
            if value["kind"] != "Transcription":
                continue
            r = requests.get(value["links"]["contentUrl"], headers=azure_auth_header())
            raise_for_status(r)
            combined_phrases = r.json().get("combinedRecognizedPhrases") or [{}]
            transcriptions += [combined_phrases[0].get("display", "")]
        return "\n".join(transcriptions)

    raise RuntimeError("Max polls exceeded, Azure speech did not yield a response")


@redis_cache_decorator(ex=settings.REDIS_MODELS_CACHE_EXPIRY)
def azure_get_latest_model(language: str) -> dict | None:
    # https://eastus.dev.cognitive.microsoft.com/docs/services/speech-to-text-api-v3-1/operations/Models_ListBaseModels
    r = requests.get(
        str(furl(settings.AZURE_SPEECH_ENDPOINT) / "speechtotext/v3.1/models/base"),
        headers=azure_auth_header(),
        params={"filter": f"locale eq '{language}'"},
    )
    raise_for_status(r)
    data = r.json()["values"]
    try:
        models = sorted(
            data,
            key=lambda m: datetime.datetime.strptime(
                m["createdDateTime"], "%Y-%m-%dT%H:%M:%SZ"
            ),
            reverse=True,
        )
    # ignore date parsing errors
    except ValueError:
        models = data
        models.reverse()
    for model in models:
        if "whisper" in model["displayName"].lower():
            # whisper is pretty slow on azure, so we ignore it
            continue
        # return the latest model
        return {"self": model["self"]}


def azure_tts(text: str, tts_settings: dict) -> bytes:
    """The speech as an mp3."""
    try:
        import azure.cognitiveservices.speech as speechsdk
    except ImportError as e:
        raise UserError(
            "Azure TTS is not installed on this server. Install it with `poetry install --extras azure-tts`."
        ) from e

    voice_name = tts_settings.get("azure_voice_name") or DEFAULT_AZURE_VOICE_NAME
    try:
        voice = azure_tts_voices()[voice_name]["ShortName"]
    except KeyError as e:
        raise UserError(f"Invalid Azure voice name: {voice_name}") from e

    config = speechsdk.SpeechConfig(
        subscription=settings.AZURE_SPEECH_KEY,
        region=settings.AZURE_SPEECH_REGION,
    )
    config.set_speech_synthesis_output_format(
        speechsdk.SpeechSynthesisOutputFormat.Audio16Khz32KBitRateMonoMp3
    )
    config.speech_synthesis_voice_name = voice
    result = speechsdk.SpeechSynthesizer(config).speak_text(text)
    if result.reason != speechsdk.ResultReason.SynthesizingAudioCompleted:
        raise ValueError(
            f"Azure TTS failed: (code: {result.reason}) {result.cancellation_details.error_details}"
        )

    stream = speechsdk.AudioDataStream(result)
    audio = bytes()
    while True:
        buf = bytes(16_000)
        n = stream.read_data(buf)
        if n <= 0:
            break
        audio += buf[:n]
    if not audio:
        raise ValueError(
            f"No audio data received from azure TTS (code: {result.reason})"
        )
    return audio


def azure_tts_language_codes() -> list[str]:
    if not settings.AZURE_SPEECH_KEY:
        return []
    return sorted({voice["Locale"] for voice in azure_tts_voices().values()})


@redis_cache_decorator(ex=settings.REDIS_MODELS_CACHE_EXPIRY)
def azure_tts_voices() -> dict[str, dict[str, str]]:
    # E.g., {"af-ZA-AdriNeural": {
    #     "Name": "Microsoft Server Speech Text to Speech Voice (af-ZA, AdriNeural)",
    #     "DisplayName": "Adri",
    #     "LocalName": "Adri",
    #     "ShortName": "af-ZA-AdriNeural",
    #     "Gender": "Female",
    #     "Locale": "af-ZA",
    #     "LocaleName": "Afrikaans (South Africa)",
    #     "SampleRateHertz": "48000",
    #     "VoiceType": "Neural",
    #     "Status": "GA",
    #     "WordsPerMinute": "147",
    # }}
    res = requests.get(
        str(furl(settings.AZURE_TTS_ENDPOINT) / "/cognitiveservices/voices/list"),
        headers=azure_auth_header(),
    )
    raise_for_status(res)
    return {voice.get("ShortName", "Unknown"): voice for voice in res.json()}


def azure_auth_header() -> dict[str, str]:
    return {
        "Ocp-Apim-Subscription-Key": settings.AZURE_SPEECH_KEY,
    }
