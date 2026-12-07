from __future__ import annotations

from typing import ClassVar, Literal

from gooey_gui.types import StrictComponentModel


class WebsiteFile(StrictComponentModel):
    # relative to the website's folder, e.g. "index.html"
    path: str
    size_label: str
    # text files small enough to show in the Files view
    content: str | None = None
    download_url: str | None = None


class WebsitePageProps(StrictComponentModel):
    """A website's body: the page in a frame (Desktop or Mobile width) or its files, and a
    button that hides the Gooey chrome around it."""

    _component: ClassVar[Literal["WebsitePage"]] = "WebsitePage"

    title: str
    # the page's HTML, embedded so it never expires (none for larger pages), and a signed
    # link to it, for larger pages and for opening it in its own tab
    srcdoc: str | None = None
    src: str | None = None
    sandbox: str
    # features the page may use, such as the camera and microphone
    allow: str
    files: list[WebsiteFile]
    empty_message: str


class WebsiteCard(StrictComponentModel):
    title: str
    href: str
    # the published page, shown scaled down (none for larger pages)
    thumbnail_srcdoc: str | None = None
    meta: str
    author_name: str
    # shown when someone else made it
    author_initial: str | None = None


class WebsiteGridProps(StrictComponentModel):
    """A workspace's published websites, shown under Artifacts."""

    _component: ClassVar[Literal["WebsiteGrid"]] = "WebsiteGrid"

    subtitle: str
    new_website_href: str
    search_value: str = ""
    cards: list[WebsiteCard]
    empty_message: str
