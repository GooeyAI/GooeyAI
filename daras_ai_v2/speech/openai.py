from __future__ import annotations

import typing

from daras_ai_v2.custom_enum import GooeyEnum
from daras_ai_v2.speech.audio import download_audio
from daras_ai_v2.speech.types import AsrRequest

# https://platform.openai.com/docs/guides/text-to-speech
OPENAI_TTS_SUPPORTED_LANGUAGES: list[str] = [
    "af", "ar", "hy", "az", "be", "bs", "bg", "ca", "zh", "hr", "cs", "da", "nl", "en", "et", "fi", "fr", "gl", "de",
    "el", "he", "hi", "hu", "is", "id", "it", "ja", "kn", "kk", "ko", "lv", "lt", "mk", "ms", "mr", "mi", "ne", "no",
    "fa", "pl", "pt", "ro", "ru", "sr", "sk", "sl", "es", "sw", "sv", "tl", "ta", "th", "tr", "uk", "ur", "vi", "cy",
]  # fmt: skip


class OpenAI_TTS_Models(GooeyEnum):
    gpt_4_o_mini = "gpt-4o-mini-tts"
    tts_1 = "tts-1"
    tts_1_hd = "tts-1-hd"


DEFAULT_OPENAI_TTS_MODEL = OpenAI_TTS_Models.tts_1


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


def openai_asr(request: AsrRequest) -> str:
    from daras_ai_v2.language_model import get_openai_client

    audio = download_audio(request.audio_url)
    client = get_openai_client(request.model_id)
    return client.audio.transcriptions.create(
        model=request.model_id,
        file=(request.audio_url, audio),
        prompt=request.input_prompt,
        response_format="text",
    )


def openai_tts(text: str, tts_settings: dict) -> bytes:
    """The speech as an mp3."""
    from openai import OpenAI

    voice = (
        OpenAI_TTS_Voices.get(tts_settings.get("openai_voice_name"))
        or OpenAI_TTS_Voices.alloy
    )
    response = OpenAI().audio.speech.create(
        model=get_openai_tts_model(tts_settings).value,
        voice=voice.voice_id,
        input=text.strip(),
    )
    return response.content


def get_openai_tts_model(tts_settings: dict) -> OpenAI_TTS_Models:
    return (
        OpenAI_TTS_Models.get(tts_settings.get("openai_tts_model"))
        or DEFAULT_OPENAI_TTS_MODEL
    )
