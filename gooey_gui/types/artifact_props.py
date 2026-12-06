from __future__ import annotations

from typing import ClassVar, Literal

from gooey_gui.types import StrictComponentModel


class ArtifactLink(StrictComponentModel):
    label: str
    href: str
    icon_class: str
    is_danger: bool = False


class ArtifactCard(StrictComponentModel):
    title: str
    href: str
    # a scaled-down copy of the page, for the thumbnail
    thumbnail_srcdoc: str | None = None
    meta: str
    # shown when someone else made it
    author_initial: str | None = None
    author_name: str
    menu: list[ArtifactLink]


class ArtifactFilterOption(StrictComponentModel):
    label: str
    href: str
    active: bool = False


class ArtifactGridProps(StrictComponentModel):
    """Everything people in a workspace have made: websites today, images, video and
    audio later."""

    _component: ClassVar[Literal["ArtifactGrid"]] = "ArtifactGrid"

    title: str
    subtitle: str
    create_menu: list[ArtifactLink]
    search_action: str
    search_value: str = ""
    # other filters to keep when searching
    search_hidden: dict[str, str] = {}
    made_by: list[ArtifactFilterOption]
    sort: list[ArtifactFilterOption]
    cards: list[ArtifactCard]
    empty_message: str
