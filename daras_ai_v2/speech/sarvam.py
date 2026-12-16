from __future__ import annotations

import base64
import binascii
import time

import requests
import yarl

from daras_ai_v2 import settings
from daras_ai_v2.custom_enum import GooeyEnum
from daras_ai_v2.exceptions import UserError, raise_for_status
from daras_ai_v2.language_filters import normalised_lang_in_collection
from daras_ai_v2.speech.audio import download_audio
from daras_ai_v2.speech.types import AsrRequest

SAARAS_BATCH_MAX_POLLS = 360
SAARAS_BATCH_POLL_INTERVAL_SECONDS = 5
SARVAM_ASR_BASE_URL = yarl.URL("https://api.sarvam.ai/speech-to-text")

# Saaras v3 and v4: the 22 scheduled Indian languages and English
SARVAM_SUPPORTED_LANGUAGES = {
    "as-IN", "bn-IN", "brx-IN", "doi-IN", "en-IN", "gu-IN", "hi-IN", "kn-IN", "kok-IN", "ks-IN", "mai-IN",
    "ml-IN", "mni-IN", "mr-IN", "ne-IN", "od-IN", "pa-IN", "sa-IN", "sat-IN", "sd-IN", "ta-IN", "te-IN", "ur-IN",
}  # fmt: skip


class SarvamTTSModels(GooeyEnum):
    bulbul_v3 = "bulbul:v3"
    bulbul_v4_flash = "bulbul:v4-flash"


DEFAULT_SARVAM_TTS_MODEL = SarvamTTSModels.bulbul_v3
BULBUL_MAX_INPUT_CHARS = 2_500

SARVAM_TTS_LANGUAGES = {
    "en-IN": "English",
    "bn-IN": "Bengali",
    "gu-IN": "Gujarati",
    "hi-IN": "Hindi",
    "kn-IN": "Kannada",
    "ml-IN": "Malayalam",
    "mr-IN": "Marathi",
    "od-IN": "Odia",
    "pa-IN": "Punjabi",
    "ta-IN": "Tamil",
    "te-IN": "Telugu",
}

BULBUL_V4_LANGUAGES = {
    code: language
    for code, language in SARVAM_TTS_LANGUAGES.items()
    if code not in {"ml-IN", "od-IN"}
}

SARVAM_TTS_LANGUAGES_BY_MODEL = {
    SarvamTTSModels.bulbul_v3: SARVAM_TTS_LANGUAGES,
    SarvamTTSModels.bulbul_v4_flash: BULBUL_V4_LANGUAGES,
}

SARVAM_TTS_SPEAKERS = {
    "shubh": "Shubh", "aditya": "Aditya", "ritu": "Ritu", "priya": "Priya", "neha": "Neha", "rahul": "Rahul",
    "pooja": "Pooja", "rohan": "Rohan", "simran": "Simran", "kavya": "Kavya", "amit": "Amit", "dev": "Dev",
    "ishita": "Ishita", "shreya": "Shreya", "ratan": "Ratan", "varun": "Varun", "manan": "Manan", "sumit": "Sumit",
    "roopa": "Roopa", "kabir": "Kabir", "aayan": "Aayan", "ashutosh": "Ashutosh", "advait": "Advait", "anand": "Anand",
    "tanya": "Tanya", "tarun": "Tarun", "sunny": "Sunny", "mani": "Mani", "gokul": "Gokul", "vijay": "Vijay",
    "shruti": "Shruti", "suhani": "Suhani", "mohit": "Mohit", "kavitha": "Kavitha", "rehan": "Rehan", "soham": "Soham",
    "rupali": "Rupali",
}  # fmt: skip

# <voice>_<language>_<use case>; the first is the model's default
# https://docs.sarvam.ai/api/api-guides-tutorials/text-to-speech/voices
BULBUL_V4_SPEAKERS = [
    "shubh_enhi_ads", "aarti_hi_customer", "aayan_hi_conversational", "aditi_en_stories",
    "aditya_hi_conversational", "aditya_hi_sales", "advait_hi_character", "amelia_en_conversational",
    "amit_hi_conversational", "anand_hi_documentary", "anand_hi_news", "anand_pa_conversation",
    "anand_pa_customer", "aparna_en_companion", "aparna_en_edtech", "aparna_hi_customer", "aparna_hi_kyc",
    "aravind_ta_ads", "aravind_ta_suspense", "arnab_bn_conversation", "aryaman_hi_ads", "ashok_hi_character",
    "ashok_hi_news", "ashutosh_hi_conversational", "ashwin_en_sports", "ashwin_en_sports_energetic",
    "bhavik_gu_conversation", "bimal_bn_suspense", "chaitra_hi_customer", "chaitra_kn_conversation",
    "chaitra_kn_narration", "chandrika_en_stories", "chetan_kn_conversation", "chhavi_hi_kids",
    "chirag_hi_social", "dev_en_conversational", "dev_en_recovery", "deven_en_conversation",
    "girish_en_devotional", "girish_en_documentary", "girish_hi_devotional", "gokul_ta_narration",
    "harpreet_pa_narration", "ishita_en_customer", "ishita_en_medical", "ishita_en_numbers", "ishita_en_social",
    "ishita_en_stories", "ishita_enhi_companion", "ishita_enhi_customer", "ishita_enhi_customer_expressive",
    "ishita_hi_ads", "ishita_hi_ads_informal", "ishita_hi_banking", "ishita_hi_devotional", "ishita_hi_edtech",
    "ishita_hi_numbers", "ishita_hi_social", "ishita_mr_conversational", "jaspal_pa_banking",
    "kabir_hi_conversational", "kalpit_en_edtech", "kangkana_as_conversational", "kavitha_te_conversation",
    "kavitha_te_narration", "kavya_hi_conversational", "kunal_hi_kids", "mahesh_hi_documentary",
    "manan_hi_conversational", "mani_hi_conversational", "mani_hi_devotional", "mohit_hi_conversational",
    "mouchumi_as_conversational", "mrunal_mr_narration", "mukul_hi_ads", "mukul_hi_suspense",
    "mukul_mr_stories", "nachiket_en_ads", "nachiket_hi_devotional", "neha_en_customer", "neha_en_latenight",
    "neha_mr_narration", "nilesh_mr_conversation", "nupur_en_kids", "ojas_en_social", "payal_en_edtech",
    "pooja_gu_conversational", "pooja_gu_customer", "pooja_te_conversation", "priya_hi_recovery",
    "rahul_hi_conversational", "ratan_hi_customer_expressive", "ratan_hi_devotional", "ratan_hi_documentary",
    "ratan_hi_latenight", "ratan_hi_latenight_warm", "ratan_hi_recovery", "ratan_hi_social", "ratan_hi_sports",
    "rehan_hi_social", "ritu_en_edtech", "ritu_en_latenight", "ritu_en_medical", "ritu_en_reels",
    "ritu_hi_ads_formal", "ritu_hi_ads_informal", "ritu_hi_banking", "ritu_hi_conversation", "ritu_hi_customer",
    "ritu_hi_customer_utility", "ritu_hi_customer_warm", "ritu_hi_edtech", "ritu_hi_edtech_bot",
    "ritu_hi_insurance", "ritu_hi_kids", "ritu_hi_medical", "ritu_hi_reels", "ritu_hi_sales", "ritu_hi_social",
    "ritu_hi_social_lively", "ritu_mr_insurance", "ritu_mr_narration", "rohan_en_recovery",
    "roopa_bn_conversational", "roopa_en_conversational", "roopa_hi_companion", "roopa_hi_conversational",
    "roopa_hi_market", "roopa_hi_narration", "roopa_hi_recovery", "rupali_mr_stories", "rustom_en_suspense",
    "sanchita_en_companion", "sanchita_en_insurance", "sanchita_en_market", "sanchita_en_recovery",
    "sanchita_en_social", "sanchita_enhi_companion", "sanchita_hi_ads_formal", "sanchita_hi_ads_informal",
    "sanchita_hi_assistant", "sanchita_hi_banking", "sanchita_hi_edtech", "sanchita_hi_feedback",
    "sanchita_hi_interview", "sanchita_hi_kyc", "sanchita_hi_market", "sanchita_hi_romantic",
    "sanchita_hi_social", "sarang_en_narration", "sarika_hi_conversation", "shabana_en_edtech",
    "shalini_en_companion", "shalini_en_customer", "shalini_enhi_companion", "shalini_enhi_customer",
    "shalini_hi_companion", "shalini_hi_social", "shilpa_hi_narration", "shreya_hi_conversational",
    "shreya_hi_news", "shruti_hi_edtech", "shubh_en_ads", "shubh_en_audiobook", "shubh_en_narration",
    "shubh_en_narration_gentle", "shubh_en_numbers", "shubh_en_recovery", "shubh_en_sports",
    "shubh_enhi_banking", "shubh_enhi_companion", "shubh_hi_ads", "shubh_hi_customer", "shubh_hi_devotional",
    "shubh_hi_ecomm", "shubh_hi_recovery", "shubh_hi_stories_dramatic", "shubh_hi_stories_mixed",
    "simran_en_ads", "simran_en_automobile", "simran_en_conversation", "simran_en_customer", "simran_en_edtech",
    "simran_en_edtech_bot", "simran_en_narration", "simran_en_recovery", "simran_en_sales",
    "simran_en_therapist", "simran_enhi_banking_expressive", "simran_enhi_companion", "simran_enhi_customer",
    "simran_hi_assistant", "simran_hi_automobile", "simran_hi_conversation", "simran_hi_latenight",
    "simran_hi_narration", "simran_hi_news", "simran_hi_news_breaking", "simran_hi_recovery", "simran_hi_sales",
    "simran_hi_social_energetic", "simran_hi_social_excited", "soham_mr_narration", "sophia_en_conversational",
    "suchitra_hi_ecomm", "suchitra_kn_narration", "suhani_hi_social", "suman_hi_companion",
    "sumit_hi_conversational", "sunny_en_social", "sunny_enhi_customer", "sunny_hi_ads", "sunny_hi_reels",
    "tanya_hi_narration", "tarun_hi_conversational", "tarun_hi_sales", "tarun_te_narration",
    "vaibhav_hi_social", "vandana_hi_ecomm", "varun_en_ads", "varun_en_suspense", "vijay_ta_narration",
    "vipul_hi_social", "zarina_en_conversation",
]  # fmt: skip

SARVAM_TTS_SPEAKERS_BY_MODEL = {
    SarvamTTSModels.bulbul_v3: SARVAM_TTS_SPEAKERS,
    SarvamTTSModels.bulbul_v4_flash: {
        speaker: speaker.replace("_", " ").title() for speaker in BULBUL_V4_SPEAKERS
    },
}

# https://docs.sarvam.ai/api-reference/text/translate-text
MAYURA_SUPPORTED_LANGUAGES = {
    "bn-IN", "en-IN", "gu-IN", "hi-IN", "kn-IN", "ml-IN", "mr-IN", "od-IN", "pa-IN", "ta-IN", "te-IN",
}  # fmt: skip


def saaras_asr(request: AsrRequest) -> dict:
    language_code = request.get_supported_language() or "unknown"
    if request.speech_translation_target:
        normalised_lang_in_collection(request.speech_translation_target, {"en"})
        mode = "translate"
    else:
        mode = "transcribe"

    if not settings.SARVAM_API_KEY:
        raise UserError("Sarvam AI ASR is not configured: missing SARVAM_API_KEY")

    result = _saaras_batch_asr(
        model_id=request.model_id,
        audio=download_audio(request.audio_url),
        language_code=language_code,
        mode=mode,
        with_timestamps=request.with_timestamps,
    )
    return {
        "text": result["transcript"].strip(),
        "chunks": _sarvam_timestamps_to_chunks(result.get("timestamps")),
    }


def _saaras_batch_asr(
    *,
    model_id: str,
    audio: bytes,
    language_code: str,
    mode: str,
    with_timestamps: bool,
) -> dict:
    headers = {"api-subscription-key": settings.SARVAM_API_KEY}
    filename = "audio.wav"
    job_url = SARVAM_ASR_BASE_URL / "job" / "v1"

    response = requests.post(
        str(job_url),
        headers=headers,
        json={
            "job_parameters": {
                "model": model_id,
                "mode": mode,
                "language_code": language_code,
                "with_timestamps": with_timestamps,
            }
        },
    )
    raise_for_status(response)
    job_id = response.json()["job_id"]

    response = requests.post(
        str(job_url / "upload-files"),
        headers=headers,
        json={"job_id": job_id, "files": [filename]},
    )
    raise_for_status(response)
    upload_url = response.json()["upload_urls"][filename]["file_url"]

    response = requests.put(
        upload_url,
        headers={"Content-Type": "audio/wav", "x-ms-blob-type": "BlockBlob"},
        data=audio,
    )
    raise_for_status(response)

    response = requests.post(
        str(job_url / job_id / "start"),
        headers=headers,
    )
    raise_for_status(response)

    status = _wait_for_sarvam_batch_job(job_id=job_id, headers=headers)
    job_detail = status["job_details"][0]
    if job_detail["state"] != "Success":
        raise UserError(
            job_detail.get("error_message")
            or "Sarvam AI did not produce a transcription."
        )
    output_filename = job_detail["outputs"][0]["file_name"]

    response = requests.post(
        str(job_url / "download-files"),
        headers=headers,
        json={"job_id": job_id, "files": [output_filename]},
    )
    raise_for_status(response)
    download_url = response.json()["download_urls"][output_filename]["file_url"]

    response = requests.get(download_url)
    raise_for_status(response)
    return response.json()


def _wait_for_sarvam_batch_job(*, job_id: str, headers: dict[str, str]) -> dict:
    status_url = str(SARVAM_ASR_BASE_URL / "job" / "v1" / job_id / "status")
    for _ in range(SAARAS_BATCH_MAX_POLLS):
        response = requests.get(status_url, headers=headers)
        raise_for_status(response)
        status = response.json()
        job_state = status["job_state"]
        if job_state in {"Completed", "PartiallyCompleted"}:
            return status
        if job_state == "Failed":
            raise UserError(
                status.get("error_message") or "Sarvam AI transcription failed."
            )
        time.sleep(SAARAS_BATCH_POLL_INTERVAL_SECONDS)

    raise TimeoutError("Sarvam AI batch transcription timed out.")


def _sarvam_timestamps_to_chunks(timestamps: dict | None) -> list[dict]:
    if not timestamps:
        return []
    texts = timestamps.get("chunks") or timestamps.get("words", [])
    return [
        {
            "text": text,
            "timestamp": (start, end),
            "speaker": None,
        }
        for text, start, end in zip(
            texts,
            timestamps.get("start_time_seconds", []),
            timestamps.get("end_time_seconds", []),
        )
    ]


def sarvam_tts(text: str, tts_settings: dict) -> bytes:
    """The speech as a wav."""
    if not settings.SARVAM_API_KEY:
        raise UserError("Sarvam AI TTS is not configured: missing SARVAM_API_KEY")

    if len(text) > BULBUL_MAX_INPUT_CHARS:
        raise UserError(
            f"Bulbul accepts at most {BULBUL_MAX_INPUT_CHARS:,} characters per request."
        )

    model = get_sarvam_tts_model(tts_settings)
    language = normalised_lang_in_collection(
        tts_settings.get("sarvam_tts_language", "en-IN"),
        SARVAM_TTS_LANGUAGES_BY_MODEL[model],
    )
    speaker = tts_settings.get("sarvam_tts_speaker")
    if speaker is not None and speaker not in SARVAM_TTS_SPEAKERS_BY_MODEL[model]:
        raise UserError(f"Unsupported Sarvam speaker: {speaker!r}")

    body = {
        "text": text,
        "target_language_code": language,
        "model": model.value,
        "speech_sample_rate": 24_000,
        "output_audio_codec": "wav",
    }
    if speaker:
        body["speaker"] = speaker
    pace = tts_settings.get("sarvam_tts_pace")
    if pace:
        body["pace"] = pace
    temperature = tts_settings.get("sarvam_tts_temperature")
    if temperature:
        body["temperature"] = temperature

    response = requests.post(
        "https://api.sarvam.ai/text-to-speech",
        headers={"api-subscription-key": settings.SARVAM_API_KEY},
        json=body,
    )
    raise_for_status(response)

    audios = response.json().get("audios") or []
    if not audios:
        raise ValueError("Sarvam AI returned no audio.")
    try:
        audio = base64.b64decode(audios[0], validate=True)
    except (binascii.Error, TypeError) as exc:
        raise ValueError("Sarvam AI returned invalid audio data.") from exc
    if not audio:
        raise ValueError("Sarvam AI returned no audio.")
    return audio


def get_sarvam_tts_model(tts_settings: dict) -> SarvamTTSModels:
    return (
        SarvamTTSModels.get(tts_settings.get("sarvam_tts_model"))
        or DEFAULT_SARVAM_TTS_MODEL
    )


def sarvam_translate(text: str, source_language: str, target_language: str) -> str:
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
    return r.json()["translated_text"]
