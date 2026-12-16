from pydantic import BaseModel, Field

import gooey_gui as gui
from bots.models import Workflow
from daras_ai.text_format import unmarkdown
from daras_ai_v2 import settings
from daras_ai_v2.base import BasePage
from daras_ai_v2.exceptions import UserError
from daras_ai_v2.language_filters import (
    language_filter_selector,
    tts_languages_without_dialects,
)
from daras_ai_v2.loom_video_widget import youtube_video
from daras_ai_v2.pydantic_validation import HttpUrlStr
from daras_ai_v2.speech.ghana_nlp import GHANA_NLP_TTS_LANGUAGES
from daras_ai_v2.speech.google import GeminiTTSModels
from daras_ai_v2.speech.openai import OpenAI_TTS_Models, OpenAI_TTS_Voices
from daras_ai_v2.speech.openrouter import OpenRouterTTSModels
from daras_ai_v2.speech.sarvam import SarvamTTSModels
from daras_ai_v2.speech.tts import TextToSpeechProviders, get_tts_pricing_key, run_tts
from daras_ai_v2.speech.widgets import (
    elevenlabs_load_state,
    text_to_speech_provider_selector,
    text_to_speech_settings,
)
from managed_secrets.models import ManagedSecret
from usage_costs.models import ModelPricing, ModelSku
from workspaces.models import Workspace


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

    _used_custom_elevenlabs_key = False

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
        if self._used_custom_elevenlabs_key or state.get("elevenlabs_api_key"):
            return 0
        else:
            text = state.get("text_prompt", "")
            # 0.079 credits / character ~ 4 credits / 10 words
            return len(text) * 0.079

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
        text = unmarkdown(state["text_prompt"].strip())
        provider = self._get_tts_provider(state)
        yield f"Generating audio using {provider.value} ..."
        tts_settings = state
        if provider == TextToSpeechProviders.ELEVEN_LABS:
            api_key, is_custom_key = self._get_elevenlabs_api_key(state)
            if not is_custom_key:
                self._ensure_can_use_elevenlabs()
            tts_settings = {**state, "elevenlabs_api_key": api_key}
        elif provider == TextToSpeechProviders.OPENROUTER:
            self._ensure_can_use_elevenlabs()

        state["audio_url"] = yield from run_tts(text, provider, tts_settings)

    def _get_tts_provider(self, state: dict):
        return TextToSpeechProviders.get(
            state.get("tts_provider"), default=TextToSpeechProviders.OPEN_AI
        )

    def _ensure_can_use_elevenlabs(self):
        if self.is_current_user_paying() or self.is_current_user_admin():
            return
        raise UserError(
            """
            Please purchase Gooey.AI credits to use ElevenLabs voices <a href="/account">here</a>.
            """
        )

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
                # avoid saving raw api keys, but remember not to bill for them
                self._used_custom_elevenlabs_key = True
                state.pop("elevenlabs_api_key", None)
                gui.session_state.pop("elevenlabs_api_key", None)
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
