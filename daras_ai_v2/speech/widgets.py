from __future__ import annotations

import typing

import gooey_gui as gui
import requests

from daras_ai_v2 import icons, settings
from daras_ai_v2.enum_selector_widget import enum_selector
from daras_ai_v2.exceptions import UserError, raise_for_status
from daras_ai_v2.language_filters import (
    filter_languages,
    filter_models_by_language,
    lang_format_func,
    normalised_lang_in_collection,
    sort_language_options,
)
from daras_ai_v2.redis_cache import redis_cache_decorator
from daras_ai_v2.speech.asr import AsrModels, asr_supported_languages
from daras_ai_v2.speech.azure import azure_tts_voices
from daras_ai_v2.speech.elevenlabs import (
    ELEVEN_LABS_MODELS,
    ELEVEN_LABS_TTS_SUPPORTED_LANGUAGES,
    OLD_ELEVEN_LABS_VOICES,
)
from daras_ai_v2.speech.ghana_nlp import GHANA_NLP_TTS_LANGUAGES
from daras_ai_v2.speech.google import (
    GEMINI_TTS_SUPPORTED_LANGUAGES,
    GEMINI_TTS_VOICES,
    GeminiTTSModels,
    google_tts_voices,
)
from daras_ai_v2.speech.intron import (
    INTRON_TTS_ACCENTS,
    INTRON_TTS_GENDERS,
    INTRON_TTS_LANGUAGES,
)
from daras_ai_v2.speech.openai import OpenAI_TTS_Models, OpenAI_TTS_Voices
from daras_ai_v2.speech.openrouter import OPENROUTER_TTS_VOICES, OpenRouterTTSModels
from daras_ai_v2.speech.sarvam import (
    SARVAM_TTS_LANGUAGES_BY_MODEL,
    SARVAM_TTS_SPEAKERS_BY_MODEL,
    SarvamTTSModels,
)
from daras_ai_v2.speech.self_hosted import (
    BARK_TTS_SUPPORTED_LANGUAGES,
    MMS_TTS_SUPPORTED_LANGUAGES,
)
from daras_ai_v2.speech.sunbird import SUNBIRD_TTS_VOICES
from daras_ai_v2.speech.translation import TranslationModels
from daras_ai_v2.speech.tts import (
    TextToSpeechProviders,
    tts_supported_languages_by_provider,
)
from daras_ai_v2.speech.uberduck import UBERDUCK_VOICES
from managed_secrets.models import ManagedSecret
from managed_secrets.widgets import edit_secret_button_with_dialog
from workspaces.models import Workspace

if typing.TYPE_CHECKING:
    from daras_ai_v2.base import BasePage

BARK_ALLOWED_PROMPTS = {
    None: "———",
    "announcer": "Announcer",
} | {
    f"{code}_speaker_{n}": f"Speaker {n} ({lang})"
    for lang, code in BARK_TTS_SUPPORTED_LANGUAGES
    for n in range(10)
}


def asr_model_selector(
    key: str = "asr_model",
    *,
    language_filter: str = "",
    label: str = "###### Speech Recognition Model",
    use_selectbox: bool = True,
    **kwargs,
) -> AsrModels | None:
    if language_filter:
        supported_models = [
            model
            for model in filter_models_by_language(
                language_filter, asr_supported_languages
            )
            if model not in AsrModels._deprecated()
        ]
    else:
        supported_models = AsrModels
    model = enum_selector(
        supported_models,
        label=label,
        key=key,
        use_selectbox=use_selectbox,
        **kwargs,
    )
    if model:
        return AsrModels[model]
    else:
        return None


def asr_language_selector(
    selected_model: AsrModels,
    label: str = "###### Spoken Language",
    key: str = "language",
    *,
    language_filter: str = "",
    sort_by: str | None = None,
):
    # don't show language selector for models with forced language
    forced_lang = selected_model and selected_model.value.forced_language
    if forced_lang:
        gui.session_state[key] = forced_lang
        return forced_lang

    allow_none = (
        selected_model and selected_model.supports_auto_detect() and not language_filter
    )

    options = list(asr_supported_languages.get(selected_model, []))
    if language_filter:
        # filter the languages to show dialects only from selected languages
        options = filter_languages(language_filter, options)
    else:
        sort_language_options(options, sort_by)

    # handle non-canonical language codes
    old_lang = gui.session_state.get(key)
    if old_lang:
        try:
            gui.session_state[key] = normalised_lang_in_collection(old_lang, options)
        except UserError:
            gui.session_state[key] = None

    return gui.selectbox(
        label=label,
        key=key,
        format_func=lang_format_func,
        options=options,
        allow_none=allow_none,
    )


def translation_model_selector(
    key: str = "translation_model",
    allow_none: bool = True,
    *,
    language_filter: str = "",
    asr_model: AsrModels | None = None,
) -> TranslationModels | None:
    from daras_ai_v2.enum_selector_widget import enum_selector

    if language_filter:
        supported_models = filter_models_by_language(
            language_filter, TranslationModels.target_languages_by_model()
        )
    else:
        supported_models = [
            model for model in TranslationModels if not model.is_asr_model
        ]

    # insert in-built model if available
    in_built_option = TranslationModels.get(asr_model.name) if asr_model else None
    if in_built_option and in_built_option not in supported_models:
        supported_models.append(in_built_option)

    # @TODO set state to inbuilt model if some other value is set
    # prev_model = gui.session_state.get(key)
    # if in_built_option and prev_model != in_built_option:
    #     gui.session_state[key] = in_built_option

    if not supported_models:
        gui.session_state[key] = None
        gui.error("No translation model available for the selected language.", icon="⚠️")
        return

    # Select the model using enum_selector
    model = enum_selector(
        supported_models,
        "###### Translation Model",
        allow_none=allow_none,
        use_selectbox=True,
        key=key,
    )
    if model:
        return TranslationModels[model]
    else:
        return None


def translation_language_selector(
    *,
    model: TranslationModels | None,
    label: str,
    key: str,
    language_filter: str = "",
    sort_by: str | None = None,
    **kwargs,
) -> str | None:
    if not model:
        gui.session_state[key] = None
        return

    allow_none = (
        kwargs.pop("allow_none", None)
        and model.supports_auto_detect
        and not language_filter
    )

    options = list(model.supported_target_languages())
    if language_filter:
        options = filter_languages(language_filter, options)
    else:
        sort_language_options(options, sort_by)

    return gui.selectbox(
        label=label,
        key=key,
        format_func=lang_format_func,
        options=options,
        allow_none=allow_none,
        **kwargs,
    )


def text_to_speech_provider_selector(page, *, language_filter: str | None = None):
    tts_provider_options = TextToSpeechProviders
    if language_filter:
        tts_provider_options = filter_models_by_language(
            language_filter, tts_supported_languages_by_provider()
        )
        if not tts_provider_options:
            gui.session_state["tts_provider"] = None
            gui.error("No TTS provider available for the selected language.", icon="⚠️")
            return None

    col1, col2 = gui.columns(2)
    with col1:
        tts_provider = enum_selector(
            tts_provider_options,
            "###### Text-to-Speech Provider",
            key="tts_provider",
            use_selectbox=True,
        )
    with col2:
        match tts_provider:
            case TextToSpeechProviders.BARK.name:
                bark_selector(language_filter=language_filter)
            case TextToSpeechProviders.GOOGLE_TTS.name:
                google_tts_selector(language_filter=language_filter)
            case TextToSpeechProviders.UBERDUCK.name:
                uberduck_selector()
            case TextToSpeechProviders.ELEVEN_LABS.name:
                elevenlabs_selector(page)
            case TextToSpeechProviders.AZURE_TTS.name:
                azure_tts_selector(language_filter=language_filter)
            case TextToSpeechProviders.OPEN_AI.name:
                openai_tts_selector()
            case TextToSpeechProviders.GHANA_NLP.name:
                ghana_nlp_tts_selector()
            case TextToSpeechProviders.MMS_TTS.name:
                mms_tts_selector(language_filter=language_filter)
            case TextToSpeechProviders.SARVAM.name:
                sarvam_tts_selector(language_filter=language_filter)
            case TextToSpeechProviders.GEMINI_TTS.name:
                gemini_tts_selector(language_filter=language_filter)
            case TextToSpeechProviders.INTRON.name:
                intron_tts_selector(language_filter=language_filter)
            case TextToSpeechProviders.SUNBIRD.name:
                sunbird_tts_selector(language_filter=language_filter)
            case TextToSpeechProviders.OPENROUTER.name:
                openrouter_tts_selector()
    return tts_provider


def text_to_speech_settings(page, tts_provider):
    match tts_provider:
        case TextToSpeechProviders.BARK.name:
            pass
        case TextToSpeechProviders.GOOGLE_TTS.name:
            google_tts_settings()
        case TextToSpeechProviders.UBERDUCK.name:
            uberduck_settings()
        case TextToSpeechProviders.ELEVEN_LABS.name:
            elevenlabs_settings()
        case TextToSpeechProviders.AZURE_TTS.name:
            azure_tts_settings()
        case TextToSpeechProviders.OPEN_AI.name:
            openai_tts_settings()
        case TextToSpeechProviders.SARVAM.name:
            sarvam_tts_settings()
        case TextToSpeechProviders.GEMINI_TTS.name:
            gemini_tts_settings()


def gemini_tts_selector(*, language_filter: str = ""):
    options = {
        voice: f"{voice} ({description})"
        for voice, description in GEMINI_TTS_VOICES.items()
    }
    gui.selectbox(
        label="###### Gemini Voice",
        key="gemini_tts_voice",
        options=list(options),
        format_func=options.__getitem__,
    )

    language_options = GEMINI_TTS_SUPPORTED_LANGUAGES
    if language_filter:
        language_options = filter_languages(language_filter, language_options)
    options = {None: lang_format_func(None)} | dict(
        sorted(
            {code: lang_format_func(code) for code in language_options}.items(),
            key=lambda item: item[1],
        )
    )
    gui.selectbox(
        label="###### Gemini Language",
        key="gemini_tts_language",
        options=list(options),
        format_func=options.__getitem__,
    )


def gemini_tts_settings():
    gui.write(f"##### 🗣️ {TextToSpeechProviders.GEMINI_TTS.value} Settings")
    enum_selector(
        GeminiTTSModels,
        label="###### Gemini TTS Model",
        key="gemini_tts_model",
        use_selectbox=True,
    )
    gui.text_input(
        """
        ###### Speaking Style
        *Describe the delivery, e.g. "cheerful and friendly" or "calm, slow narration"*
        """,
        key="gemini_tts_style",
    )
    gui.caption(
        "Flash-Lite is cheaper and faster, Flash is higher quality. Read more about Gemini TTS [here](https://ai.google.dev/gemini-api/docs/speech-generation)."
    )


def ghana_nlp_tts_selector():
    enum_selector(
        GHANA_NLP_TTS_LANGUAGES,
        label="###### Language",
        key="ghana_nlp_tts_language",
        use_selectbox=True,
    )


def mms_tts_selector(*, language_filter: str = ""):
    options = mms_tts_language_options()
    language_options = list(options.keys())
    if language_filter:
        language_options = filter_languages(language_filter, language_options)
    gui.selectbox(
        label="""
        ###### MMS TTS Language
        """,
        key="mms_tts_language",
        format_func=lambda lang: options[lang],
        options=language_options,
    )


def sarvam_tts_selector(*, language_filter: str = ""):
    model = enum_selector(
        SarvamTTSModels,
        label="###### Sarvam Model",
        key="sarvam_tts_model",
        use_selectbox=True,
    )
    languages = SARVAM_TTS_LANGUAGES_BY_MODEL[SarvamTTSModels[model]]
    options = {code: f"{language} | {code}" for code, language in languages.items()}
    language_options = list(options)
    if language_filter:
        language_options = filter_languages(language_filter, language_options)
    gui.selectbox(
        label="###### Sarvam Language",
        key="sarvam_tts_language",
        options=language_options,
        format_func=options.__getitem__,
    )


def intron_tts_selector(*, language_filter: str = ""):
    options = {
        code: f"{language} | {code}" for code, language in INTRON_TTS_LANGUAGES.items()
    }
    language_options = list(options)
    if language_filter:
        language_options = filter_languages(language_filter, language_options)
    language = gui.selectbox(
        label="###### Intron Language",
        key="intron_tts_language",
        options=language_options,
        format_func=options.__getitem__,
    )
    accents = INTRON_TTS_ACCENTS.get(language) or []
    options = {accent: accent.capitalize() for accent in accents}
    gui.selectbox(
        label="###### Accent",
        key="intron_tts_accent",
        options=list(options),
        format_func=options.__getitem__,
    )
    gui.selectbox(
        label="###### Voice Gender",
        key="intron_tts_gender",
        options=list(INTRON_TTS_GENDERS),
        format_func=INTRON_TTS_GENDERS.__getitem__,
    )


def sunbird_tts_selector(*, language_filter: str = ""):
    language_options = list(SUNBIRD_TTS_VOICES)
    if language_filter:
        language_options = filter_languages(language_filter, language_options)
    language = gui.selectbox(
        label="###### Sunbird Language",
        key="sunbird_tts_language",
        options=language_options,
        format_func=lang_format_func,
    )
    gui.selectbox(
        label="###### Sunbird Voice",
        key="sunbird_tts_voice",
        options=SUNBIRD_TTS_VOICES.get(language) or [],
    )


def openrouter_tts_selector():
    enum_selector(
        OpenRouterTTSModels,
        label="###### OpenRouter Model",
        key="openrouter_tts_model",
        use_selectbox=True,
    )
    gui.selectbox(
        label="###### OpenRouter Voice",
        key="openrouter_tts_voice",
        options=list(OPENROUTER_TTS_VOICES),
        format_func=OPENROUTER_TTS_VOICES.__getitem__,
    )


def sarvam_tts_settings():
    gui.write(f"##### 🗣️ {TextToSpeechProviders.SARVAM.value} Settings")
    model = SarvamTTSModels.get(
        gui.session_state.get("sarvam_tts_model"), default=SarvamTTSModels.bulbul_v3
    )
    options = SARVAM_TTS_SPEAKERS_BY_MODEL[model]
    gui.selectbox(
        label="###### Speaker",
        key="sarvam_tts_speaker",
        options=list(options),
        format_func=options.__getitem__,
    )
    col1, col2 = gui.columns(2)
    with col1:
        gui.slider(
            "###### Pace",
            min_value=0.5,
            max_value=2.0,
            value=1.0,
            step=0.1,
            key="sarvam_tts_pace",
        )
    with col2:
        gui.slider(
            "###### Temperature",
            min_value=0.01,
            max_value=2.0,
            value=0.6,
            step=0.01,
            key="sarvam_tts_temperature",
        )


@redis_cache_decorator(ex=settings.REDIS_MODELS_CACHE_EXPIRY)
def mms_tts_language_options():
    import langcodes

    result = {}
    for lang in MMS_TTS_SUPPORTED_LANGUAGES:
        result[lang] = langcodes.Language.get(lang).display_name()
    return result


def openai_tts_selector():
    model_name = gui.session_state.get("openai_tts_model")
    voices = OpenAI_TTS_Voices.supported_voices(model_name)
    options = {voice.name: voice.label for voice in voices}
    gui.selectbox(
        label="###### OpenAI Voice Name",
        key="openai_voice_name",
        options=list(options),
        format_func=options.__getitem__,
    )


def openai_tts_settings():
    enum_selector(
        OpenAI_TTS_Models,
        label="###### OpenAI TTS Model",
        key="openai_tts_model",
        use_selectbox=True,
    )
    gui.caption(
        "The HD version has less static noise in most situations at the cost of higher latency. Read more about the OpenAI voices and models [here](https://platform.openai.com/docs/guides/text-to-speech)."
    )


def azure_tts_selector(*, language_filter: str = ""):
    if settings.AZURE_SPEECH_KEY:
        voices = azure_tts_voices()
    else:
        voices = {}
    voice_options = list(voices.keys())
    if language_filter:
        voice_options = filter_models_by_language(
            language_filter,
            {voice: [voices[voice]["Locale"]] for voice in voice_options},
        )
    gui.selectbox(
        label="""
        ###### Azure TTS Voice name
        """,
        key="azure_voice_name",
        format_func=lambda voice: f"{voices[voice].get('DisplayName')} - {voices[voice].get('LocaleName')}",
        options=voice_options,
    )


def azure_tts_settings():
    voice_name = gui.session_state.get("azure_voice_name")
    if not voice_name or not settings.AZURE_SPEECH_KEY:
        return
    try:
        voice = azure_tts_voices()[voice_name]
    except KeyError:
        return
    gui.markdown(
        f"""
        ###### {voice.get("Name")}:
        * Name: {voice.get("LocalName")} {"(" + str(voice.get("DisplayName")) + ")" if voice.get("LocalName") != voice.get("DisplayName") else ""}
        * Gender: {voice.get("Gender")}
        * Locale: {voice.get("LocaleName")}
        * Locale Code: {voice.get("Locale")}
        * Sample Rate: {voice.get("SampleRateHertz")} Hz
        * Voice Type: {voice.get("VoiceType")}
        * Words Per Minute: {voice.get("WordsPerMinute")}
        """
    )
    gui.caption(
        "See all the supported languages and voices [here](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/language-support?tabs=tts)."
    )


def bark_selector(*, language_filter: str = ""):
    voice_options = list(BARK_ALLOWED_PROMPTS)
    if language_filter:
        voice_options = [
            None,
            *filter_models_by_language(
                language_filter,
                {key: [key.split("_")[0]] for key in voice_options if key is not None},
            ),
        ]
    gui.selectbox(
        label="""
        ###### Bark History Prompt
        """,
        key="bark_history_prompt",
        format_func=BARK_ALLOWED_PROMPTS.__getitem__,
        options=voice_options,
    )


def google_tts_selector(*, language_filter: str | None = None):
    import google.auth.exceptions

    try:
        voices = google_tts_voices()
    except google.auth.exceptions.DefaultCredentialsError:
        gui.error(
            "Google TTS unavailable. You can choose an open source TTS provider like Bark or MMS TTS by adding your [own API key](https://github.com/GooeyAI/gooey-server/blob/master/configuration.md)."
        )
        return
    voice_options = list(voices.keys())
    if language_filter:
        voice_options = filter_models_by_language(
            language_filter,
            {voice: [voices[voice].language_codes[0]] for voice in voice_options},
        )
    gui.selectbox(
        label="""
        ###### Voice name (Google TTS)
        """,
        key="google_voice_name",
        format_func=lambda voice: _pretty_voice(voices[voice]),
        options=voice_options,
    )
    gui.caption(
        "*Please refer to the list of voice names [here](https://cloud.google.com/text-to-speech/docs/voices)*",
        style={"fontSize": "smaller"},
    )


def google_tts_settings():
    gui.write(f"##### 🗣️ {TextToSpeechProviders.GOOGLE_TTS.value} Settings")
    col1, col2 = gui.columns(2)
    with col1:
        gui.slider(
            """
            ###### Speaking rate
            *`1.0` is the normal native speed of the speaker*
            """,
            min_value=0.3,
            max_value=4.0,
            step=0.1,
            key="google_speaking_rate",
        )
    with col2:
        gui.slider(
            """
            ###### Pitch
            *Increase/Decrease semitones from the original pitch*
            """,
            min_value=-20.0,
            max_value=20.0,
            step=0.25,
            key="google_pitch",
        )


def uberduck_selector():
    gui.selectbox(
        label="""
        ###### Voice name (Uberduck)
        """,
        key="uberduck_voice_name",
        options=UBERDUCK_VOICES.keys(),
    )


def uberduck_settings():
    gui.write(f"##### 🗣️ {TextToSpeechProviders.UBERDUCK.value} Settings")
    gui.slider(
        """
        ###### Speaking rate
        *`1.0` is the normal native speed of the speaker*
        """,
        min_value=0.5,
        max_value=3.0,
        step=0.25,
        key="uberduck_speaking_rate",
    )


def elevenlabs_selector(page: "BasePage"):
    elevenlabs_load_state(page)

    voices = {}

    try:
        workspace = page.current_workspace
    except Workspace.DoesNotExist:
        workspace = None
        elevenlabs_use_custom_key = False
        gui.caption(
            f"""
Note: You need to be [Signed In]({page.get_auth_url()}) to use ElevenLabs voices.
            """
        )
    else:
        elevenlabs_use_custom_key = gui.checkbox(
            "Use custom API Key & Voice",
            value=bool(gui.session_state.get("elevenlabs_api_key")),
            help="""
Your ElevenLabs API key
- Read <a target="_blank" href="https://docs.elevenlabs.io/api-reference/authentication">this</a> to know how to obtain an API key from ElevenLabs.
- [Learn how](https://gooey.ai/docs/guides/lipsync-videos-with-custom-voices) to add custom voices!
- Manage your secrets in the [account keys](/account/api-keys/) section.
            """,
        )
        if not (
            elevenlabs_use_custom_key
            or page.is_current_user_paying()
            or page.is_current_user_admin()
        ):
            gui.caption(
                """
Note: Please purchase Gooey.AI credits to use ElevenLabs voices [here](/account).
Alternatively, you can use your own ElevenLabs API key by selecting the checkbox above.
                """
            )

    if elevenlabs_use_custom_key:
        options = workspace.managed_secrets.order_by("-created_at").values_list(
            "name", flat=True
        )
        with gui.div(className="d-flex"):
            with gui.div(className="flex-grow-1 font-monospace"):
                elevenlabs_api_key = gui.selectbox(
                    label="",
                    options=list(options),
                    key="elevenlabs_api_key",
                    allow_none=True,
                )
            edit_secret_button_with_dialog(
                workspace,
                page.request.user,
                trigger_label=f"{icons.add} Add",
                trigger_type="tertiary",
                trigger_className="p-1 ms-2",
                secret_name="ELEVENLABS_API_KEY",
            )

        if elevenlabs_api_key:
            try:
                voices = fetch_elevenlabs_voices(
                    page.current_workspace.id, elevenlabs_api_key
                )
            except requests.exceptions.HTTPError as e:
                gui.error(f"Invalid ElevenLabs API key. Failed to fetch voices: {e}")
                return
            selected_voice_id = gui.session_state.get("elevenlabs_voice_id")
            if selected_voice_id and selected_voice_id not in voices:
                voices[selected_voice_id] = selected_voice_id
    else:
        gui.session_state["elevenlabs_api_key"] = None
        if settings.ELEVEN_LABS_API_KEY:
            voices = fetch_elevenlabs_voices()
    if not voices:
        return
    gui.selectbox(
        """
        ###### Voice
        """,
        key="elevenlabs_voice_id",
        options=voices.keys(),
        format_func=voices.__getitem__,
    )
    gui.selectbox(
        """
        ###### Model
        """,
        key="elevenlabs_model",
        format_func=ELEVEN_LABS_MODELS.__getitem__,
        options=ELEVEN_LABS_MODELS.keys(),
    )


def elevenlabs_load_state(page: "BasePage"):
    # load api key from request session for backwards compat
    old_api_key = page.request.session.get("__user__elevenlabs_api_key", None)
    if old_api_key and not gui.session_state.get("elevenlabs_api_key"):
        try:
            managed_secret, created = ManagedSecret.objects.get_or_create(
                workspace=page.current_workspace,
                name="ELEVENLABS_API_KEY",
                defaults=dict(created_by=page.request.user, value=old_api_key),
            )
        except Workspace.DoesNotExist:
            pass
        else:
            gui.session_state["elevenlabs_api_key"] = managed_secret.name
            del page.request.session["__user__elevenlabs_api_key"]

    # convert voice name to voice id for backwards compat
    if old_voice_name := gui.session_state.pop("elevenlabs_voice_name", None):
        try:
            gui.session_state["elevenlabs_voice_id"] = OLD_ELEVEN_LABS_VOICES[
                old_voice_name
            ]
        except KeyError:
            pass


def elevenlabs_settings():
    if gui.session_state.get("elevenlabs_model") == "eleven_v4":
        # v4 is served by the dialogue API, whose settings differ
        return

    col1, col2 = gui.columns(2)
    with col1:
        gui.slider(
            """
            ###### Stability
            *A lower stability provides a broader emotional range.
            A value lower than 0.3 can lead to too much instability.
            [Read more](https://docs.elevenlabs.io/speech-synthesis/voice-settings#stability).*
            """,
            min_value=0,
            max_value=1.0,
            step=0.05,
            key="elevenlabs_stability",
        )
    with col2:
        gui.slider(
            """
            ###### Similarity Boost
            *Dictates how hard the model should try to replicate the original voice.
            [Read more](https://docs.elevenlabs.io/speech-synthesis/voice-settings#similarity).*
            """,
            min_value=0,
            max_value=1.0,
            step=0.05,
            key="elevenlabs_similarity_boost",
        )

    if gui.session_state.get("elevenlabs_model") == "eleven_multilingual_v2":
        col1, col2 = gui.columns(2)
        with col1:
            gui.slider(
                """
                ###### Style Exaggeration
                """,
                min_value=0,
                max_value=1.0,
                step=0.05,
                key="elevenlabs_style",
            )
        with col2:
            gui.checkbox(
                "Speaker Boost",
                key="elevenlabs_speaker_boost",
                value=True,
            )

    with gui.expander(
        "Eleven Labs Supported Languages",
        style={"fontSize": "0.9rem", "textDecoration": "underline"},
    ):
        gui.caption("With Multilingual V2 voice model", style={"fontSize": "0.8rem"})
        gui.caption(
            ", ".join(label for label, _ in ELEVEN_LABS_TTS_SUPPORTED_LANGUAGES),
            style={"fontSize": "0.8rem"},
        )


def _pretty_voice(voice) -> str:
    return f"{voice.name} ({voice.ssml_gender.name.capitalize()})"


_elevenlabs_category_order = {
    "cloned": 1,
    "generated": 2,
    "premade": 3,
}


@gui.cache_in_session_state
def fetch_elevenlabs_voices(
    workspace_id: int | None = None, api_key_name: str | None = None
) -> dict[str, str]:
    if api_key_name:
        try:
            managed_secret = ManagedSecret.objects.get(
                workspace_id=workspace_id, name=api_key_name
            )
        except ManagedSecret.DoesNotExist:
            return {}
        else:
            managed_secret.load_value()
            api_key = managed_secret.value
    else:
        api_key = settings.ELEVEN_LABS_API_KEY
    r = requests.get(
        "https://api.elevenlabs.io/v1/voices",
        headers={"Accept": "application/json", "xi-api-key": api_key},
    )
    raise_for_status(r)
    sorted_voices = sorted(
        r.json()["voices"],
        key=lambda v: (_elevenlabs_category_order.get(v["category"], 0), v["name"]),
    )
    return {
        v["voice_id"]: " - ".join([v["name"], *v["labels"].values()])
        for v in sorted_voices
    }
