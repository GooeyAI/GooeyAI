from __future__ import annotations

import typing

import typing_extensions

from daras_ai_v2.language_filters import normalised_lang_in_collection


class AsrRequest(typing.NamedTuple):
    """What every ASR function in this package takes."""

    # 16kHz mono wav
    audio_url: str
    # in bytes
    size: int
    # in seconds
    duration: float
    model_id: str
    supported_languages: typing.Collection[str]
    language: str | None
    with_timestamps: bool
    speech_translation_target: str | None
    input_prompt: str | None

    def get_supported_language(self) -> str | None:
        """The language as the model spells it. Raises UserError if the model
        doesn't support it."""
        if not self.language:
            return None
        return normalised_lang_in_collection(self.language, self.supported_languages)


class AsrChunk(typing_extensions.TypedDict):
    timestamp: tuple[float, float]
    text: str
    speaker: int | None


class AsrOutputJson(typing_extensions.TypedDict):
    text: str
    chunks: typing_extensions.NotRequired[list[AsrChunk]]
