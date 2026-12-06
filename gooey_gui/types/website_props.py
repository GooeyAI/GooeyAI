from __future__ import annotations

from typing import ClassVar, Literal

from gooey_gui.types import StrictComponentModel


class WebsiteFile(StrictComponentModel):
    # relative to the website's folder, e.g. "index.html"
    path: str
    size_label: str
    type_label: str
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
    # the folder as the function sandbox sees it, for copying into a function's variables
    sandbox_path: str | None = None
    empty_message: str
