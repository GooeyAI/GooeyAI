import typing

from django.contrib.postgres.aggregates import BoolOr
from django.db.models import Q, Sum
from jinja2.lexer import whitespace_re
from pydantic import BaseModel, Field

import gooey_gui as gui
from bots.models import PublishedRun, SavedRun, Workflow
from daras_ai_v2 import settings
from daras_ai_v2.asr import (
    AKS_ASR_MODELS,
    AsrModels,
    AsrOutputFormat,
    AsrOutputJson,
    TranslationModels,
    asr_language_selector,
    asr_model_ids,
    asr_model_selector,
    forced_asr_languages,
    get_asr_pricing_key,
    run_asr,
    run_translate,
    translation_language_selector,
    translation_model_selector,
)
from daras_ai_v2.base import BasePage
from daras_ai_v2.doc_search_settings_widgets import (
    SUPPORTED_SPREADSHEET_TYPES,
    bulk_documents_uploader,
)
from daras_ai_v2.enum_selector_widget import enum_selector
from daras_ai_v2.field_render import field_title, field_title_desc
from daras_ai_v2.functional import map_parallel
from daras_ai_v2.gpu_server import build_queue_name
from daras_ai_v2.language_filters import (
    asr_languages_without_dialects,
    language_filter_selector,
)
from daras_ai_v2.pydantic_validation import HttpUrlStr
from daras_ai_v2.text_output_widget import text_outputs
from recipes.DocSearch import render_documents
from recipes.Translation import TranslationOptions
from usage_costs.models import ModelPricing, ModelSku


class AsrPage(BasePage):
    title = "Speech Recognition & Translation"
    explore_image = "https://storage.googleapis.com/dara-c1b52.appspot.com/daras_ai/media/5fb7e5f6-88d9-11ee-aa86-02420a000165/Speech.png.png"
    workflow = Workflow.ASR
    slug_versions = ["asr", "speech"]

    sane_defaults = dict(output_format=AsrOutputFormat.text.name)

    class RequestModelBase(BasePage.RequestModel):
        documents: list[HttpUrlStr]
        selected_model: typing.Literal[tuple(e.name for e in AsrModels)] | None = Field(
            None,
            title="Speech-to-Text Provider",
            description="Choose a model to transcribe incoming audio messages to text.",
        )
        language: str | None = None

        input_prompt: str | None = Field(
            None,
            title="👩‍💻 ASR Prompt",
            description="Optional prompt that the model can use as context to better understand the speech and maintain a consistent writing style.",
        )

        translation_model: (
            typing.Literal[tuple(e.name for e in TranslationModels)] | None
        ) = None

        output_format: typing.Literal[tuple(e.name for e in AsrOutputFormat)] | None = (
            None
        )

        google_translate_target: str | None = Field(
            None,
            deprecated=True,
            description="use `translation_model` & `translation_target` instead.",
        )

    class RequestModel(TranslationOptions, RequestModelBase):
        pass

    class ResponseModel(BaseModel):
        raw_output_text: list[str] | None = None
        output_text: list[str | AsrOutputJson]

    def current_sr_to_session_state(self) -> dict:
        state = super().current_sr_to_session_state()
        google_translate_target = state.pop("google_translate_target", None)
        translation_model = state.get("translation_model")
        if google_translate_target and not translation_model:
            state["translation_model"] = TranslationModels.google.name
            state["translation_target"] = google_translate_target
        return state

    @classmethod
    def get_example_preferred_fields(cls, state: dict) -> list[str]:
        return [
            "selected_model",
            "language",
            "translation_model",
            "translation_target",
        ]

    @classmethod
    def get_run_title(cls, sr: SavedRun, pr: PublishedRun | None) -> str:
        import langcodes

        if pr and pr.title and not pr.is_root():
            return pr.title

        try:
            lang = langcodes.Language.get(sr.state["language"] or "").display_name()
        except (KeyError, langcodes.LanguageTagError):
            lang = None
        model = AsrModels.get(sr.state.get("selected_model"))
        lang_or_model = lang or (model and model.value)

        return " ".join(filter(None, [lang_or_model, cls.get_recipe_title()]))

    def related_workflows(self) -> list:
        from recipes.CompareLLM import CompareLLMPage
        from recipes.LipsyncTTS import LipsyncTTSPage
        from recipes.TextToSpeech import TextToSpeechPage
        from recipes.VideoBots import VideoBotsPage

        return [
            VideoBotsPage,
            LipsyncTTSPage,
            TextToSpeechPage,
            CompareLLMPage,
        ]

    def render_form_v2(self):
        bulk_documents_uploader(
            "###### 🎙️ Audio Files",
            accept=("audio/*", "video/*", "application/octet-stream"),
        )

        self.render_speech_and_translation_inputs(asr_model_key="selected_model")

    @classmethod
    def render_speech_and_translation_inputs(cls, *, asr_model_key: str):
        selected_filter_language = language_filter_selector(
            options=asr_languages_without_dialects(),
        )

        col1, col2 = gui.columns(2)
        with col1:
            asr_model = asr_model_selector(
                label=f"###### {field_title(cls.RequestModel, 'selected_model')}",
                key=asr_model_key,
                language_filter=selected_filter_language,
            )
        with col2:
            asr_language_selector(asr_model, language_filter=selected_filter_language)

        if asr_model.supports_input_prompt():
            gui.text_area(
                f"###### {field_title_desc(cls.RequestModel, 'input_prompt')}",
                key="input_prompt",
                value="Transcribe the recording as accurately as possible.",
                height=300,
            )

        if not gui.checkbox(
            "🔠 **Translate**",
            value=bool(gui.session_state.get("translation_model")),
        ):
            gui.session_state["translation_model"] = None
        else:
            gui.caption("Choose a model and language to translate recognized audio")
            col1, col2 = gui.columns(2)
            with col1:
                translation_model = translation_model_selector(
                    allow_none=False,
                    language_filter=selected_filter_language,
                    asr_model=asr_model,
                )
            with col2:
                translation_language_selector(
                    model=translation_model,
                    label=f"###### {field_title_desc(cls.RequestModel, 'translation_target')}",
                    key="translation_target",
                )

    def render_settings(self):
        self.render_translation_advanced_settings()

        enum_selector(
            AsrOutputFormat, label="###### Output Format", key="output_format"
        )

    @classmethod
    def render_translation_advanced_settings(cls):
        asr_model = AsrModels.get(gui.session_state.get("selected_model"))
        translation_model = TranslationModels.get(
            gui.session_state.get("translation_model")
        )
        if not translation_model:
            return

        # dont run translation if already translated using speech translation model
        if not (asr_model and asr_model.name == translation_model.name):
            selected_filter_language = gui.session_state.get("language_filter")
            translation_language_selector(
                model=translation_model,
                label=f"###### {field_title_desc(cls.RequestModel, 'translation_source')}",
                key="translation_source",
                allow_none=True,
                language_filter=selected_filter_language,
            )
        if translation_model.supports_glossary:
            gui.file_uploader(
                label=f"###### {field_title_desc(cls.RequestModel, 'glossary_document')}",
                key="glossary_document",
                accept=SUPPORTED_SPREADSHEET_TYPES,
            )

    def validate_form_v2(self):
        assert gui.session_state.get("documents"), (
            "Please provide at least 1 Audio File"
        )

    def render_output(self):
        text_outputs("**Transcription**", key="output_text", height=300)

    def render_run_preview_output(self, state: dict):
        render_documents(state)
        text_outputs("**Transcription**", value=state.get("output_text"))

    def render_steps(self):
        if gui.session_state.get("translation_model"):
            col1, col2 = gui.columns(2)
            with col1:
                text_outputs("**Transcription**", key="raw_output_text")
            with col2:
                text_outputs("**Translation**", key="output_text")
        else:
            text_outputs("**Transcription**", key="output_text")

    def run(self, state: dict):
        # Parse Request
        request: AsrPage.RequestModel = self.RequestModel.model_validate(state)

        selected_model = AsrModels[request.selected_model]
        translation_model = TranslationModels.get(request.translation_model)

        should_translate = translation_model and request.translation_target
        use_asr_speech_translation = (
            should_translate
            and translation_model.is_asr_model
            and selected_model.name == translation_model.name
        )

        yield f"Running {selected_model.value}..."
        asr_output = map_parallel(
            lambda audio: run_asr(
                audio_url=audio,
                selected_model=request.selected_model,
                language=request.language,
                output_format=request.output_format,
                speech_translation_target=(
                    request.translation_target if use_asr_speech_translation else None
                ),
                input_prompt=request.input_prompt,
            ),
            request.documents,
            max_workers=4,
        )

        if should_translate and not use_asr_speech_translation:
            # Save the raw ASR text for details view
            state["raw_output_text"] = asr_output
            # Run Translation
            yield f"Translating to {request.translation_target} using {translation_model.label}..."
            state["output_text"] = run_translate(
                asr_output,
                target_language=request.translation_target,
                source_language=forced_asr_languages.get(
                    selected_model, request.translation_source or request.language
                ),
                glossary_url=request.glossary_document,
                model=request.translation_model,
            )
        else:
            state["output_text"] = asr_output

    def get_cost_note(self) -> str | None:
        model = AsrModels.get(gui.session_state.get("selected_model"))
        if model in AKS_ASR_MODELS:
            pricing = ModelPricing.objects.filter(
                model_id=build_queue_name("gooey-gpu", asr_model_ids[model]),
                sku=ModelSku.gpu_ms,
            ).first()
            if not pricing:
                return "Billed by GPU time" + self._get_translation_note()
        elif model and (pricing_key := get_asr_pricing_key(model)):
            model_id, sku = pricing_key
            pricing = ModelPricing.objects.filter(model_id=model_id, sku=sku).first()
        else:
            pricing = None
        if not pricing:
            # the price per word includes the translation
            return f"1 credit for {1 / CREDITS_PER_WORD:g} words ≈ {CREDITS_PER_WORD:g} per word"
        if pricing.sku == ModelSku.gpu_ms:
            units = 60_000
            label = "GPU time"
        else:
            units = 60
            label = "audio"
        multiplier = self.workflow.get_or_create_metadata().price_multiplier
        scale = units * settings.ADDON_CREDITS_PER_DOLLAR * multiplier
        rate = float(pricing.unit_cost) * scale / pricing.unit_quantity
        return (
            f"{rate:.3g} credits per minute of {label} ({pricing.model_name})"
            + self._get_translation_note()
        )

    def get_raw_price(self, state: dict):
        """What the run cost us: the audio minutes or GPU time it recorded, and
        its translation. An ASR model with no published price records nothing and
        is billed by the output's words, which includes the translation."""
        usage = self.current_sr.usage_costs.aggregate(
            total=Sum("dollar_amount"),
            asr_recorded=BoolOr(
                Q(pricing__sku__in=[ModelSku.audio_seconds, ModelSku.gpu_ms])
            ),
        )
        if usage["asr_recorded"] and usage["total"]:
            return usage["total"] * settings.ADDON_CREDITS_PER_DOLLAR
        else:
            texts = state.get("output_text", [])
            total_words = sum(len(whitespace_re.split(str(out))) for out in texts)
            return CREDITS_PER_WORD * total_words

    def _get_translation_note(self) -> str:
        model = TranslationModels.get(gui.session_state.get("translation_model"))
        if not model or model.is_asr_model:
            return ""
        pricing = ModelPricing.objects.filter(
            model_id=model.model_id, sku=ModelSku.characters
        ).first()
        if not pricing:
            return ""
        multiplier = self.workflow.get_or_create_metadata().price_multiplier
        credits_per_1k = (
            float(pricing.unit_cost)
            * 1000
            / pricing.unit_quantity
            * settings.ADDON_CREDITS_PER_DOLLAR
            * multiplier
        )
        return f" + {credits_per_1k:.3g} credits per 1,000 characters ({pricing.model_name})"


# the price of a model with no published price
CREDITS_PER_WORD = 0.04
