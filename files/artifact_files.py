"""
An artifact's files: what its page shows, and copying or deleting its folder. The folder
is always `Artifact.folder`, worked out from its id, never a path from a request or a run.
"""

from __future__ import annotations

import re
import typing
from datetime import timedelta
from urllib.parse import quote

from django.template.defaultfilters import filesizeformat
from google.cloud import storage

from daras_ai_v2 import gcs_v2
from gooey_gui.types.artifact_props import ArtifactFile

INDEX_FILE = "index.html"
# HTML up to this size is embedded in the page (srcdoc), so it never expires
MAX_INLINE_HTML_BYTES = 1_000_000
MAX_SHOWN_FILE_BYTES = 200_000
TEXT_FILE_EXTENSIONS = {"html", "htm", "css", "js", "json", "txt", "md", "svg", "csv"}
# scripts, forms and popups run; the page gets an opaque origin, so it can't reach Gooey
FRAME_SANDBOX = "allow-scripts allow-forms allow-popups allow-popups-to-escape-sandbox"
FRAME_ALLOW = (
    "camera *; microphone *; display-capture *; fullscreen *; "
    "clipboard-write *; geolocation *; autoplay *"
)
# Esc in the frame, for the Gooey page around it; not when the page used Esc itself
ESCAPE_RELAY_SCRIPT = (
    "<script>addEventListener('keydown',function(e){"
    "if(e.key==='Escape'&&!e.defaultPrevented)parent.postMessage('gooey-artifact:escape','*')"
    "})</script>"
)


def read_index_html(folder: str) -> tuple[str | None, str | None]:
    """
    (srcdoc, src) for the folder's index.html: the page embedded, up to
    MAX_INLINE_HTML_BYTES, and a signed link to it. The frame shows srcdoc when there is
    one; the link opens the page in its own tab, at a real origin that isn't Gooey's,
    where it can use the camera and microphone (a sandboxed frame's opaque origin can't).
    Both None when there's no index.html.
    """
    blob = _bucket().get_blob(folder + INDEX_FILE)
    if not blob:
        return None, None
    # files the sandbox writes through its bucket mount have no content type
    src = get_signed_url(blob, content_type="text/html")
    if (blob.size or 0) > MAX_INLINE_HTML_BYTES:
        return None, src
    return get_embeddable_html(blob.download_as_text()), src


def get_embeddable_html(html: str) -> str:
    """
    Adds `<base href="about:srcdoc">` so `#...` links and `history.replaceState` work in the
    frame; without it they resolve against the Gooey address and throw. Relative links to
    other files don't load. A page's own `<base>` is kept.

    Also adds a script passing Esc up to the Gooey page: key presses inside the frame never
    reach it, and Esc is how full screen exits.
    """
    head = ESCAPE_RELAY_SCRIPT
    if not re.search(r"<base\b", html, re.IGNORECASE):
        head = '<base href="about:srcdoc">' + head
    # after <head>, or after the doctype so the page stays out of quirks mode
    match = re.search(r"<head\b[^>]*>", html, re.IGNORECASE) or re.match(
        r"\s*<!doctype[^>]*>", html, re.IGNORECASE
    )
    if not match:
        return head + html
    return html[: match.end()] + head + html[match.end() :]


def list_artifact_files(folder: str) -> list[ArtifactFile]:
    files = []
    for blob in sorted(list_dir_files(folder), key=lambda b: b.name):
        path = blob.name.removeprefix(folder)
        ext = path.rsplit(".", 1)[-1].lower() if "." in path else ""
        content = None
        if ext in TEXT_FILE_EXTENSIONS and (blob.size or 0) <= MAX_SHOWN_FILE_BYTES:
            content = blob.download_as_text()
        files.append(
            ArtifactFile(
                path=path,
                size_label=filesizeformat(blob.size or 0),
                content=content,
                download_url=get_signed_url(blob, download_name=path.split("/")[-1]),
            )
        )
    return files


def get_signed_url(
    blob: storage.Blob,
    *,
    download_name: str | None = None,
    content_type: str | None = None,
) -> str:
    kwargs = {}
    if download_name:
        kwargs["response_disposition"] = (
            f"attachment; filename*=UTF-8''{quote(download_name)}"
        )
    if content_type:
        kwargs["response_type"] = content_type
    return blob.generate_signed_url(
        version="v4", expiration=timedelta(minutes=60), **kwargs
    )


def copy_dir(source: str, destination: str) -> None:
    """Replace `destination` with a copy of `source`; both are bucket folders."""
    delete_dir(destination)
    bucket = _bucket()
    try:
        for blob in list_dir_files(source):
            bucket.copy_blob(blob, bucket, destination + blob.name.removeprefix(source))
    except Exception:
        # half a copy would pass for a finished one
        delete_dir(destination)
        raise


def delete_dir(directory: str) -> None:
    for blob in _bucket().list_blobs(prefix=directory):
        blob.delete()


def list_dir_files(directory: str) -> typing.Iterator[storage.Blob]:
    # skips the zero-byte "folder/" placeholders the sandbox's bucket mount creates
    for blob in _bucket().list_blobs(prefix=directory):
        if not blob.name.endswith("/"):
            yield blob


def _bucket() -> storage.Bucket:
    from firebase_admin import storage as firebase_storage

    return firebase_storage.bucket(gcs_v2.GCS_PRIVATE_BUCKET_NAME)
