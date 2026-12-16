from __future__ import annotations

import time
import typing

from daras_ai.image_input import upload_file_from_bytes
from daras_ai_v2 import settings
from daras_ai_v2.custom_enum import GooeyEnum
from daras_ai_v2.output_filename import get_output_filename
from daras_ai_v2.redis_cache import redis_cache_decorator
from daras_ai_v2.speech.azure import (
    DEFAULT_AZURE_VOICE_NAME,
    azure_tts,
    azure_tts_language_codes,
)
from daras_ai_v2.speech.elevenlabs import (
    ELEVEN_V4_TTS_SUPPORTED_LANGUAGES,
    elevenlabs_tts,
)
from daras_ai_v2.speech.ghana_nlp import ghana_nlp_tts
from daras_ai_v2.speech.google import (
    DEFAULT_GOOGLE_VOICE_NAME,
    GEMINI_TTS_SUPPORTED_LANGUAGES,
    gemini_tts,
    get_gemini_tts_model,
    google_tts,
    google_tts_language_codes,
)
from daras_ai_v2.speech.intron import INTRON_TTS_LANGUAGES, intron_tts
from daras_ai_v2.speech.openai import (
    OPENAI_TTS_SUPPORTED_LANGUAGES,
    get_openai_tts_model,
    openai_tts,
)
from daras_ai_v2.speech.openrouter import get_openrouter_tts_model, openrouter_tts
from daras_ai_v2.speech.sarvam import (
    SARVAM_TTS_LANGUAGES,
    get_sarvam_tts_model,
    sarvam_tts,
)
from daras_ai_v2.speech.self_hosted import (
    BARK_TTS_SUPPORTED_LANGUAGES,
    MMS_TTS_SUPPORTED_LANGUAGES,
    bark_tts,
    mms_tts,
)
from daras_ai_v2.speech.sunbird import SUNBIRD_TTS_VOICES, sunbird_tts
from daras_ai_v2.speech.uberduck import uberduck_tts
from usage_costs.models import ModelSku


class TTSProvider(typing.NamedTuple):
    value: str
    sample_rate: int


class TextToSpeechProviders(TTSProvider, GooeyEnum):
    GOOGLE_TTS = TTSProvider(value="Google Text-to-Speech", sample_rate=24000)
    ELEVEN_LABS = TTSProvider(value="Eleven Labs", sample_rate=44100)
    UBERDUCK = TTSProvider(value="Uberduck.ai", sample_rate=22050)
    BARK = TTSProvider(value="Bark (suno-ai)", sample_rate=24000)
    AZURE_TTS = TTSProvider(value="Azure Text-to-Speech", sample_rate=16000)
    OPEN_AI = TTSProvider(value="OpenAI", sample_rate=24000)
    GHANA_NLP = TTSProvider(value="GhanaNLP Text-To-Speech", sample_rate=16000)
    MMS_TTS = TTSProvider(value="MMS TTS (Meta)", sample_rate=16000)
    SARVAM = TTSProvider(value="Bulbul (Sarvam AI)", sample_rate=24000)
    GEMINI_TTS = TTSProvider(value="Gemini TTS", sample_rate=24000)
    INTRON = TTSProvider(value="Sahara v2.5 (Intron)", sample_rate=22050)
    SUNBIRD = TTSProvider(value="Sunflower TTS (Sunbird AI)", sample_rate=24000)
    OPENROUTER = TTSProvider(value="OpenRouter", sample_rate=44100)


class TTSFunction(typing.NamedTuple):
    # takes the text and the run's settings, and returns the audio
    run: typing.Callable[[str, dict], bytes]
    file_ext: str
    content_type: str | None = None
    show_upload_status: bool = False


# Bark and MMS TTS are not here: they upload the audio themselves
TTS_FUNCTIONS = {
    TextToSpeechProviders.GOOGLE_TTS: TTSFunction(google_tts, ".mp3", show_upload_status=True),
    TextToSpeechProviders.ELEVEN_LABS: TTSFunction(elevenlabs_tts, ".mp3", show_upload_status=True),
    TextToSpeechProviders.UBERDUCK: TTSFunction(uberduck_tts, ".wav", show_upload_status=True),
    TextToSpeechProviders.AZURE_TTS: TTSFunction(azure_tts, ".mp3", "audio/mpeg"),
    TextToSpeechProviders.OPEN_AI: TTSFunction(openai_tts, ".mp3"),
    TextToSpeechProviders.GHANA_NLP: TTSFunction(ghana_nlp_tts, ".wav"),
    TextToSpeechProviders.SARVAM: TTSFunction(sarvam_tts, ".wav", "audio/wav"),
    TextToSpeechProviders.GEMINI_TTS: TTSFunction(gemini_tts, ".wav", "audio/wav", show_upload_status=True),
    TextToSpeechProviders.INTRON: TTSFunction(intron_tts, ".wav", "audio/wav", show_upload_status=True),
    TextToSpeechProviders.SUNBIRD: TTSFunction(sunbird_tts, ".wav", "audio/wav"),
    TextToSpeechProviders.OPENROUTER: TTSFunction(openrouter_tts, ".mp3", "audio/mpeg"),
}  # fmt: skip


@redis_cache_decorator(ex=settings.REDIS_MODELS_CACHE_EXPIRY, version=5)
def tts_supported_languages_by_provider() -> dict[TextToSpeechProviders, list[str]]:
    return {
        TextToSpeechProviders.GOOGLE_TTS: google_tts_language_codes(),
        TextToSpeechProviders.AZURE_TTS: azure_tts_language_codes(),
        TextToSpeechProviders.MMS_TTS: MMS_TTS_SUPPORTED_LANGUAGES,
        TextToSpeechProviders.BARK: [code for _, code in BARK_TTS_SUPPORTED_LANGUAGES],
        TextToSpeechProviders.ELEVEN_LABS: ELEVEN_V4_TTS_SUPPORTED_LANGUAGES,
        TextToSpeechProviders.OPEN_AI: OPENAI_TTS_SUPPORTED_LANGUAGES,
        TextToSpeechProviders.UBERDUCK: ["en"],
        TextToSpeechProviders.GHANA_NLP: ["tw"],
        TextToSpeechProviders.SARVAM: list(SARVAM_TTS_LANGUAGES),
        TextToSpeechProviders.GEMINI_TTS: GEMINI_TTS_SUPPORTED_LANGUAGES,
        TextToSpeechProviders.INTRON: list(INTRON_TTS_LANGUAGES),
        TextToSpeechProviders.SUNBIRD: list(SUNBIRD_TTS_VOICES),
        TextToSpeechProviders.OPENROUTER: ELEVEN_V4_TTS_SUPPORTED_LANGUAGES,
    }


def run_tts(
    text: str, provider: TextToSpeechProviders, tts_settings: dict
) -> typing.Generator[str, None, str]:
    started_at = time.monotonic()
    if provider in (TextToSpeechProviders.GOOGLE_TTS, TextToSpeechProviders.AZURE_TTS):
        import emoji

        # Bill only the characters sent to the speech service.
        text = emoji.replace_emoji(text)
    if provider == TextToSpeechProviders.BARK:
        return bark_tts(text, get_output_filename(".wav", model_label=provider.value))
    if provider == TextToSpeechProviders.MMS_TTS:
        audio_url = mms_tts(
            text, tts_settings, get_output_filename(".wav", model_label=provider.value)
        )
    else:
        fn = TTS_FUNCTIONS[provider]
        audio = fn.run(text, tts_settings)
        if fn.show_upload_status:
            yield "Uploading Audio file..."
        audio_url = upload_file_from_bytes(
            get_output_filename(fn.file_ext, model_label=provider.value),
            audio,
            fn.content_type,
        )

    record_tts_cost(
        provider,
        tts_settings,
        characters=len(text),
        run_seconds=time.monotonic() - started_at,
    )
    return audio_url


def record_tts_cost(
    provider: TextToSpeechProviders,
    tts_settings: dict,
    *,
    characters: int,
    run_seconds: float,
):
    """Bill the running saved run by what the provider charges us."""
    import sentry_sdk

    from usage_costs.cost_utils import record_cost_auto

    pricing_key = get_tts_pricing_key(provider, tts_settings)
    if not pricing_key:
        return
    model_id, sku = pricing_key
    if sku == ModelSku.gpu_ms:
        quantity = int(run_seconds * 1000)
    else:
        quantity = characters
    if not record_cost_auto(model_id, sku, quantity):
        # the run keeps the flat price
        sentry_sdk.capture_message(
            f"No pricing for TTS provider {provider.name}: "
            f"model_id={model_id}, sku={sku.label}",
            level="warning",
        )


def get_tts_pricing_key(
    provider: TextToSpeechProviders, tts_settings: dict
) -> tuple[str, ModelSku] | None:
    """The price row the run is billed against, as (model_id, sku), from the
    provider settings: GPU time on Modal, characters for an API. None for a run
    that is not billed here: ElevenLabs keeps its own price, call_celery_task
    bills Bark's GPU time on AKS, and a Google voice type with no price of its
    own keeps the flat price."""
    match provider:
        case TextToSpeechProviders.MMS_TTS:
            return "mms-tts", ModelSku.gpu_ms
        case TextToSpeechProviders.OPEN_AI:
            model_id = get_openai_tts_model(tts_settings).value
        case TextToSpeechProviders.GOOGLE_TTS:
            voice_name = (
                tts_settings.get("google_voice_name") or DEFAULT_GOOGLE_VOICE_NAME
            ).lower()
            model_id = next(
                (
                    model_id
                    for voice_type, model_id in GOOGLE_VOICE_TYPE_MODEL_IDS.items()
                    if voice_type in voice_name
                ),
                None,
            )
        case TextToSpeechProviders.AZURE_TTS:
            # e.g. en-US-Ava:DragonHDLatestNeural
            voice_name = (
                tts_settings.get("azure_voice_name") or DEFAULT_AZURE_VOICE_NAME
            )
            model_id = "neural-hd" if "HD" in voice_name else "neural"
        case TextToSpeechProviders.GEMINI_TTS:
            model_id = get_gemini_tts_model(tts_settings).value
        case TextToSpeechProviders.SARVAM:
            model_id = get_sarvam_tts_model(tts_settings).value
        case TextToSpeechProviders.OPENROUTER:
            model_id = get_openrouter_tts_model(tts_settings).value
        case _:
            model_id = TTS_PROVIDER_MODEL_IDS.get(provider)
    if not model_id:
        return None
    return model_id, ModelSku.characters


# providers with one model billed by characters: the model_id of its price row
TTS_PROVIDER_MODEL_IDS = {
    TextToSpeechProviders.INTRON: "sahara-v2.5",
    # no published price: these have no price row, so the run keeps the flat
    # price and Sentry hears of it
    TextToSpeechProviders.GHANA_NLP: "ghana-nlp-tts",
    TextToSpeechProviders.UBERDUCK: "uberduck",
    TextToSpeechProviders.SUNBIRD: "sunflower-tts",
}

# Google prices each voice type differently; older types share a newer one's
# price. The type is part of the voice name: en-IN-Chirp3-HD-Aoede
GOOGLE_VOICE_TYPE_MODEL_IDS = {
    "studio": "Studio",
    "chirp3-hd": "Chirp3-HD",
    "chirp-hd": "Chirp3-HD",
    "journey": "Chirp3-HD",
    "neural2": "Neural2",
    "polyglot": "Neural2",
    "wavenet": "Wavenet",
    "standard": "Standard",
}
