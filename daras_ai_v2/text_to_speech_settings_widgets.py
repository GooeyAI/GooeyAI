import typing

import gooey_gui as gui
import requests
from furl import furl

from daras_ai_v2 import icons, settings
from daras_ai_v2.azure_asr import azure_auth_header
from daras_ai_v2.bulbul_v4_speakers import BULBUL_V4_SPEAKERS
from daras_ai_v2.custom_enum import GooeyEnum
from daras_ai_v2.enum_selector_widget import enum_selector
from daras_ai_v2.exceptions import raise_for_status
from daras_ai_v2.language_filters import (
    filter_languages,
    filter_models_by_language,
    lang_format_func,
)
from daras_ai_v2.openrouter import OPENROUTER_TTS_VOICES
from daras_ai_v2.redis_cache import redis_cache_decorator
from daras_ai_v2.sunbird import SUNBIRD_TTS_VOICES
from daras_ai_v2.tts_supported_languages import (
    BARK_TTS_SUPPORTED_LANGUAGES,
    ELEVEN_LABS_TTS_SUPPORTED_LANGUAGES,
    ELEVEN_V4_TTS_SUPPORTED_LANGUAGES,
    GEMINI_TTS_SUPPORTED_LANGUAGES,
    MMS_TTS_SUPPORTED_LANGUAGES,
    OPENAI_TTS_SUPPORTED_LANGUAGES,
)
from managed_secrets.models import ManagedSecret
from managed_secrets.widgets import edit_secret_button_with_dialog
from workspaces.models import Workspace

if typing.TYPE_CHECKING:
    from google.cloud import texttospeech
    from daras_ai_v2.base import BasePage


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


class GeminiTTSModels(GooeyEnum):
    gemini_3_8_flash_tts = "gemini-3.8-flash-tts"
    gemini_3_8_flash_lite_tts = "gemini-3.8-flash-lite-tts"


class SarvamTTSModels(GooeyEnum):
    bulbul_v3 = "bulbul:v3"
    bulbul_v4_flash = "bulbul:v4-flash"


class OpenRouterTTSModels(GooeyEnum):
    eleven_v4 = "elevenlabs/eleven-v4"
    eleven_v4_turbo = "elevenlabs/eleven-v4-turbo"


GEMINI_TTS_VOICES = {
    "Zephyr": "Bright", "Puck": "Upbeat", "Charon": "Informative", "Kore": "Firm", "Fenrir": "Excitable",
    "Leda": "Youthful", "Orus": "Firm", "Aoede": "Breezy", "Callirrhoe": "Easy-going", "Autonoe": "Bright",
    "Enceladus": "Breathy", "Iapetus": "Clear", "Umbriel": "Easy-going", "Algieba": "Smooth", "Despina": "Smooth",
    "Erinome": "Clear", "Algenib": "Gravelly", "Rasalgethi": "Informative", "Laomedeia": "Upbeat", "Achernar": "Soft",
    "Alnilam": "Firm", "Schedar": "Even", "Gacrux": "Mature", "Pulcherrima": "Forward", "Achird": "Friendly",
    "Zubenelgenubi": "Casual", "Vindemiatrix": "Gentle", "Sadachbia": "Lively", "Sadaltager": "Knowledgeable",
    "Sulafat": "Warm",
}  # fmt: skip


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

SARVAM_TTS_SPEAKERS = {
    "shubh": "Shubh", "aditya": "Aditya", "ritu": "Ritu", "priya": "Priya", "neha": "Neha", "rahul": "Rahul",
    "pooja": "Pooja", "rohan": "Rohan", "simran": "Simran", "kavya": "Kavya", "amit": "Amit", "dev": "Dev",
    "ishita": "Ishita", "shreya": "Shreya", "ratan": "Ratan", "varun": "Varun", "manan": "Manan", "sumit": "Sumit",
    "roopa": "Roopa", "kabir": "Kabir", "aayan": "Aayan", "ashutosh": "Ashutosh", "advait": "Advait", "anand": "Anand",
    "tanya": "Tanya", "tarun": "Tarun", "sunny": "Sunny", "mani": "Mani", "gokul": "Gokul", "vijay": "Vijay",
    "shruti": "Shruti", "suhani": "Suhani", "mohit": "Mohit", "kavitha": "Kavitha", "rehan": "Rehan", "soham": "Soham",
    "rupali": "Rupali",
}  # fmt: skip

BULBUL_V4_LANGUAGES = {
    code: language
    for code, language in SARVAM_TTS_LANGUAGES.items()
    if code not in {"ml-IN", "od-IN"}
}

SARVAM_TTS_LANGUAGES_BY_MODEL = {
    SarvamTTSModels.bulbul_v3: SARVAM_TTS_LANGUAGES,
    SarvamTTSModels.bulbul_v4_flash: BULBUL_V4_LANGUAGES,
}

SARVAM_TTS_SPEAKERS_BY_MODEL = {
    SarvamTTSModels.bulbul_v3: SARVAM_TTS_SPEAKERS,
    SarvamTTSModels.bulbul_v4_flash: {
        speaker: speaker.replace("_", " ").title() for speaker in BULBUL_V4_SPEAKERS
    },
}


INTRON_TTS_LANGUAGES = {
    "af": "Afrikaans",
    "am": "Amharic",
    "en": "English",
    "ha": "Hausa",
    "ig": "Igbo",
    "rw": "Kinyarwanda",
    "lg": "Luganda",
    "om": "Oromo",
    "pcm": "Pidgin",
    "sn": "Shona",
    "sw": "Swahili",
    "wo": "Wolof",
    "yo": "Yoruba",
}

# https://docs.voice.intron.io/docs/tts/supported-languages-and-accents
INTRON_TTS_ACCENTS = {
    "af": ["afrikaans"],
    "am": ["amharic"],
    "en": ["afrikaans", "hausa", "igbo", "luganda", "sepedi", "swahili", "setswana", "xhosa", "yoruba", "zulu"],
    "ha": ["hausa"],
    "ig": ["igbo"],
    "rw": ["kinyarwanda"],
    "lg": ["luganda"],
    "om": ["oromo"],
    "pcm": ["pidgin"],
    "sn": ["shona"],
    "sw": ["swahili"],
    "wo": ["wolof"],
    "yo": ["yoruba"],
}  # fmt: skip

INTRON_TTS_GENDERS = {"female": "Female", "male": "Male"}


UBERDUCK_VOICES = {
    "Aiden Botha": "b01cf18d-0f10-46dd-adc6-562b599fdae4",
    "Angus": "7d29a280-8a3e-4c4b-9df4-cbe77e8f4a63",
    "Damon Edwards Deep": "df71a60f-1294-4cf1-bd5d-a7e6d7350178",
    "General Herring": "818bc1dd-1d34-4205-81a8-5e32dfec3e2b",
    "Zeus": "92022a27-75fb-4e15-90ca-95095a82f5ee",
    "Rose": "e76808ae-e81d-46a1-97cd-29bc3783d25b",
    "Davo": "23fb3c48-4115-4525-84c8-90dba2c290d6",
    "Kiwi": "769bdb7a-2763-4e2a-a4e5-d237727e033e",
    "Bertie": "080e856b-6fcd-4010-bd3a-3bc0712037a3",
    "Jake Turner": "13c0b24a-abff-4c30-9729-7250844ef314",
    "Carolyn Samuelson": "60c910d0-d924-4f74-a47c-6c9e44e2bb8b",
}


class OpenAI_TTS_Models(GooeyEnum):
    gpt_4_o_mini = "gpt-4o-mini-tts"
    tts_1 = "tts-1"
    tts_1_hd = "tts-1-hd"


class OpenAI_Voice(typing.NamedTuple):
    label: str
    voice_id: str


class OpenAI_TTS_Voices(OpenAI_Voice, GooeyEnum):
    alloy = OpenAI_Voice(label="Alloy", voice_id="alloy")
    ash = OpenAI_Voice(label="Ash", voice_id="ash")
    coral = OpenAI_Voice(label="Coral", voice_id="coral")
    echo = OpenAI_Voice(label="Echo", voice_id="echo")
    sage = OpenAI_Voice(label="Sage", voice_id="sage")
    shimmer = OpenAI_Voice(label="Shimmer", voice_id="shimmer")

    nova = OpenAI_Voice(label="Nova (TTS only)", voice_id="nova")
    onyx = OpenAI_Voice(label="Onyx (TTS only)", voice_id="onyx")
    fable = OpenAI_Voice(label="Fable (TTS only)", voice_id="fable")

    ballad = OpenAI_Voice(label="Ballad (GPT-4o only)", voice_id="ballad")
    verse = OpenAI_Voice(label="Verse (GPT-4o only)", voice_id="verse")
    marin = OpenAI_Voice(label="Marin (GPT-4o only)", voice_id="marin")
    cedar = OpenAI_Voice(label="Cedar (GPT-4o only)", voice_id="cedar")

    @classmethod
    def supported_voices(cls, model_name: str | None = None):
        model = OpenAI_TTS_Models.get(model_name)
        match model:
            case OpenAI_TTS_Models.gpt_4_o_mini | None:
                return list(cls)
            case _:
                return list(set(cls) - {cls.ballad, cls.verse, cls.marin, cls.cedar})


class GHANA_NLP_TTS_LANGUAGES(GooeyEnum):
    tw = "Twi"


# This exists only for backwards compatiblity
OLD_ELEVEN_LABS_VOICES = { "Rachel": "21m00Tcm4TlvDq8ikWAM", "Clyde": "2EiwWnXFnvU5JabPnv8n", "Domi": "AZnzlk1XvdvUeBnXmlld", "Dave": "CYw3kZ02Hs0563khs1Fj", "Fin": "D38z5RcWu1voky8WS1ja", "Bella": "EXAVITQu4vr4xnSDxMaL", "Antoni": "ErXwobaYiN019PkySvjV", "Thomas": "GBv7mTt0atIp3Br8iCZE", "Charlie": "IKne3meq5aSn9XLyUdCD", "Emily": "LcfcDJNUP1GQjkzn1xUU", "Elli": "MF3mGyEYCl7XYWbV9V6O", "Callum": "N2lVS1w4EtoT3dr4eOWO", "Patrick": "ODq5zmih8GrVes37Dizd", "Harry": "SOYHLrjzK2X1ezoPC6cr", "Liam": "TX3LPaxmHKxFdv7VOQHJ", "Dorothy": "ThT5KcBeYPX3keUQqHPh", "Josh": "TxGEqnHWrfWFTfGW9XjX", "Arnold": "VR6AewLTigWG4xSOukaG", "Charlotte": "XB0fDUnXU5powFXDhCwa", "Matilda": "XrExE9yKIg1WjnnlVkGX", "Matthew": "Yko7PKHZNXotIFUBG7I9", "James": "ZQe5CZNOzWyzPSCn5a3c", "Joseph": "Zlb1dXrM653N07WRdFW3", "Jeremy": "bVMeCyTHy58xNoL34h3p", "Michael": "flq6f7yk4E4fJM5XTYuZ", "Ethan": "g5CIjZEefAph4nQFvHAz", "Gigi": "jBpfuIE2acCO8z3wKNLl", "Freya": "jsCqWAovK2LkecY7zXl4", "Grace": "oWAxZDx7w5VEj9dCyTzz", "Daniel": "onwK4e9ZLuTAKqWW03F9", "Serena": "pMsXgVXv3BLzUgSXRplE", "Adam": "pNInz6obpgDQGcFmaJgB", "Nicole": "piTKgcLEGmPE4e6mEKli", "Jessie": "t0jbNlBVZ17f02VDIeMI", "Ryan": "wViXBPUzp2ZZixB1xQuM", "Sam": "yoZ06aMxZJJ28mfd3POQ", "Glinda": "z9fAnlkpzviPz146aGWa", "Giovanni": "zcAOhNBS3c14rBihAFp1", "Mimi": "zrHiDhphv9ZnVXBqCLjz" }  # fmt:skip


ELEVEN_LABS_MODELS = {
    "eleven_multilingual_v2": "Multilingual V2 - High quality speech in 29 languages",
    "eleven_turbo_v2": "English V2 - Very low latency text-to-speech",
    "eleven_monolingual_v1": "English V1 - Low latency text-to-speech",
    "eleven_multilingual_v1": "Multilingual V1",
    "eleven_v4": "Eleven V4 - Most expressive speech in 90+ languages",
}

BARK_ALLOWED_PROMPTS = {
    None: "———",
    "announcer": "Announcer",
} | {
    f"{code}_speaker_{n}": f"Speaker {n} ({lang})"
    for lang, code in BARK_TTS_SUPPORTED_LANGUAGES
    for n in range(10)
}


@redis_cache_decorator(ex=settings.REDIS_MODELS_CACHE_EXPIRY, version=4)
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


def _pretty_voice(voice) -> str:
    return f"{voice.name} ({voice.ssml_gender.name.capitalize()})"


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
