from __future__ import annotations

from typing import ClassVar, Literal

from gooey_gui.types import StrictComponentModel


class AIModelOption(StrictComponentModel):
    id: str  # AIModelSpec.name, sent back as input_data.selected_model
    title: str
    description: str
    photo_url: str | None = None  # the model creator's logo


class AskGooeyNewProps(StrictComponentModel):
    """The /new composer. Its model menu lists `ai_models`, with `selected_model` picked."""

    _component: ClassVar[Literal["AskGooeyNew"]] = "AskGooeyNew"

    title: str
    highlight: str
    placeholder: str
    initialText: str
    ai_models: list[AIModelOption] = []
    selected_model: str | None = None
