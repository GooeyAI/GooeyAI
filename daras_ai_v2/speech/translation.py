from __future__ import annotations

import typing
from enum import Enum

import requests
from django.db.models import F

from daras_ai_v2 import settings
from daras_ai_v2.exceptions import UserError, raise_for_status
from daras_ai_v2.functional import flatten, map_parallel
from daras_ai_v2.google_auth import get_google_auth_session
from daras_ai_v2.language_filters import normalised_lang_in_collection
from daras_ai_v2.redis_cache import redis_cache_decorator
from daras_ai_v2.speech.ghana_nlp import GHANA_API_AUTH_HEADERS
from daras_ai_v2.speech.self_hosted import SEAMLESS_v2_ASR_SUPPORTED
from daras_ai_v2.text_splitter import text_splitter

if typing.TYPE_CHECKING:
    from usage_costs.models import ModelSku

TRANSLATE_BATCH_SIZE = 8
MAYURA_MAX_LEN = 1_000
GHANA_NLP_MAXLEN = 500

# https://cloud.google.com/translate/docs/languages#roman
TRANSLITERATION_SUPPORTED = {"ar", "bn", " gu", "hi", "ja", "kn", "ru", "ta", "te"}

# https://docs.lelapa.ai/getting-started/language-support
LELAPA_MT_SUPPORTED = {"nso_Latn", "afr_Latn", "sot_Latn", "ssw_Latn", "tso_Latn", "tsn_Latn", "xho_Latn", "zul_Latn", "eng_Latn", "swh_Latn", "sna_Latn", "yor_Latn", "hau_Latn"}  # fmt: skip

# https://docs.sarvam.ai/api-reference/text/translate-text
MAYURA_SUPPORTED_LANGUAGES = {
    "bn-IN", "en-IN", "gu-IN", "hi-IN", "kn-IN", "ml-IN", "mr-IN", "od-IN", "pa-IN", "ta-IN", "te-IN",
}  # fmt: skip


class TranslationModel(typing.NamedTuple):
    label: str
    supports_glossary: bool = False
    supports_auto_detect: bool = False
    is_asr_model: bool = False


class TranslationModels(TranslationModel, Enum):
    google = TranslationModel(
        label="Google Translate",
        supports_glossary=True,
        supports_auto_detect=True,
    )
    ghana_nlp = TranslationModel(label="Ghana NLP Translate")
    lelapa = TranslationModel(label="Vulavula (Lelapa AI)")
    sarvam_mayura_v1 = TranslationModel(
        label="Mayura v1 (Sarvam AI)",
        supports_auto_detect=True,
    )
    saaras_v4 = TranslationModel(label="Saaras v4 (Sarvam AI)", is_asr_model=True)
    saaras_v3 = TranslationModel(label="Saaras v3 (Sarvam AI)", is_asr_model=True)
    whisper_large_v2 = TranslationModel(
        label="Whisper Large v2 (inbuilt)", is_asr_model=True
    )
    whisper_large_v3 = TranslationModel(
        label="Whisper Large v3 (inbuilt)", is_asr_model=True
    )
    seamless_m4t_v2 = TranslationModel(
        label="Seamless M4T v2 (inbuilt)", is_asr_model=True
    )

    @classmethod
    def get(cls, key, default=None):
        try:
            return cls[key]
        except KeyError:
            return default

    @classmethod
    def target_languages_by_model(cls) -> dict[TranslationModel, typing.Iterable[str]]:
        return {e: e.supported_target_languages() for e in cls if not e.is_asr_model}

    def supported_target_languages(self) -> typing.Iterable[str]:
        match self:
            case self.google:
                return google_translate_target_languages().keys()
            case self.ghana_nlp:
                return (
                    ghana_nlp_translate_target_languages().keys()
                    if settings.GHANA_NLP_SUBKEY
                    else []
                )
            case self.seamless_m4t_v2:
                return SEAMLESS_v2_ASR_SUPPORTED
            case self.lelapa:
                return LELAPA_MT_SUPPORTED
            case self.sarvam_mayura_v1:
                return MAYURA_SUPPORTED_LANGUAGES
            case _:
                return ["en"]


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


def run_translate(
    texts: list[str],
    target_language: str,
    source_language: str | None = None,
    glossary_url: str | None = None,
    model: str = TranslationModels.google.name,
):
    if not model:
        return texts

    if model == TranslationModels.google.name:
        return run_google_translate(
            texts=texts,
            target_language=target_language,
            source_language=source_language,
            glossary_url=glossary_url,
        )
    elif model == TranslationModels.ghana_nlp.name:
        return run_ghana_nlp_translate(
            texts=texts,
            target_language=target_language,
            source_language=source_language,
        )
    elif model == TranslationModels.lelapa.name:
        return run_lelapa_translate(
            texts=texts,
            target_language=target_language,
            source_language=source_language,
        )
    elif model == TranslationModels.sarvam_mayura_v1.name:
        return run_sarvam_translate(
            texts=texts,
            target_language=target_language,
            source_language=source_language,
        )
    else:
        raise ValueError("Unsupported translation model: " + str(model))


def run_ghana_nlp_translate(
    texts: list[str], target_language: str, source_language: str
) -> list[str]:
    assert source_language and target_language, (
        "Both Source & Target language is required for Ghana NLP"
    )
    source_language = normalised_lang_in_collection(
        source_language, ghana_nlp_translate_target_languages()
    )
    target_language = normalised_lang_in_collection(
        target_language, ghana_nlp_translate_target_languages()
    )
    if source_language == target_language:
        return texts
    return map_parallel(
        lambda doc: _call_ghana_nlp_chunked(doc, source_language, target_language),
        texts,
        max_workers=TRANSLATE_BATCH_SIZE,
    )


def _call_ghana_nlp_chunked(
    text: str, source_language: str, target_language: str
) -> str:
    return "".join(
        map_parallel(
            lambda doc: _call_ghana_nlp_raw(doc.text, source_language, target_language),
            text_splitter(text, chunk_size=GHANA_NLP_MAXLEN, length_function=len),
            max_workers=TRANSLATE_BATCH_SIZE,
        )
    )


def _call_ghana_nlp_raw(text: str, source_language: str, target_language: str) -> str:
    r = requests.post(
        "https://translation-api.ghananlp.org/v1/translate",
        headers=GHANA_API_AUTH_HEADERS,
        json={"in": text, "lang": source_language + "-" + target_language},
    )
    raise_for_status(r)
    return r.json()


def run_lelapa_translate(
    texts: list[str], target_language: str, source_language: str
) -> list[str]:
    assert source_language and target_language, (
        "Both Source & Target language are required"
    )
    return map_parallel(
        lambda text: _call_lelapa_translate_raw(text, source_language, target_language),
        texts,
        max_workers=TRANSLATE_BATCH_SIZE,
    )


def _call_lelapa_translate_raw(
    text: str, source_language: str, target_language: str
) -> str:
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
    record_translation_cost(TranslationModels.lelapa, text)
    return r.json()["translation"][0]["translated_text"]  # yes


def run_sarvam_translate(
    texts: list[str], target_language: str, source_language: str | None = None
) -> list[str]:
    assert target_language, "Target language is required for Sarvam AI"
    if source_language and source_language != "auto":
        source_language = normalised_lang_in_collection(
            source_language, MAYURA_SUPPORTED_LANGUAGES
        )
    else:
        source_language = "auto"
    target_language = normalised_lang_in_collection(
        target_language, MAYURA_SUPPORTED_LANGUAGES
    )
    if source_language == target_language:
        return texts
    return map_parallel(
        lambda text: _call_sarvam_translate_chunked(
            text, source_language, target_language
        ),
        texts,
        max_workers=TRANSLATE_BATCH_SIZE,
    )


def _call_sarvam_translate_chunked(
    text: str, source_language: str, target_language: str
) -> str:
    return "\n".join(
        map_parallel(
            lambda doc: _call_sarvam_translate_raw(
                doc.text, source_language, target_language
            ),
            text_splitter(
                text,
                chunk_size=MAYURA_MAX_LEN,
                length_function=len,
            ),
            max_workers=TRANSLATE_BATCH_SIZE,
        )
    )


def _call_sarvam_translate_raw(
    text: str, source_language: str, target_language: str
) -> str:
    r = requests.post(
        "https://api.sarvam.ai/translate",
        headers={"api-subscription-key": settings.SARVAM_API_KEY},
        json={
            "input": text,
            "source_language_code": source_language,
            "target_language_code": target_language,
            "model": "mayura:v1",
        },
    )
    raise_for_status(r)
    record_translation_cost(TranslationModels.sarvam_mayura_v1, text)
    return r.json()["translated_text"]


def run_google_translate(
    texts: list[str],
    target_language: str,
    source_language: str | None = None,
    glossary_url: str | None = None,
) -> list[str]:
    """
    Translate text using the Google Translate API.
    Args:
        texts (list[str]): Text to be translated.
        target_language (str): Language code to translate to.
        source_language (str): Language code to translate from.
        glossary_url (str): URL of glossary file.
    Returns:
        list[str]: Translated text.
    """
    from google.cloud import translate_v2 as translate

    supported_languages = google_translate_target_languages()
    if source_language:
        try:
            source_language = normalised_lang_in_collection(
                source_language, supported_languages
            )
        except UserError:
            source_language = None  # autodetect
    target_language = normalised_lang_in_collection(
        target_language, supported_languages
    )

    # if the language supports transliteration, we should check if the script is Latin
    if source_language and source_language not in TRANSLITERATION_SUPPORTED:
        detected_source_languges = [source_language] * len(texts)
    else:
        translate_client = translate.Client()
        detections = flatten(
            translate_client.detect_language(texts[i : i + TRANSLATE_BATCH_SIZE])
            for i in range(0, len(texts), TRANSLATE_BATCH_SIZE)
        )
        detected_source_languges = [detection["language"] for detection in detections]
        # Google charges a separate detect call at the same rate as a translation
        record_translation_cost(TranslationModels.google, "".join(texts))

    # fix for when sometimes google might detect a different language than the user provided one
    if source_language:
        detected_source_languges = [
            code if source_language in code.split("-")[0] else source_language
            for code in detected_source_languges
        ]

    return map_parallel(
        lambda text, src_lang: _translate_text(
            text, target_language, src_lang, glossary_url
        ),
        texts,
        detected_source_languges,
        max_workers=TRANSLATE_BATCH_SIZE,
    )


def _translate_text(
    text: str,
    target_language: str,
    source_language: str,
    glossary_url: str | None,
) -> str:
    is_romanized = source_language.endswith("-Latn")
    source_language = source_language.split("-")[0]
    enable_transliteration = (
        is_romanized and source_language in TRANSLITERATION_SUPPORTED
    )

    # prevent incorrect API calls
    if not text or source_language == target_language or source_language == "und":
        return text

    config = {
        "target_language_code": target_language,
        "contents": text,
        "mime_type": "text/plain",
        "transliteration_config": {"enable_transliteration": enable_transliteration},
    }
    if source_language != "auto":
        config["source_language_code"] = source_language

    if glossary_url and not enable_transliteration:
        from glossary_resources.models import GlossaryResource

        gr = GlossaryResource.objects.get_or_create_from_url(glossary_url)[0]
        GlossaryResource.objects.filter(pk=gr.pk).update(
            usage_count=F("usage_count") + 1
        )
        location = gr.location
        config["glossary_config"] = {
            "glossary": gr.get_glossary_path(),
            "ignoreCase": True,
        }
    else:
        location = "global"

    authed_session, project = get_google_auth_session()
    res = authed_session.post(
        f"https://translation.googleapis.com/v3/projects/{project}/locations/{location}:translateText",
        json=config,
    )
    raise_for_status(res)
    record_translation_cost(TranslationModels.google, text)
    data = res.json()
    try:
        result = data["glossaryTranslations"][0]["translatedText"]
    except (KeyError, IndexError):
        result = data["translations"][0]["translatedText"]
    return result.strip()


def record_translation_cost(model: TranslationModels, text: str):
    """Bill the running saved run for one successful call to the provider."""
    from usage_costs.cost_utils import record_cost_auto

    model_id, sku = get_translation_pricing_key(model)
    record_cost_auto(model_id, sku, len(text))


def get_translation_pricing_key(
    model: TranslationModels,
) -> tuple[str, ModelSku] | None:
    """The price row a translation is billed against, as (model_id, sku). None
    for GhanaNLP, which publishes no price, and for the models that translate
    as part of the ASR call."""
    from usage_costs.models import ModelSku

    match model:
        case TranslationModels.google:
            return "google-translate-nmt", ModelSku.characters
        case TranslationModels.sarvam_mayura_v1:
            return "mayura:v1", ModelSku.characters
        case TranslationModels.lelapa:
            return "lelapa-vulavula", ModelSku.characters
        case _:
            return None


def should_translate_lang(tag: str) -> bool:
    return tag and tag.split("-")[0] not in {"en", "eng"}
