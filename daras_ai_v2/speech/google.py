from __future__ import annotations

import base64
import typing

from daras_ai.image_input import gs_url_to_uri
from daras_ai_v2 import settings
from daras_ai_v2.custom_enum import GooeyEnum
from daras_ai_v2.exceptions import UserError, raise_for_status
from daras_ai_v2.google_auth import get_google_auth_session
from daras_ai_v2.redis_cache import redis_cache_decorator
from daras_ai_v2.speech.types import AsrRequest

if typing.TYPE_CHECKING:
    import google.cloud.speech_v2
    from google.cloud import texttospeech


class GeminiTTSModels(GooeyEnum):
    gemini_3_8_flash_tts = "gemini-3.8-flash-tts"
    gemini_3_8_flash_lite_tts = "gemini-3.8-flash-lite-tts"


DEFAULT_GEMINI_TTS_MODEL = GeminiTTSModels.gemini_3_8_flash_tts
DEFAULT_GOOGLE_VOICE_NAME = "en-US-Neural2-F"

# https://cloud.google.com/speech-to-text/docs/speech-to-text-supported-languages
GCP_V1_SUPPORTED = {
    "af-ZA", "sq-AL", "am-ET", "ar-DZ", "ar-BH", "ar-EG", "ar-IQ", "ar-IL", "ar-JO", "ar-KW", "ar-LB", "ar-MR", "ar-MA",
    "ar-OM", "ar-QA", "ar-SA", "ar-PS", "ar-SY", "ar-TN", "ar-AE", "ar-YE", "hy-AM", "az-AZ", "eu-ES", "bn-BD", "bn-IN",
    "bs-BA", "bg-BG", "my-MM", "ca-ES", "yue-Hant-HK", "zh", "zh-TW", "hr-HR", "cs-CZ",
    "da-DK", "nl-BE", "nl-NL", "en-AU", "en-CA", "en-GH", "en-HK", "en-IN", "en-IE", "en-KE", "en-NZ", "en-NG", "en-PK",
    "en-PH", "en-SG", "en-ZA", "en-TZ", "en-GB", "en-US", "et-EE", "fil-PH", "fi-FI", "fr-BE", "fr-CA", "fr-FR",
    "fr-CH", "gl-ES", "ka-GE", "de-AT", "de-DE", "de-CH", "el-GR", "gu-IN", "iw-IL", "hi-IN", "hu-HU", "is-IS", "id-ID",
    "it-IT", "it-CH", "ja-JP", "jv-ID", "kn-IN", "kk-KZ", "km-KH", "ko-KR", "lo-LA", "lv-LV", "lt-LT", "mk-MK", "ms-MY",
    "ml-IN", "mr-IN", "mn-MN", "ne-NP", "no-NO", "fa-IR", "pl-PL", "pt-BR", "pt-PT", "pa-Guru-IN", "ro-RO", "ru-RU",
    "sr-RS", "si-LK", "sk-SK", "sl-SI", "es-AR", "es-BO", "es-CL", "es-CO", "es-CR", "es-DO", "es-EC", "es-SV", "es-GT",
    "es-HN", "es-MX", "es-NI", "es-PA", "es-PY", "es-PE", "es-PR", "es-ES", "es-US", "es-UY", "es-VE", "su-ID", "sw-KE",
    "sw-TZ", "sv-SE", "ta-IN", "ta-MY", "ta-SG", "ta-LK", "te-IN", "th-TH", "tr-TR", "uk-UA", "ur-IN", "ur-PK", "uz-UZ",
    "vi-VN", "zu-ZA",
}  # fmt: skip

# https://cloud.google.com/speech-to-text/v2/docs/speech-to-text-supported-languages
CHIRP_SUPPORTED = {
    'fa-IR', 'sr-RS', 'es-US', 'ur-PK', 'yo-NG', 'te-IN', 'sn-ZW', 'es-ES', 'jv-ID', 'cmn-Hans-CN', 'ha-NG', 'no-NO',
    'wo-SN', 'ceb-PH', 'ms-MY', 'ny-MW', 'et-EE', 'kn-IN', 'sd-IN', 'en-GB', 'ml-IN', 'fil-PH', 'my-MM', 'uk-UA',
    'lt-LT', 'en-US', 'su-ID', 'ru-RU', 'en-IN', 'it-IT', 'ky-KG', 'en-AU', 'id-ID', 'ja-JP', 'fr-CA', 'nl-NL', 'fi-FI',
    'zu-ZA', 'ar-EG', 'bs-BA', 'gl-ES', 'si-LK', 'pa-Guru-IN', 'ast-ES', 'tr-TR', 'mt-MT', 'hy-AM', 'da-DK', 'vi-VN',
    'kam-KE', 'hu-HU', 'cs-CZ', 'sl-SI', 'ko-KR', 'km-KH', 'kk-KZ', 'nso-ZA', 'mk-MK', 'de-DE', 'mr-IN', 'th-TH',
    'as-IN', 'kea-CV', 'bg-BG', 'sk-SK', 'el-GR', 'cy-GB', 'ro-RO', 'ckb-IQ', 'ca-ES', 'sq-AL', 'af-ZA', 'cmn-Hant-TW',
    'mi-NZ', 'gu-IN', 'tg-TJ', 'oc-FR', 'so-SO', 'be-BY', 'fr-FR', 'luo-KE', 'sv-SE', 'is-IS', 'uz-UZ', 'iw-IL',
    'ps-AF', 'ta-IN', 'sw', 'mn-MN', 'ka-GE', 'az-AZ', 'pt-BR', 'hi-IN', 'lo-LA', 'am-ET', 'eu-ES', 'yue-Hant-HK',
    'pl-PL', 'hr-HR', 'lv-LV', 'ln-CD', 'ne-NP', 'lb-LU'
}  # fmt: skip

# https://docs.cloud.google.com/speech-to-text/docs/models/chirp-3
CHIRP_3_SUPPORTED = {
    'ca-ES', 'cmn-Hans-CN', 'hr-HR', 'da-DK', 'nl-NL', 'en-AU', 'en-IN', 'en-GB', 'en-US', 'fi-FI', 'fr-CA', 'fr-FR',
    'de-DE', 'el-GR', 'hi-IN', 'it-IT', 'ja-JP', 'ko-KR', 'pl-PL', 'pt-BR', 'pt-PT', 'ro-RO', 'ru-RU', 'es-ES',
    'es-US', 'sv-SE', 'tr-TR', 'uk-UA', 'vi-VN', 'af-ZA', 'sq-AL', 'am-ET', 'ar-DZ', 'ar-BH', 'ar-EG', 'ar-IL',
    'ar-JO', 'ar-KW', 'ar-LB', 'ar-MR', 'ar-MA', 'ar-OM', 'ar-QA', 'ar-SA', 'ar-PS', 'ar-SY', 'ar-TN', 'ar-AE',
    'ar-YE', 'ar-XA', 'hy-AM', 'as-IN', 'ast-ES', 'az-AZ', 'eu-ES', 'bn-BD', 'bn-IN', 'bg-BG', 'my-MM', 'ar-IQ',
    'yue-Hant-HK', 'cmn-Hant-TW', 'cs-CZ', 'en-PH', 'et-EE', 'fil-PH', 'gl-ES', 'ka-GE', 'gu-IN', 'ha-NG', 'iw-IL',
    'hu-HU', 'is-IS', 'id-ID', 'jv-ID', 'kn-IN', 'kk-KZ', 'km-KH', 'ky-KG', 'lo-LA', 'lv-LV', 'lt-LT', 'lb-LU',
    'mk-MK', 'ms-MY', 'ml-IN', 'mt-MT', 'mi-NZ', 'mr-IN', 'mn-MN', 'ne-NP', 'nso-ZA', 'no-NO', 'or-IN', 'fa-IR',
    'pa-Guru-IN', 'sr-RS', 'sk-SK', 'sl-SI', 'es-MX', 'sw-KE', 'sw', 'ta-IN', 'te-IN', 'th-TH', 'uz-UZ', 'cy-GB',
    'wo-SN', 'xh-ZA', 'yo-NG', 'zu-ZA',
}  # fmt: skip

# the first code of a language is the one used when no region is given
# https://docs.cloud.google.com/gemini/platform/models/gemini/transcribe-1
GEMINI_TRANSCRIBE_SUPPORTED = [
    "en-US", "en-GB", "en-IN", "en-AU", "es-ES", "es-US", "es-419", "fr-FR", "fr-CA", "pt-BR", "pt-PT", "bn-IN",
    "bn-BD", "pa-IN", "pa-Guru-IN", "af-ZA", "am-ET", "ar-EG", "as-IN", "az-AZ", "be-BY", "bg-BG", "bs-BA", "ca-ES",
    "ceb", "cmn-Hans-CN", "cs-CZ", "da-DK", "de-DE", "el-GR", "et-EE", "fa-IR", "fi-FI", "fil-PH", "gl-ES", "gu-IN",
    "ha-NG", "he-IL", "hi-IN", "hr-HR", "hu-HU", "hy-AM", "id-ID", "is-IS", "it-IT", "ja-JP", "jv-ID", "ka-GE",
    "kea-CV", "kk-KZ", "km-KH", "kn-IN", "ko-KR", "ky-KG", "ln-CD", "lt-LT", "lv-LV", "mk-MK", "ml-IN", "mn-MN",
    "mr-IN", "ms-MY", "mt-MT", "my-MM", "nb-NO", "ne-NP", "nl-NL", "or-IN", "pl-PL", "ro-RO", "ru-RU", "rup-BG",
    "sd-Arab-IN", "sk-SK", "sl-SI", "sr-RS", "sv-SE", "sw-KE", "te-IN", "tg-TJ", "th-TH", "tr-TR", "uk-UA", "uz-UZ",
    "vi-VN", "yue-Hant-HK",
]  # fmt: skip

GEMINI_TTS_VOICES = {
    "Zephyr": "Bright", "Puck": "Upbeat", "Charon": "Informative", "Kore": "Firm", "Fenrir": "Excitable",
    "Leda": "Youthful", "Orus": "Firm", "Aoede": "Breezy", "Callirrhoe": "Easy-going", "Autonoe": "Bright",
    "Enceladus": "Breathy", "Iapetus": "Clear", "Umbriel": "Easy-going", "Algieba": "Smooth", "Despina": "Smooth",
    "Erinome": "Clear", "Algenib": "Gravelly", "Rasalgethi": "Informative", "Laomedeia": "Upbeat", "Achernar": "Soft",
    "Alnilam": "Firm", "Schedar": "Even", "Gacrux": "Mature", "Pulcherrima": "Forward", "Achird": "Friendly",
    "Zubenelgenubi": "Casual", "Vindemiatrix": "Gentle", "Sadachbia": "Lively", "Sadaltager": "Knowledgeable",
    "Sulafat": "Warm",
}  # fmt: skip

# https://ai.google.dev/gemini-api/docs/speech-generation#languages (Flash supports a superset of Flash-Lite)
GEMINI_TTS_SUPPORTED_LANGUAGES: list[str] = [
    "ace", "af", "ak", "am", "hy", "as", "awa", "ban", "bn", "bjn", "ba", "eu", "be", "bem", "bho", "bs", "bug", "bg",
    "my", "yue", "ca", "ceb", "ckb", "hne", "zh", "crh", "hr", "cs", "da", "nl", "dyu", "dz", "arz", "en", "et", "fil",
    "fi", "fr", "gl", "lg", "ka", "de", "el", "gn", "gu", "ht", "khk", "ha", "he", "hi", "hu", "is", "ig", "ilo", "id",
    "fa", "it", "ja", "jv", "kab", "kam", "kn", "ks", "kk", "km", "ki", "rw", "kg", "ko", "ky", "lo", "ltg", "ln", "lt",
    "lb", "mk", "mag", "mai", "ml", "mt", "mni", "mr", "min", "lus", "npi", "fuv", "azj", "nso", "uzn", "nb", "nn", "ny",
    "oc", "ory", "pag", "prs", "pl", "pt", "pa", "ro", "ru", "sat", "sr", "sd", "si", "sk", "sl", "so", "azb", "pbt", "st",
    "es", "ar", "lvs", "zsm", "swh", "ss", "sv", "tg", "ta", "te", "th", "ti", "als", "tr", "ug", "vi",
]  # fmt: skip

# https://cloud.google.com/translate/docs/languages#roman
TRANSLITERATION_SUPPORTED = {"ar", "bn", " gu", "hi", "ja", "kn", "ru", "ta", "te"}


def gcp_v1_asr(request: AsrRequest) -> str:
    from google.cloud import speech

    client = speech.SpeechClient()
    audio = speech.RecognitionAudio(uri=gs_url_to_uri(request.audio_url))
    config = speech.RecognitionConfig(
        encoding=speech.RecognitionConfig.AudioEncoding.LINEAR16,
        sample_rate_hertz=16000,
        audio_channel_count=1,
        language_code=request.language,
        model="default",
    )
    # Make the request
    operation = client.long_running_recognize(config=config, audio=audio)
    # Wait for operation to complete
    response = operation.result(timeout=600)
    print(response)
    return "\n\n".join(
        result.alternatives[0].transcript
        for result in response.results
        if result.alternatives
    )


def chirp_3_asr(request: AsrRequest) -> str:
    import google.cloud.speech_v2 as cloud_speech
    from google.api_core import exceptions as google_exceptions
    from google.api_core import retry as google_retry
    from google.api_core.client_options import ClientOptions
    from google.cloud.texttospeech_v1 import AudioEncoding

    location = "us"

    # Create a client
    options = ClientOptions(api_endpoint=f"{location}-speech.googleapis.com")
    client = cloud_speech.SpeechClient(client_options=options)

    language = _get_chirp_3_language(request.language)
    recognizer = _get_or_create_recognizer(client, language, location)

    # Initialize request argument(s)
    config = cloud_speech.RecognitionConfig()
    if language:
        config.language_codes = [language]
    else:
        config.language_codes = ["auto"]
        config.model = "chirp_3"
    config.explicit_decoding_config = cloud_speech.ExplicitDecodingConfig(
        encoding=AudioEncoding.LINEAR16,
        sample_rate_hertz=16000,
        audio_channel_count=1,
    )
    config.features = cloud_speech.RecognitionFeatures(
        enable_automatic_punctuation=True,
    )
    audio = cloud_speech.BatchRecognizeFileMetadata()
    audio.uri = gs_url_to_uri(request.audio_url)
    # Specify that results should be inlined in the response (only possible for 1 audio file)
    output_config = cloud_speech.RecognitionOutputConfig()
    output_config.inline_response_config = cloud_speech.InlineOutputConfig()

    # Make the request
    operation = client.batch_recognize(
        request=cloud_speech.BatchRecognizeRequest(
            recognizer=recognizer,
            config=config,
            files=[audio],
            recognition_output_config=output_config,
        )
    )
    # Wait for operation to complete
    response = operation.result(
        timeout=600,
        retry=google_retry.Retry(
            predicate=google_retry.if_exception_type(
                google_exceptions.ResourceExhausted,
                google_exceptions.TooManyRequests,
                google_exceptions.InternalServerError,
                google_exceptions.ServiceUnavailable,
            ),
            initial=2,
            maximum=30,
            timeout=60,
        ),
    )  # BatchRecognizeFileResult
    # Handle the response
    return "\n\n".join(
        result.alternatives[0].transcript
        for batch in response.results.values()  # BatchRecognizeResults
        for result in batch.transcript.results  # SpeechRecognitionResult
        if result.alternatives
    )


def _get_chirp_3_language(language: str | None) -> str | None:
    """The BCP-47 code of the language, so that we don't create multiple
    recognizers for the same language."""
    import langcodes

    if not language:
        return None
    lobj = langcodes.Language.get(language.strip())
    assert lobj.is_valid(), f"Invalid language: {language!r}"
    language = lobj.to_tag()
    if language == "en":
        language = "en-US"
    assert language in CHIRP_3_SUPPORTED, f"Unsupported language: {language!r}"
    return language


def _get_or_create_recognizer(
    client: "google.cloud.speech_v2.SpeechClient",
    language: str | None,
    location: str,
) -> str:
    import google.api_core.exceptions
    import google.cloud.speech_v2 as cloud_speech

    _, project = get_google_auth_session()
    if language:
        recognizer_id = f"chirp-3-api--{language.lower()}"
        try:
            # check if recognizer already exists
            recognizer = client.get_recognizer(
                name=f"projects/{project}/locations/{location}/recognizers/{recognizer_id}"
            ).name
        except google.api_core.exceptions.NotFound:
            # create recognizer if it doesn't exist
            recognizer = (
                client.create_recognizer(
                    parent=f"projects/{project}/locations/{location}",
                    recognizer_id=recognizer_id,
                    recognizer=cloud_speech.Recognizer(
                        language_codes=[language], model="chirp_3"
                    ),
                )
                .result()
                .name
            )
    else:
        # no language provided => use default implicit recognizer
        recognizer = f"projects/{project}/locations/{location}/recognizers/_"
    return recognizer


def gemini_transcribe_asr(request: AsrRequest) -> dict:
    config = {}
    language = request.get_supported_language()
    if language:
        config["language_codes"] = [language]
    if request.with_timestamps:
        config["word_timestamp"] = True
    session, project = get_google_auth_session()
    # served from the us and eu multi-regions only
    response = session.post(
        f"https://aiplatform.us.rep.googleapis.com/v1/projects/{project}/locations/us/publishers/google/models/{request.model_id}:generateContent",
        json={
            "contents": [
                {
                    "role": "user",
                    "parts": [
                        {
                            "file_data": {
                                "mime_type": "audio/wav",
                                "file_uri": gs_url_to_uri(request.audio_url),
                            }
                        }
                    ],
                }
            ],
            "generation_config": {"audio_transcription_config": config},
        },
    )
    raise_for_status(response)

    # silent audio has no parts
    candidate = (response.json().get("candidates") or [{}])[0]
    parts = candidate.get("content", {}).get("parts", [])
    chunks = [
        {
            # offsets look like "1.200s", and leave out zero
            "timestamp": (
                float(word.get("startOffset", "0s").removesuffix("s")),
                float(word.get("endOffset", "0s").removesuffix("s")),
            ),
            "text": word["word"],
            "speaker": None,
        }
        for part in parts
        for word in part.get("audioTranscription", {}).get("words", [])
    ]
    return {"text": "".join(part.get("text", "") for part in parts), "chunks": chunks}


def google_tts(text: str, tts_settings: dict) -> bytes:
    """The speech as an mp3."""
    from google.cloud import texttospeech

    voice_name = (
        tts_settings.get("google_voice_name") or DEFAULT_GOOGLE_VOICE_NAME
    ).strip()

    voice = texttospeech.VoiceSelectionParams()
    voice.language_code = "-".join(voice_name.split("-")[:2])
    voice.name = voice_name  # optional

    # Select the type of audio file you want returned
    audio_config = texttospeech.AudioConfig()
    audio_config.audio_encoding = texttospeech.AudioEncoding.MP3
    # Chirp HD voices don't support SSML input, speaking rate and pitch-audio parameters, and the A-Law audio encoding
    if "chirp" not in voice_name.lower():
        audio_config.pitch = tts_settings.get("google_pitch", 0.0)
        audio_config.speaking_rate = tts_settings.get("google_speaking_rate", 1.0)

    # Perform the text-to-speech request on the text input with the selected
    # voice parameters and audio file type
    response = texttospeech.TextToSpeechClient().synthesize_speech(
        input=texttospeech.SynthesisInput(text=text),
        voice=voice,
        audio_config=audio_config,
    )
    return response.audio_content


def google_tts_language_codes() -> list[str]:
    import google.auth.exceptions

    try:
        return sorted(
            {voice.language_codes[0] for voice in google_tts_voices().values()}
        )
    except google.auth.exceptions.DefaultCredentialsError:
        return []


@redis_cache_decorator(ex=settings.REDIS_MODELS_CACHE_EXPIRY, version=2)
def google_tts_voices() -> dict[str, "texttospeech.Voice"]:
    from google.cloud import texttospeech

    voices: list[texttospeech.Voice] = list(
        texttospeech.TextToSpeechClient().list_voices().voices
    )
    voices.sort(key=_voice_sort_key)
    return {voice.name: voice for voice in voices}


_lang_code_sort = ["en-US", "en-IN", "en-GB", "en-AU"]


def _voice_sort_key(voice: "texttospeech.Voice"):
    try:
        lang_index = _lang_code_sort.index(voice.language_codes[0])
    except ValueError:
        lang_index = len(_lang_code_sort)
    return (
        # sort by lang code
        lang_index,
        # put wavenet first
        1 - ("Wavenet" in voice.name),
        # sort alphabetically
        voice.name,
    )


def gemini_tts(text: str, tts_settings: dict) -> bytes:
    """The speech as a wav."""
    model = get_gemini_tts_model(tts_settings)
    voice = tts_settings.get("gemini_tts_voice") or "Kore"
    if voice not in GEMINI_TTS_VOICES:
        raise UserError(f"Unsupported Gemini voice: {voice!r}")

    part = {"text": text}
    style = (tts_settings.get("gemini_tts_style") or "").strip()
    if style:
        part["speech_metadata"] = {"style": style}

    speech_config = {"voice_config": {"voice": voice}}
    language = tts_settings.get("gemini_tts_language")
    if language:
        speech_config["language_code"] = language

    session, project = get_google_auth_session()
    response = session.post(
        f"https://aiplatform.googleapis.com/v1/projects/{project}/locations/global/publishers/google/models/{model.value}:generateContent",
        json={
            "contents": [{"role": "user", "parts": [part]}],
            "generation_config": {
                "response_modalities": ["AUDIO"],
                "speech_config": speech_config,
            },
        },
    )
    raise_for_status(response)

    parts = response.json()["candidates"][0]["content"]["parts"]
    return base64.b64decode(parts[0]["inlineData"]["data"])


def get_gemini_tts_model(tts_settings: dict) -> GeminiTTSModels:
    return (
        GeminiTTSModels.get(tts_settings.get("gemini_tts_model"))
        or DEFAULT_GEMINI_TTS_MODEL
    )


@redis_cache_decorator(ex=settings.REDIS_MODELS_CACHE_EXPIRY)
def google_translate_target_languages() -> dict[str, str]:
    """
    Get list of supported languages for Google Translate.
    :return: Dictionary of language codes and display names.
    """
    from google.cloud import translate_v3 as translate

    _, project = get_google_auth_session()
    parent = f"projects/{project}/locations/global"
    client = translate.TranslationServiceClient()
    supported_languages = client.get_supported_languages(
        parent=parent, display_language_code="en"
    )
    return {
        lang.language_code: lang.display_name
        for lang in supported_languages.languages
        if lang.support_target
    }


def google_detect_languages(texts: list[str], batch_size: int) -> list[str]:
    from google.cloud import translate_v2 as translate

    client = translate.Client()
    return [
        detection["language"]
        for i in range(0, len(texts), batch_size)
        for detection in client.detect_language(texts[i : i + batch_size])
    ]


def google_translate(config: dict, location: str) -> str:
    authed_session, project = get_google_auth_session()
    res = authed_session.post(
        f"https://translation.googleapis.com/v3/projects/{project}/locations/{location}:translateText",
        json=config,
    )
    raise_for_status(res)
    data = res.json()
    try:
        result = data["glossaryTranslations"][0]["translatedText"]
    except (KeyError, IndexError):
        result = data["translations"][0]["translatedText"]
    return result.strip()
