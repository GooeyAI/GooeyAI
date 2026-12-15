import base64
import binascii
import json
import time

import aifail
import requests
from pydantic import BaseModel, Field

import gooey_gui as gui
from bots.models import Workflow
from daras_ai.image_input import (
    generate_signed_url,
    upload_file_from_bytes,
)
from daras_ai.text_format import unmarkdown
from daras_ai_v2 import settings
from daras_ai_v2.asr import GHANA_API_AUTH_HEADERS
from daras_ai_v2.base import BasePage
from daras_ai_v2.crypto import safe_preview
from daras_ai_v2.exceptions import UserError, raise_for_status
from daras_ai_v2.gpu_server import call_celery_task_outfile
from daras_ai_v2.language_filters import (
    language_filter_selector,
    normalised_lang_in_collection,
    tts_languages_without_dialects,
)
from daras_ai_v2.loom_video_widget import youtube_video
from daras_ai_v2.openrouter import OPENROUTER_TTS_VOICES, openrouter_tts
from daras_ai_v2.output_filename import get_output_filename
from daras_ai_v2.pydantic_validation import HttpUrlStr
from daras_ai_v2.sunbird import (
    SUNBIRD_TTS_MAX_INPUT_CHARS,
    SUNBIRD_TTS_VOICES,
    sunbird_tts,
)
from daras_ai_v2.text_to_speech_settings_widgets import (
    ELEVEN_LABS_MODELS,
    GEMINI_TTS_VOICES,
    GHANA_NLP_TTS_LANGUAGES,
    INTRON_TTS_ACCENTS,
    INTRON_TTS_GENDERS,
    OLD_ELEVEN_LABS_VOICES,
    SARVAM_TTS_LANGUAGES_BY_MODEL,
    SARVAM_TTS_SPEAKERS_BY_MODEL,
    UBERDUCK_VOICES,
    GeminiTTSModels,
    OpenAI_TTS_Models,
    OpenAI_TTS_Voices,
    OpenRouterTTSModels,
    SarvamTTSModels,
    TextToSpeechProviders,
    azure_tts_voices,
    elevenlabs_load_state,
    text_to_speech_provider_selector,
    text_to_speech_settings,
)
from managed_secrets.models import ManagedSecret
from usage_costs.models import ModelPricing, ModelSku
from workspaces.models import Workspace

BULBUL_MAX_INPUT_CHARS = 2_500
INTRON_TTS_MAX_INPUT_CHARS = 4_096


class TextToSpeechSettings(BaseModel):
    tts_provider: TextToSpeechProviders.api_choices | None = None

    uberduck_voice_name: str | None = None
    uberduck_speaking_rate: float | None = None

    google_voice_name: str | None = None
    google_speaking_rate: float | None = None
    google_pitch: float | None = None

    bark_history_prompt: str | None = None

    elevenlabs_voice_name: str | None = Field(
        None, deprecated=True, description="Use `elevenlabs_voice_id` instead"
    )
    elevenlabs_api_key: str | None = None
    elevenlabs_voice_id: str | None = None
    elevenlabs_model: str | None = None
    elevenlabs_stability: float | None = None
    elevenlabs_similarity_boost: float | None = None
    elevenlabs_style: float | None = Field(0)
    elevenlabs_speaker_boost: bool | None = None

    azure_voice_name: str | None = None

    openai_voice_name: OpenAI_TTS_Voices.api_choices | None = None
    openai_tts_model: OpenAI_TTS_Models.api_choices | None = None
    ghana_nlp_tts_language: GHANA_NLP_TTS_LANGUAGES.api_choices | None = None

    mms_tts_language: str = "eng"

    sarvam_tts_model: SarvamTTSModels.api_choices | None = None
    sarvam_tts_language: str = "en-IN"
    sarvam_tts_speaker: str | None = None
    sarvam_tts_pace: float | None = Field(None, ge=0.5, le=2.0)
    sarvam_tts_temperature: float | None = Field(None, ge=0.01, le=2.0)

    gemini_tts_model: GeminiTTSModels.api_choices | None = None
    gemini_tts_voice: str | None = None
    gemini_tts_language: str | None = None
    gemini_tts_style: str | None = None

    intron_tts_language: str | None = None
    intron_tts_accent: str | None = None
    intron_tts_gender: str | None = None

    sunbird_tts_language: str | None = None
    sunbird_tts_voice: str | None = None

    openrouter_tts_model: OpenRouterTTSModels.api_choices | None = None
    openrouter_tts_voice: str | None = None


class TextToSpeechPage(BasePage):
    title = "Compare AI Voice Generators"
    explore_image = "https://storage.googleapis.com/dara-c1b52.appspot.com/daras_ai/media/3621e11a-88d9-11ee-b549-02420a000167/Compare%20AI%20voice%20generators.png.png"
    workflow = Workflow.TEXT_TO_SPEECH
    slug_versions = [
        "TextToSpeech",
        "tts",
        "text2speech",
        "compare-text-to-speech-engines",
    ]

    class RequestModelBase(BasePage.RequestModel):
        text_prompt: str

    class RequestModel(TextToSpeechSettings, RequestModelBase):
        pass

    class ResponseModel(BaseModel):
        audio_url: HttpUrlStr

    @classmethod
    def get_example_preferred_fields(cls, state: dict) -> list[str]:
        return ["tts_provider"]

    def run_as_api_tab(self):
        elevenlabs_load_state(self)
        super().run_as_api_tab()

    def render_form_v2(self):
        gui.text_area(
            """
            #### Prompt
            Enter text you want to convert to speech
            """,
            key="text_prompt",
        )
        selected_filter_language = language_filter_selector(
            options=tts_languages_without_dialects(),
        )
        text_to_speech_provider_selector(self, language_filter=selected_filter_language)

    def validate_form_v2(self):
        assert gui.session_state.get("text_prompt"), "Text input cannot be empty"
        assert gui.session_state.get("tts_provider"), "Please select a TTS provider"

    def render_settings(self):
        text_to_speech_settings(self, gui.session_state.get("tts_provider"))

    def get_raw_price(self, state: dict):
        """What the run cost us: the characters or GPU time it recorded.
        ElevenLabs keeps its own price; a provider with no published price
        records nothing and keeps the flat price."""
        if self._get_tts_provider(state) == TextToSpeechProviders.ELEVEN_LABS:
            return self._get_elevenlabs_price(state)
        usage = self.get_total_linked_usage_cost_in_credits(default=None)
        if usage is not None:
            return usage
        return super().get_raw_price(state)

    def render_usage_guide(self):
        youtube_video("aD4N-g9qqhc")

    def render_output(self):
        audio_url = gui.session_state.get("audio_url")
        gui.audio(audio_url, show_download_button=True)

    def _get_elevenlabs_price(self, state: dict):
        if state.get("elevenlabs_api_key"):
            return 0
        else:
            text = state.get("text_prompt", "")
            # 0.079 credits / character ~ 4 credits / 10 words
            return len(text) * 0.079

    def _get_tts_provider(self, state: dict):
        return TextToSpeechProviders.get(
            state.get("tts_provider"), default=TextToSpeechProviders.OPEN_AI
        )

    def get_cost_note(self):
        tts_provider = gui.session_state.get("tts_provider")
        if tts_provider == TextToSpeechProviders.ELEVEN_LABS.name:
            if gui.session_state.get("elevenlabs_api_key"):
                return "*No additional credit charge given we'll use your API key*"
            else:
                return "*4 credits per 10 words*"
        tts_provider = self._get_tts_provider(gui.session_state)
        # on our AKS GPUs, billed by GPU time in call_celery_task
        if tts_provider == TextToSpeechProviders.BARK:
            return "Billed by the GPU time of the speech"
        pricing_key = get_tts_pricing_key(tts_provider, gui.session_state)
        pricing = (
            pricing_key
            and ModelPricing.objects.filter(
                model_id=pricing_key[0], sku=pricing_key[1]
            ).first()
        )
        if not pricing:
            return ""
        if pricing.sku == ModelSku.gpu_ms:
            return "Billed by the GPU time of the speech"
        multiplier = self.workflow.get_or_create_metadata().price_multiplier
        credits_per_1k = (
            float(pricing.unit_cost)
            * 1000
            / pricing.unit_quantity
            * settings.ADDON_CREDITS_PER_DOLLAR
            * multiplier
        )
        return (
            f"{credits_per_1k:.3g} credits per 1,000 characters ({pricing.model_name})"
        )

    def run(self, state: dict):
        import modal
        import sentry_sdk

        from usage_costs.cost_utils import record_cost_auto

        text = state["text_prompt"].strip()

        # Parse markdown to plain text
        text = unmarkdown(text)

        provider = self._get_tts_provider(state)
        pricing_key = get_tts_pricing_key(provider, state)
        yield f"Generating audio using {provider.value} ..."
        started_at = time.monotonic()
        match provider:
            case TextToSpeechProviders.BARK:
                state["audio_url"] = call_celery_task_outfile(
                    "bark",
                    pipeline=dict(
                        model_id="bark",
                    ),
                    inputs=dict(
                        prompt=text.split("---"),
                        # history_prompt=history_prompt,
                    ),
                    filename=get_output_filename(".wav", model_label=provider.value),
                    content_type="audio/wav",
                )[0]

            case TextToSpeechProviders.UBERDUCK:
                voicemodel_uuid = (
                    UBERDUCK_VOICES.get(state.get("uberduck_voice_name"))
                    or UBERDUCK_VOICES["Aiden Botha"]
                ).strip()

                pace = (
                    state["uberduck_speaking_rate"]
                    if "uberduck_speaking_rate" in state
                    else 1.0
                )
                response = requests.post(
                    "https://api.uberduck.ai/speak",
                    auth=(settings.UBERDUCK_KEY, settings.UBERDUCK_SECRET),
                    json={
                        "voicemodel_uuid": voicemodel_uuid,
                        "speech": text,
                        "pace": pace,
                    },
                )
                raise_for_status(response)
                file_uuid = json.loads(response.text)["uuid"]
                while True:
                    data = requests.get(
                        f"https://api.uberduck.ai/speak-status?uuid={file_uuid}"
                    )
                    path = json.loads(data.text)["path"]
                    if path:
                        yield "Uploading Audio file..."
                        audio_url = upload_file_from_bytes(
                            get_output_filename(".wav", model_label=provider.value),
                            requests.get(path).content,
                        )
                        state["audio_url"] = audio_url
                        break
                    else:
                        time.sleep(0.1)

            case TextToSpeechProviders.GOOGLE_TTS:
                import emoji
                from google.cloud import texttospeech

                voice_name = (
                    state.get("google_voice_name") or DEFAULT_GOOGLE_VOICE_NAME
                ).strip()
                pitch = state["google_pitch"] if "google_pitch" in state else 0.0
                speaking_rate = (
                    state["google_speaking_rate"]
                    if "google_speaking_rate" in state
                    else 1.0
                )

                # bill the characters Google receives
                text = emoji.replace_emoji(text)
                synthesis_input = texttospeech.SynthesisInput(text=text)

                voice = texttospeech.VoiceSelectionParams()
                voice.language_code = "-".join(voice_name.split("-")[:2])
                voice.name = voice_name  # optional

                # Select the type of audio file you want returned
                audio_config = texttospeech.AudioConfig()
                audio_config.audio_encoding = texttospeech.AudioEncoding.MP3
                # Chirp HD voices don't support SSML input, speaking rate and pitch-audio parameters, and the A-Law audio encoding
                if "chirp" not in voice_name.lower():
                    audio_config.pitch = pitch  # optional
                    audio_config.speaking_rate = speaking_rate  # optional

                # Perform the text-to-speech request on the text input with the selected
                # voice parameters and audio file type
                client = texttospeech.TextToSpeechClient()
                response = client.synthesize_speech(
                    input=synthesis_input, voice=voice, audio_config=audio_config
                )

                yield "Uploading Audio file..."
                state["audio_url"] = upload_file_from_bytes(
                    get_output_filename(".mp3", model_label=provider.value),
                    response.audio_content,
                )

            case TextToSpeechProviders.ELEVEN_LABS:
                xi_api_key, is_custom_key = self._get_elevenlabs_api_key(state)
                if not is_custom_key:
                    self._ensure_can_use_elevenlabs()

                voice_model = self._get_elevenlabs_voice_model(state)
                voice_id = self._get_elevenlabs_voice_id(state)

                stability = state.get("elevenlabs_stability") or 0.5
                similarity_boost = state.get("elevenlabs_similarity_boost") or 0.75
                voice_settings = dict(
                    stability=stability, similarity_boost=similarity_boost
                )
                if voice_model == "eleven_multilingual_v2":
                    voice_settings["style"] = state.get("elevenlabs_style") or 0
                    voice_settings["speaker_boost"] = state.get(
                        "elevenlabs_speaker_boost", True
                    )

                if voice_model == "eleven_v4":
                    # only the dialogue API serves v4, and its voice settings differ
                    url = "https://api.elevenlabs.io/v1/text-to-dialogue"
                    body = {"inputs": [{"text": text, "voice_id": voice_id}]}
                else:
                    url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
                    body = {"text": text, "voice_settings": voice_settings}
                response = requests.post(
                    url,
                    headers={
                        "xi-api-key": xi_api_key,
                        "Accept": "audio/mpeg",
                    },
                    json={"model_id": voice_model, **body},
                )
                if response.status_code == 400 and '"voice_not_found"' in response.text:
                    raise UserError(
                        f"ElevenLabs Voice {voice_id} not found. If you're trying to use a custom voice, please provide your elevenlabs_api_key."
                    )
                raise_for_status(response)

                yield "Uploading Audio file..."
                state["audio_url"] = upload_file_from_bytes(
                    get_output_filename(".mp3", model_label=provider.value),
                    response.content,
                )

            case TextToSpeechProviders.AZURE_TTS:
                try:
                    import azure.cognitiveservices.speech as speechsdk
                except ImportError as e:
                    raise UserError(
                        "Azure TTS is not installed on this server. Install it with `poetry install --extras azure-tts`."
                    ) from e
                import emoji

                voice_name = state.get("azure_voice_name") or DEFAULT_AZURE_VOICE_NAME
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
                speech_synthesizer = speechsdk.SpeechSynthesizer(config)
                # bill the characters Azure receives
                text = emoji.replace_emoji(text)
                result = speech_synthesizer.speak_text(text)
                if result.reason != speechsdk.ResultReason.SynthesizingAudioCompleted:
                    raise ValueError(
                        f"Azure TTS failed: (code: {result.reason}) {result.cancellation_details.error_details}"
                    )
                stream = speechsdk.AudioDataStream(result)
                ret = bytes()
                while True:
                    buf = bytes(16_000)
                    n = stream.read_data(buf)
                    if n <= 0:
                        break
                    ret += buf[:n]
                if not ret:
                    raise ValueError(
                        f"No audio data received from azure TTS (code: {result.reason})"
                    )

                state["audio_url"] = upload_file_from_bytes(
                    get_output_filename(".mp3", model_label=provider.value),
                    ret,
                    "audio/mpeg",
                )

            case TextToSpeechProviders.OPEN_AI:
                from openai import OpenAI

                client = OpenAI()

                model = (
                    OpenAI_TTS_Models.get(state.get("openai_tts_model"))
                    or DEFAULT_OPENAI_TTS_MODEL
                )
                voice = (
                    OpenAI_TTS_Voices.get(state.get("openai_voice_name"))
                    or OpenAI_TTS_Voices.alloy
                )

                response = client.audio.speech.create(
                    model=model.value,
                    voice=voice.voice_id,
                    input=text.strip(),
                )

                state["audio_url"] = upload_file_from_bytes(
                    get_output_filename(".mp3", model_label=provider.value),
                    response.content,
                )
            case TextToSpeechProviders.GHANA_NLP:
                response = requests.post(
                    "https://translation-api.ghananlp.org/tts/v1/tts",
                    headers=GHANA_API_AUTH_HEADERS,
                    json={
                        "text": text,
                        "language": state.get(
                            "ghana_nlp_tts_language",
                            GHANA_NLP_TTS_LANGUAGES.tw.name,
                        ),
                    },
                )
                raise_for_status(response)
                audio_url = upload_file_from_bytes(
                    get_output_filename(".wav", model_label=provider.value),
                    response.content,
                )
                state["audio_url"] = audio_url

            case TextToSpeechProviders.MMS_TTS:
                from daras_ai_v2.tts_supported_languages import (
                    MMS_TTS_SUPPORTED_LANGUAGES,
                )
                from modal_functions.mms_tts import app as modal_app

                language = state.get("mms_tts_language", "eng")
                if language not in MMS_TTS_SUPPORTED_LANGUAGES:
                    raise UserError(f"Unsupported language: {language}")

                run_mms_tts = modal.Function.from_name(modal_app.name, "run_mms_tts")
                with (
                    modal.enable_output(),
                    generate_signed_url(
                        get_output_filename(".wav", model_label=provider.value),
                        "audio/wav",
                    ) as (
                        upload_url,
                        public_url,
                    ),
                ):
                    run_mms_tts.remote(
                        language=language, text=text, upload_url=upload_url
                    )
                state["audio_url"] = public_url

            case TextToSpeechProviders.SARVAM:
                if not settings.SARVAM_API_KEY:
                    raise UserError(
                        "Sarvam AI TTS is not configured: missing SARVAM_API_KEY"
                    )

                if len(text) > BULBUL_MAX_INPUT_CHARS:
                    raise UserError(
                        f"Bulbul accepts at most {BULBUL_MAX_INPUT_CHARS:,} "
                        "characters per request."
                    )

                model = (
                    SarvamTTSModels.get(state.get("sarvam_tts_model"))
                    or DEFAULT_SARVAM_TTS_MODEL
                )
                language = normalised_lang_in_collection(
                    state.get("sarvam_tts_language", "en-IN"),
                    SARVAM_TTS_LANGUAGES_BY_MODEL[model],
                )
                speaker = state.get("sarvam_tts_speaker")
                if (
                    speaker is not None
                    and speaker not in SARVAM_TTS_SPEAKERS_BY_MODEL[model]
                ):
                    raise UserError(f"Unsupported Sarvam speaker: {speaker!r}")

                sarvam_request = {
                    "text": text,
                    "target_language_code": language,
                    "model": model.value,
                    "speech_sample_rate": 24_000,
                    "output_audio_codec": "wav",
                }
                if speaker:
                    sarvam_request["speaker"] = speaker
                pace = state.get("sarvam_tts_pace")
                if pace:
                    sarvam_request["pace"] = pace
                temperature = state.get("sarvam_tts_temperature")
                if temperature:
                    sarvam_request["temperature"] = temperature

                response = requests.post(
                    "https://api.sarvam.ai/text-to-speech",
                    headers={"api-subscription-key": settings.SARVAM_API_KEY},
                    json=sarvam_request,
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

                state["audio_url"] = upload_file_from_bytes(
                    get_output_filename(".wav", model_label=provider.value),
                    audio,
                    "audio/wav",
                )

            case TextToSpeechProviders.GEMINI_TTS:
                from daras_ai_v2.asr import get_google_auth_session

                model = (
                    GeminiTTSModels.get(state.get("gemini_tts_model"))
                    or DEFAULT_GEMINI_TTS_MODEL
                )
                voice = state.get("gemini_tts_voice") or "Kore"
                if voice not in GEMINI_TTS_VOICES:
                    raise UserError(f"Unsupported Gemini voice: {voice!r}")

                part = {"text": text}
                style = (state.get("gemini_tts_style") or "").strip()
                if style:
                    part["speech_metadata"] = {"style": style}

                speech_config = {"voice_config": {"voice": voice}}
                language = state.get("gemini_tts_language")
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
                audio = base64.b64decode(parts[0]["inlineData"]["data"])

                yield "Uploading Audio file..."
                state["audio_url"] = upload_file_from_bytes(
                    get_output_filename(".wav", model_label=provider.value),
                    audio,
                    "audio/wav",
                )

            case TextToSpeechProviders.INTRON:
                if not settings.INTRON_API_KEY:
                    raise UserError(
                        "Intron TTS is not configured: missing INTRON_API_KEY"
                    )

                if len(text) > INTRON_TTS_MAX_INPUT_CHARS:
                    raise UserError(
                        f"Sahara v2.5 accepts at most {INTRON_TTS_MAX_INPUT_CHARS:,} "
                        "characters per request."
                    )

                language = state.get("intron_tts_language") or "en"
                accents = INTRON_TTS_ACCENTS.get(language)
                if not accents:
                    raise UserError(f"Unsupported Intron language: {language!r}")
                accent = state.get("intron_tts_accent") or accents[0]
                if accent not in accents:
                    raise UserError(
                        f"Unsupported Intron accent {accent!r} for language {language!r}"
                    )
                gender = state.get("intron_tts_gender") or "female"
                if gender not in INTRON_TTS_GENDERS:
                    raise UserError(f"Unsupported Intron voice gender: {gender!r}")

                audio_path = intron_tts(
                    text=text, language=language, accent=accent, gender=gender
                )
                audio_r = requests.get(audio_path)
                raise_for_status(audio_r)

                yield "Uploading Audio file..."
                state["audio_url"] = upload_file_from_bytes(
                    get_output_filename(".wav", model_label=provider.value),
                    audio_r.content,
                    "audio/wav",
                )

            case TextToSpeechProviders.SUNBIRD:
                if len(text) > SUNBIRD_TTS_MAX_INPUT_CHARS:
                    raise UserError(
                        f"Sunflower TTS accepts at most {SUNBIRD_TTS_MAX_INPUT_CHARS:,} "
                        "characters per request."
                    )

                language = normalised_lang_in_collection(
                    state.get("sunbird_tts_language") or "eng", SUNBIRD_TTS_VOICES
                )
                voices = SUNBIRD_TTS_VOICES[language]
                voice = state.get("sunbird_tts_voice") or voices[0]
                if voice not in voices:
                    raise UserError(
                        f"Unsupported Sunbird voice {voice!r} for language {language!r}"
                    )

                audio = sunbird_tts(text=text, language=language, voice=voice)
                state["audio_url"] = upload_file_from_bytes(
                    get_output_filename(".wav", model_label=provider.value),
                    audio,
                    "audio/wav",
                )

            case TextToSpeechProviders.OPENROUTER:
                # every model we offer through OpenRouter is from ElevenLabs
                self._ensure_can_use_elevenlabs()

                model = (
                    OpenRouterTTSModels.get(state.get("openrouter_tts_model"))
                    or DEFAULT_OPENROUTER_TTS_MODEL
                )
                voice = state.get("openrouter_tts_voice") or "george"
                if voice not in OPENROUTER_TTS_VOICES:
                    raise UserError(f"Unsupported OpenRouter voice: {voice!r}")

                audio = openrouter_tts(model_id=model.value, text=text, voice=voice)
                state["audio_url"] = upload_file_from_bytes(
                    get_output_filename(".mp3", model_label=provider.value),
                    audio,
                    "audio/mpeg",
                )

        # bill by what the provider charges us: GPU time on Modal, characters
        # for an API. call_celery_task bills the GPU time of our AKS queues.
        if not pricing_key:
            return
        model_id, sku = pricing_key
        if sku == ModelSku.gpu_ms:
            quantity = int((time.monotonic() - started_at) * 1000)
        else:
            quantity = len(text)
        if not record_cost_auto(model_id, sku, quantity):
            # the run keeps the flat price
            sentry_sdk.capture_message(
                f"No pricing for TTS provider {provider.name}: "
                f"model_id={model_id}, sku={sku.label}",
                level="warning",
            )

    def _ensure_can_use_elevenlabs(self):
        if self.is_current_user_paying() or self.is_current_user_admin():
            return
        raise UserError(
            """
            Please purchase Gooey.AI credits to use ElevenLabs voices <a href="/account">here</a>.
            """
        )

    def _get_elevenlabs_voice_model(self, state: dict[str, str]):
        default_voice_model = next(iter(ELEVEN_LABS_MODELS))
        voice_model = state.get("elevenlabs_model", default_voice_model)
        assert voice_model in ELEVEN_LABS_MODELS, f"Invalid model: {voice_model}"
        return voice_model

    def _get_elevenlabs_voice_id(self, state: dict[str, str]) -> str:
        if voice_id := state.get("elevenlabs_voice_id"):
            return voice_id

        # default to first in the mapping
        default_voice_name = next(iter(OLD_ELEVEN_LABS_VOICES))
        voice_name = state.get("elevenlabs_voice_name", default_voice_name)
        assert voice_name in OLD_ELEVEN_LABS_VOICES, f"Invalid voice_name: {voice_name}"
        return OLD_ELEVEN_LABS_VOICES[voice_name]  # voice_name -> voice_id

    def _get_elevenlabs_api_key(self, state: dict[str, str]) -> tuple[str, bool]:
        """
        Returns the 11labs API key and whether it is a user-provided key or the default key
        """
        api_key_or_name = state.get("elevenlabs_api_key")
        if api_key_or_name:
            try:
                managed_secret = ManagedSecret.objects.get(
                    workspace=self.current_workspace, name=api_key_or_name
                )
            except (Workspace.DoesNotExist, ManagedSecret.DoesNotExist):
                if "..." in api_key_or_name or api_key_or_name == "****":
                    raise UserError(
                        "Please provide your ElevenLabs API key again. Only a masked preview was saved."
                    )
                preview = safe_preview(api_key_or_name)
                state["elevenlabs_api_key"] = preview
                gui.session_state["elevenlabs_api_key"] = preview
                return api_key_or_name, True
            else:
                managed_secret.load_value()
                return managed_secret.value, True
        return settings.ELEVEN_LABS_API_KEY, False

    def related_workflows(self) -> list:
        from recipes.CompareText2Img import CompareText2ImgPage
        from recipes.DeforumSD import DeforumSDPage
        from recipes.LipsyncTTS import LipsyncTTSPage
        from recipes.VideoBots import VideoBotsPage

        return [
            VideoBotsPage,
            LipsyncTTSPage,
            DeforumSDPage,
            CompareText2ImgPage,
        ]

    def render_run_preview_output(self, state: dict):
        col1, col2 = gui.columns(2)
        with col1:
            text = state.get("text_prompt")
            if text:
                gui.write(text)
        with col2:
            audio_url = state.get("audio_url")
            if audio_url:
                gui.audio(audio_url)


def intron_tts(*, text: str, language: str, accent: str, gender: str) -> str:
    response = _generate_intron_tts(
        json={
            "text": text,
            "voice_language": language,
            "voice_accent": accent,
            "voice_gender": gender,
        }
    )
    data = response.json().get("data") or {}
    if data.get("audio_path"):
        return data["audio_path"]

    # the generate request times out with a 503 after 120s, poll the status endpoint with the returned text_id
    text_id = data.get("text_id")
    if not text_id:
        raise ValueError("Intron TTS returned no audio.")
    deadline = time.monotonic() + (15 * 60)
    while time.monotonic() < deadline:
        response = requests.get(
            f"https://infer.voice.intron.io/tts/v1/status/{text_id}",
            headers={"Authorization": f"Bearer {settings.INTRON_API_KEY}"},
        )
        raise_for_status(response)
        status_data = response.json().get("data") or {}
        match status_data.get("processing_status"):
            case "TTS_TEXT_AUDIO_GENERATED":
                return status_data["audio_path"]
            case "TTS_TEXT_AUDIO_PROCESSING_FAILED":
                raise ValueError("Intron TTS failed to generate audio.")
        time.sleep(1)

    raise TimeoutError("Intron TTS timed out while waiting for the audio to generate.")


@aifail.retry_if(aifail.http_should_retry)
def _generate_intron_tts(*, json: dict) -> requests.Response:
    response = requests.post(
        "https://infer.voice.intron.io/tts/v1/generate",
        headers={"Authorization": f"Bearer {settings.INTRON_API_KEY}"},
        json=json,
    )
    # a 503 carrying a text_id means generation is still in progress, don't retry it
    if response.status_code == 503 and '"text_id"' in response.text:
        return response
    raise_for_status(response)
    return response


def get_tts_pricing_key(
    provider: TextToSpeechProviders, state: dict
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
            model = (
                OpenAI_TTS_Models.get(state.get("openai_tts_model"))
                or DEFAULT_OPENAI_TTS_MODEL
            )
            model_id = model.value
        case TextToSpeechProviders.GOOGLE_TTS:
            voice_name = (
                state.get("google_voice_name") or DEFAULT_GOOGLE_VOICE_NAME
            ).lower()
            model_id = None
            for voice_type, voice_model_id in GOOGLE_VOICE_TYPE_MODEL_IDS.items():
                if voice_type in voice_name:
                    model_id = voice_model_id
                    break
        case TextToSpeechProviders.AZURE_TTS:
            # e.g. en-US-Ava:DragonHDLatestNeural
            voice_name = state.get("azure_voice_name") or DEFAULT_AZURE_VOICE_NAME
            if "HD" in voice_name:
                model_id = "neural-hd"
            else:
                model_id = "neural"
        case TextToSpeechProviders.GEMINI_TTS:
            model = (
                GeminiTTSModels.get(state.get("gemini_tts_model"))
                or DEFAULT_GEMINI_TTS_MODEL
            )
            model_id = model.value
        case TextToSpeechProviders.SARVAM:
            model = (
                SarvamTTSModels.get(state.get("sarvam_tts_model"))
                or DEFAULT_SARVAM_TTS_MODEL
            )
            model_id = model.value
        case TextToSpeechProviders.OPENROUTER:
            model = (
                OpenRouterTTSModels.get(state.get("openrouter_tts_model"))
                or DEFAULT_OPENROUTER_TTS_MODEL
            )
            model_id = model.value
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

# the defaults of the run's settings; get_tts_pricing_key prices the same ones
DEFAULT_OPENAI_TTS_MODEL = OpenAI_TTS_Models.tts_1
DEFAULT_GEMINI_TTS_MODEL = GeminiTTSModels.gemini_3_8_flash_tts
DEFAULT_SARVAM_TTS_MODEL = SarvamTTSModels.bulbul_v3
DEFAULT_OPENROUTER_TTS_MODEL = OpenRouterTTSModels.eleven_v4
DEFAULT_GOOGLE_VOICE_NAME = "en-US-Neural2-F"
DEFAULT_AZURE_VOICE_NAME = "en-US"
