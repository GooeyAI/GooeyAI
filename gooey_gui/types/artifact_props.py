from __future__ import annotations

from typing import ClassVar, Literal

from gooey_gui.types import StrictComponentModel


class ArtifactFile(StrictComponentModel):
    # relative to the artifact's folder, e.g. "index.html"
    path: str
    size_label: str
    # text files small enough to show in the Files view
    content: str | None = None
    download_url: str | None = None


class ArtifactPageProps(StrictComponentModel):
    """An artifact's body: its page in a frame (Desktop or Mobile width) or its files,
    and a full screen view without the Gooey chrome."""

    _component: ClassVar[Literal["ArtifactPage"]] = "ArtifactPage"

    title: str
    # the page's HTML, embedded so it never expires (none for larger pages), and a signed
    # link to it, for larger pages and for opening it in its own tab
    srcdoc: str | None = None
    src: str | None = None
    sandbox: str
    # features the page may use, such as the camera and microphone
    allow: str
    files: list[ArtifactFile]
    empty_message: str


class ArtifactCard(StrictComponentModel):
    title: str
    href: str
    # the page, shown scaled down (none for larger pages)
    thumbnail_srcdoc: str | None = None
    meta: str
    author_name: str
    # shown when someone else made it
    author_initial: str | None = None


class ArtifactGridProps(StrictComponentModel):
    """A workspace's artifacts, under Artifacts in the sidebar."""

    _component: ClassVar[Literal["ArtifactGrid"]] = "ArtifactGrid"

    subtitle: str
    new_href: str
    search_value: str = ""
    cards: list[ArtifactCard]
    empty_message: str
