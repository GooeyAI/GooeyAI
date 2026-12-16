from __future__ import annotations

import dataclasses
import time
import typing
from enum import Enum

from daras_ai_v2.exceptions import UserError
from daras_ai_v2.speech.audio import audio_url_to_wav_url, generate_srt, generate_vtt
from daras_ai_v2.speech.azure import AZURE_SUPPORTED, azure_asr
from daras_ai_v2.speech.deepgram import DEEPGRAM_SUPPORTED, deepgram_asr
from daras_ai_v2.speech.elevenlabs import ELEVENLABS_SUPPORTED, elevenlabs_asr
from daras_ai_v2.speech.ghana_nlp import GHANA_NLP_ASR_V2_SUPPORTED, ghana_nlp_asr
from daras_ai_v2.speech.google import (
    CHIRP_3_SUPPORTED,
    CHIRP_SUPPORTED,
    GCP_V1_SUPPORTED,
    GEMINI_TRANSCRIBE_SUPPORTED,
    chirp_3_asr,
    gcp_v1_asr,
    gemini_transcribe_asr,
)
from daras_ai_v2.speech.intron import INTRON_SUPPORTED, intron_asr
from daras_ai_v2.speech.lelapa import LELAPA_ASR_SUPPORTED, lelapa_asr
from daras_ai_v2.speech.mansa import MANSA_ASR_SUPPORTED, mansa_asr
from daras_ai_v2.speech.mistral import VOXTRAL_SUPPORTED, voxtral_asr
from daras_ai_v2.speech.openai import openai_asr
from daras_ai_v2.speech.openrouter import (
    COHERE_TRANSCRIBE_2_SUPPORTED,
    MAI_TRANSCRIBE_SUPPORTED,
    NEMOTRON_TRANSCRIBE_SUPPORTED,
    openrouter_asr,
)
from daras_ai_v2.speech.replicate import (
    WHISPER_LARGE_V3_SUPPORTED,
    replicate_whisper_asr,
)
from daras_ai_v2.speech.sarvam import SARVAM_SUPPORTED_LANGUAGES, saaras_asr
from daras_ai_v2.speech.self_hosted import (
    MMS_SUPPORTED,
    OMNILINGUAL_ASR_SUPPORTED,
    SEAMLESS_v2_ASR_SUPPORTED,
    SRAVAANI_SUPPORTED,
    SUNBIRD_SUPPORTED_LANGUAGES,
    WHISPER_LARGE_V2_SUPPORTED,
    mms_asr,
    nemo_asr,
    omnilingual_asr,
    seamless_asr,
    sravaani_asr,
    whisper_akera_asr,
    whisper_asr,
    whisper_sunbird_asr,
)
from daras_ai_v2.speech.sunbird import SUNFLOWER_ASR_SUPPORTED, sunbird_asr
from daras_ai_v2.speech.types import AsrOutputJson, AsrRequest

if typing.TYPE_CHECKING:
    from usage_costs.models import ModelSku


@dataclasses.dataclass(frozen=True, eq=False)
class AsrModel:
    label: str
    # returns the bare text, or {text, chunks}. None if the model is deprecated
    run: typing.Callable[[AsrRequest], str | dict] | None = None
    model_id: str = ""
    # the model_id of its price row, if it isn't the one above
    price_id: str | None = None
    # "modal" is billed by GPU time in run_asr, and "aks" in call_celery_task.
    # None is an API, billed by audio seconds
    gpu: typing.Literal["modal", "aks"] | None = None
    supports_auto_detect: bool = True
    supports_speech_translation: bool = False
    supports_input_prompt: bool = False
    # for a model of a single language
    forced_language: str | None = None


class AsrModels(Enum):
    whisper_large_v2 = AsrModel(
        label="Whisper Large v2 (openai)",
        run=whisper_asr,
        model_id="openai/whisper-large-v2",
        gpu="aks",
        supports_speech_translation=True,
    )
    whisper_large_v3 = AsrModel(
        label="Whisper Large v3 (openai)",
        run=replicate_whisper_asr,
        model_id="vaibhavs10/incredibly-fast-whisper:c6433aab18b7318bbae316495f1a097fc067deef7d59dc2f33e45077ae5956c7",
        price_id="vaibhavs10/incredibly-fast-whisper",
        supports_speech_translation=True,
    )
    gpt_transcribe = AsrModel(
        label="GPT Transcribe (openai)",
        run=openai_asr,
        model_id="gpt-transcribe",
        supports_input_prompt=True,
    )
    gpt_4_o_audio = AsrModel(
        label="GPT-4o (openai)",
        run=openai_asr,
        model_id="gpt-4o-transcribe",
        supports_input_prompt=True,
    )
    gpt_4_o_mini_audio = AsrModel(
        label="GPT-4o mini (openai)",
        run=openai_asr,
        model_id="gpt-4o-mini-transcribe",
        supports_input_prompt=True,
    )
    gcp_v1 = AsrModel(
        label="Google Cloud V1",
        run=gcp_v1_asr,
        model_id="speech-v1",
        supports_auto_detect=False,
    )
    usm = AsrModel(label="Chirp / USM [Deprecated] (Google V2)")
    chirp_3 = AsrModel(
        label="Chirp 3 (Google V2)",
        run=chirp_3_asr,
        model_id="chirp_3",
    )
    gemini_transcribe_1 = AsrModel(
        label="Gemini Transcribe 1 (Google)",
        run=gemini_transcribe_asr,
        model_id="gemini-transcribe-1",
    )
    deepgram = AsrModel(
        label="Deepgram",
        run=deepgram_asr,
        model_id="nova",
    )
    azure = AsrModel(
        label="Azure Speech",
        run=azure_asr,
        model_id="azure-speech",
        supports_auto_detect=False,
    )
    mai_transcribe_2_5 = AsrModel(
        label="MAI-Transcribe 2.5 (Microsoft)",
        run=openrouter_asr,
        model_id="microsoft/mai-transcribe-2.5",
    )
    cohere_transcribe_2 = AsrModel(
        label="Cohere Transcribe 2",
        run=openrouter_asr,
        model_id="cohere/transcribe-2",
    )
    nemotron_3_5_transcribe = AsrModel(
        label="Nemotron 3.5 Transcribe (NVIDIA)",
        run=openrouter_asr,
        model_id="nvidia/nemotron-3.5-transcribe",
    )
    elevenlabs_scribe_v3 = AsrModel(
        label="ElevenLabs Scribe v3",
        run=elevenlabs_asr,
        model_id="scribe_v3",
    )
    elevenlabs = AsrModel(
        label="ElevenLabs Scribe v1",
        run=elevenlabs_asr,
        model_id="scribe_v1",
    )
    saaras_v4 = AsrModel(
        label="Saaras v4 (Sarvam AI)",
        run=saaras_asr,
        model_id="saaras:v4",
        supports_speech_translation=True,
    )
    saaras_v3 = AsrModel(
        label="Saaras v3 (Sarvam AI)",
        run=saaras_asr,
        model_id="saaras:v3",
        supports_speech_translation=True,
    )
    intron = AsrModel(
        label="Intron Voice API",
        run=intron_asr,
        model_id="intron-voice",
        supports_auto_detect=False,
    )
    seamless_m4t_v2 = AsrModel(
        label="Seamless M4T v2 (Facebook Research)",
        run=seamless_asr,
        model_id="facebook/seamless-m4t-v2-large",
        gpu="aks",
        supports_auto_detect=False,
        supports_speech_translation=True,
    )
    mms_1b_all = AsrModel(
        label="Massively Multilingual Speech (MMS) (Facebook Research)",
        run=mms_asr,
        model_id="facebook/mms-1b-all",
        gpu="aks",
        supports_auto_detect=False,
    )
    meta_omnilingual_asr_llm_7b = AsrModel(
        label="Omnilingual ASR LLM (Meta)",
        run=omnilingual_asr,
        model_id="omniASR_LLM_7B",
        gpu="modal",
    )
    sravaani_v1 = AsrModel(
        label="SraVaani 1.0 (ARTPARK, IISc)",
        run=sravaani_asr,
        model_id="ARTPARK-IISc/SraVaani-1.0",
        gpu="modal",
    )
    voxtral_mini = AsrModel(
        label="Voxtral Mini Transcribe 2",
        run=voxtral_asr,
        model_id="voxtral-mini-2602",
    )

    # GhanaNLP, Mansa and Sunflower publish no price, so they have no price
    # row: the run keeps its old price and Sentry hears of it
    ghana_nlp_asr_v2 = AsrModel(
        label="Ghana NLP ASR v2",
        run=ghana_nlp_asr,
        model_id="ghana-nlp-asr-v2",
        supports_auto_detect=False,
    )
    lelapa = AsrModel(
        label="Vulavula (Lelapa AI)",
        run=lelapa_asr,
        model_id="lelapa-vulavula",
    )
    mansa = AsrModel(
        label="Mansa Transcribe (African Languages Lab)",
        run=mansa_asr,
        model_id="mansa-transcribe",
        supports_auto_detect=False,
    )
    sunflower_asr = AsrModel(
        label="Sunflower ASR (Sunbird AI)",
        run=sunbird_asr,
        model_id="sunflower-asr",
        supports_auto_detect=False,
    )
    whisper_sunbird_large_v3 = AsrModel(
        label="Sunbird Ugandan Whisper v3 (Sunbird AI)",
        run=whisper_sunbird_asr,
        model_id="Sunbird/asr-whisper-large-v3-salt",
        gpu="aks",
    )
    whisper_akera_large_v3 = AsrModel(
        label="Kikuyu v2 Whisper (akera)",
        run=whisper_akera_asr,
        model_id="akera/whisper-large-v3-kik-full_v2",
        gpu="aks",
        forced_language="kik",
    )
    whisper_swahili_medium_v3 = AsrModel(
        label="Jacaranda Health Swahili Whisper v3 (Jacaranda Health)",
        run=whisper_asr,
        model_id="Jacaranda-Health/ASR-STT",
        gpu="aks",
    )
    mbaza_ctc_large = AsrModel(
        label="Mbaza Conformer LG (MbazaNLP)",
        run=nemo_asr,
        model_id="mbazaNLP/stt_rw_sw_lg_conformer_ctc_large",
        gpu="aks",
    )

    seamless_m4t = AsrModel(label="Seamless M4T [Deprecated] (Facebook Research)")
    whisper_chichewa_large_v3 = AsrModel(
        label="Whisper Large v3 chichewa [Deprecated] (opportunity.org)",
        forced_language="shona",
    )
    nemo_english = AsrModel(
        label="Conformer English [Deprecated] (ai4bharat.org)",
        forced_language="en",
    )
    nemo_hindi = AsrModel(
        label="Conformer Hindi [Deprecated] (ai4bharat.org)",
        forced_language="hi",
    )
    whisper_hindi_large_v2 = AsrModel(
        label="Whisper Hindi Large v2 [Deprecated] (Bhashini)",
        forced_language="hi",
    )
    whisper_telugu_large_v2 = AsrModel(
        label="Whisper Telugu Large v2 [Deprecated] (Bhashini)",
        forced_language="te",
    )
    vakyansh_bhojpuri = AsrModel(
        label="Vakyansh Bhojpuri [Deprecated] (Open-Speech-EkStep)",
        forced_language="bho",
    )

    @property
    def label(self) -> str:
        return self.value.label

    def supports_auto_detect(self) -> bool:
        return self.value.supports_auto_detect

    def supports_speech_translation(self) -> bool:
        return self.value.supports_speech_translation

    def supports_input_prompt(self) -> bool:
        return self.value.supports_input_prompt

    @classmethod
    def _deprecated(cls) -> set[AsrModels]:
        return {model for model in cls if not model.value.run}

    @classmethod
    def get(cls, key, default=None):
        try:
            return cls[key]
        except KeyError:
            return default


# in the order that the language filter offers them
asr_supported_languages = {
    AsrModels.saaras_v4: SARVAM_SUPPORTED_LANGUAGES,
    AsrModels.saaras_v3: SARVAM_SUPPORTED_LANGUAGES,
    AsrModels.whisper_large_v3: WHISPER_LARGE_V3_SUPPORTED,
    AsrModels.gpt_transcribe: WHISPER_LARGE_V2_SUPPORTED,
    AsrModels.gpt_4_o_audio: WHISPER_LARGE_V2_SUPPORTED,  # https://platform.openai.com/docs/guides/speech-to-text#supported-languages
    AsrModels.gpt_4_o_mini_audio: WHISPER_LARGE_V2_SUPPORTED,
    AsrModels.whisper_large_v2: WHISPER_LARGE_V2_SUPPORTED,
    AsrModels.whisper_telugu_large_v2: {"te"},
    AsrModels.whisper_chichewa_large_v3: {"shona"},
    AsrModels.whisper_hindi_large_v2: {"hi"},
    AsrModels.vakyansh_bhojpuri: {"bho"},
    AsrModels.nemo_english: {"en"},
    AsrModels.nemo_hindi: {"hi"},
    AsrModels.gcp_v1: GCP_V1_SUPPORTED,
    AsrModels.usm: CHIRP_SUPPORTED,
    AsrModels.chirp_3: CHIRP_3_SUPPORTED,
    AsrModels.deepgram: DEEPGRAM_SUPPORTED,
    AsrModels.elevenlabs_scribe_v3: ELEVENLABS_SUPPORTED,
    AsrModels.elevenlabs: ELEVENLABS_SUPPORTED,
    AsrModels.intron: INTRON_SUPPORTED,
    AsrModels.seamless_m4t_v2: SEAMLESS_v2_ASR_SUPPORTED,
    AsrModels.azure: AZURE_SUPPORTED,
    AsrModels.mms_1b_all: MMS_SUPPORTED,
    AsrModels.meta_omnilingual_asr_llm_7b: OMNILINGUAL_ASR_SUPPORTED,
    AsrModels.sravaani_v1: SRAVAANI_SUPPORTED,
    AsrModels.voxtral_mini: VOXTRAL_SUPPORTED,
    AsrModels.ghana_nlp_asr_v2: GHANA_NLP_ASR_V2_SUPPORTED,
    AsrModels.lelapa: LELAPA_ASR_SUPPORTED,
    AsrModels.mansa: MANSA_ASR_SUPPORTED,
    AsrModels.gemini_transcribe_1: GEMINI_TRANSCRIBE_SUPPORTED,
    AsrModels.mai_transcribe_2_5: MAI_TRANSCRIBE_SUPPORTED,
    AsrModels.cohere_transcribe_2: COHERE_TRANSCRIBE_2_SUPPORTED,
    AsrModels.nemotron_3_5_transcribe: NEMOTRON_TRANSCRIBE_SUPPORTED,
    AsrModels.sunflower_asr: SUNFLOWER_ASR_SUPPORTED,
    AsrModels.whisper_sunbird_large_v3: SUNBIRD_SUPPORTED_LANGUAGES,
    AsrModels.whisper_swahili_medium_v3: {"sw", "en"},
    AsrModels.whisper_akera_large_v3: {"kik"},
    AsrModels.mbaza_ctc_large: {"sw", "rw", "lg"},
}


class AsrOutputFormat(Enum):
    text = "Text"
    json = "JSON"
    srt = "SRT"
    vtt = "VTT"


def run_asr(
    audio_url: str,
    selected_model: str,
    language: str | None = None,
    output_format: str = "text",
    speech_translation_target: str | None = None,
    input_prompt: str | None = None,
) -> str | AsrOutputJson:
    """
    Run ASR on audio.
    Args:
        audio_url (str): url of audio to be transcribed.
        selected_model (str): ASR model to use.
        language: language of the audio
        output_format: format of the output
        speech_translation_target: Speech Translation
    Returns:
        str: Transcribed text.
    """
    selected_model = AsrModels[selected_model]
    if selected_model in AsrModels._deprecated():
        raise UserError(f"Model {selected_model} is deprecated.")
    output_format = AsrOutputFormat[output_format]
    audio_url, size, duration = audio_url_to_wav_url(audio_url)

    started_at = time.monotonic()
    output = selected_model.value.run(
        AsrRequest(
            audio_url=audio_url,
            size=size,
            duration=duration,
            model_id=selected_model.value.model_id,
            supported_languages=asr_supported_languages[selected_model],
            language=language,
            with_timestamps=output_format != AsrOutputFormat.text,
            speech_translation_target=speech_translation_target,
            input_prompt=input_prompt,
        )
    )
    if not isinstance(output, str):
        output = _format_asr_output(output, output_format, selected_model)
    _record_asr_cost(selected_model, duration, time.monotonic() - started_at)
    return output


def _format_asr_output(
    data: dict, output_format: AsrOutputFormat, model: AsrModels
) -> str | AsrOutputJson:
    match output_format:
        case AsrOutputFormat.text:
            return data["text"].strip()
        case AsrOutputFormat.json:
            return data
        case AsrOutputFormat.srt:
            assert data.get("chunks"), f"{model.label} can't generate SRT"
            return generate_srt(data["chunks"])
        case AsrOutputFormat.vtt:
            assert data.get("chunks"), f"{model.label} can't generate VTT"
            return generate_vtt(data["chunks"])


def _record_asr_cost(model: AsrModels, audio_seconds: float, run_seconds: float):
    """Bill the running saved run by what the provider charges us."""
    import sentry_sdk

    from usage_costs.cost_utils import record_cost_auto
    from usage_costs.models import ModelSku

    pricing_key = get_asr_pricing_key(model)
    if not pricing_key:
        return
    model_id, sku = pricing_key
    if sku == ModelSku.gpu_ms:
        quantity = int(run_seconds * 1000)
    else:
        quantity = audio_seconds
    if not record_cost_auto(model_id, sku, quantity):
        # the run keeps its old price
        sentry_sdk.capture_message(
            f"No pricing for ASR model {model.name}: "
            f"model_id={model_id}, sku={sku.label}",
            level="warning",
        )


def get_asr_pricing_key(model: AsrModels) -> tuple[str, ModelSku] | None:
    """The price row run_asr bills the model against, as (model_id, sku): GPU
    time on Modal, audio seconds for an API. None for a model on our AKS GPUs:
    call_celery_task bills its GPU time."""
    from usage_costs.models import ModelSku

    if model in AsrModels._deprecated() or model.value.gpu == "aks":
        return None
    model_id = model.value.price_id or model.value.model_id
    if model.value.gpu == "modal":
        return model_id, ModelSku.gpu_ms
    return model_id, ModelSku.audio_seconds
