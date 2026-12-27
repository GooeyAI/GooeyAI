"""
An artifact's files.

They live in a Modal Volume, one per workspace, which that workspace's Bash and Python
sandboxes mount at VOLUME_MOUNT_PATH. Each artifact has a folder in it named after its id,
never a path from a request or a run. A volume per workspace, rather than a shared one, is
what keeps one workspace's code from reading another's artifacts.

Files are read here through Modal's API, without a sandbox. files/artifact_links.py is how
browsers load them.
"""

from __future__ import annotations

import re
import typing
from functools import lru_cache

from daras_ai_v2 import settings

if typing.TYPE_CHECKING:
    import modal

    from files.models import Artifact

INDEX_FILE = "index.html"
# HTML up to this size is embedded in the page (srcdoc)
MAX_INLINE_HTML_BYTES = 1_000_000
# the Bash sandbox's Modal Volume mount; not under /workspace, which is a bucket mount
VOLUME_MOUNT_PATH = "/artifacts"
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


def get_sandbox_volumes(workspace_id: int | str) -> dict[str, modal.Volume]:
    """
    What a workspace's sandbox mounts for its artifacts. Nothing until it has one, so other
    workspaces' functions don't each get an empty volume. `create_artifact` makes the
    artifact before Bash writes its files, so the volume is there by then.
    """
    from files.models import Artifact

    if not Artifact.objects.filter(workspace_id=workspace_id).exists():
        return {}
    return {VOLUME_MOUNT_PATH: get_volume(workspace_id)}


def read_index_html(artifact: Artifact) -> str | None:
    """index.html, ready to embed; None when there's none or it's too big to embed."""
    content = read_file(
        get_volume(artifact.workspace_id),
        f"{artifact.artifact_id}/{INDEX_FILE}",
        max_bytes=MAX_INLINE_HTML_BYTES,
    )
    if content is None:
        return None
    return get_embeddable_html(content.decode(errors="replace"))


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


def read_file(volume: modal.Volume, path: str, *, max_bytes: int) -> bytes | None:
    """None when there's no such file, or it's over max_bytes."""
    content = b""
    try:
        for chunk in volume.read_file(path):
            content += chunk
            if len(content) > max_bytes:
                return None
    except Exception as e:
        if is_not_found(e):
            return None
        raise
    return content


def get_download_urls(artifact: Artifact, path: str) -> list[str] | None:
    """
    Short-lived links to download the file straight from Modal's storage, one per 8 MiB of
    it, in order; none for an empty file. None when there's no such file.
    """
    from grpclib import GRPCError, Status
    from modal.exception import NotFoundError

    # the volume also holds the workspace's other artifacts: `..` mustn't climb out
    parts = path.split("/")
    if "\\" in path or "\0" in path or not {"", ".", "..", ".git"}.isdisjoint(parts):
        return None
    try:
        return get_volume_file_urls()(
            get_volume_id(artifact.workspace_id), f"{artifact.artifact_id}/{path}"
        )
    except NotFoundError:
        return None
    except GRPCError as e:
        # a folder
        if e.status in (Status.FAILED_PRECONDITION, Status.INVALID_ARGUMENT):
            return None
        raise


@lru_cache(maxsize=1)
def get_volume_file_urls() -> typing.Callable[[str, str], list[str]]:
    """Modal's SDK only gives a file's contents, not the links it downloads them from, so
    this makes the same request it does. It isn't a documented API: check it still works
    when upgrading modal."""
    from modal._utils.async_utils import synchronizer
    from modal.client import _Client
    from modal_proto import api_pb2

    async def volume_file_urls(volume_id: str, path: str) -> list[str]:
        client = await _Client.from_env()
        response = await client.stub.VolumeGetFile2(
            api_pb2.VolumeGetFile2Request(volume_id=volume_id, path=path)
        )
        return list(response.get_urls)

    return synchronizer.create_blocking(volume_file_urls)


def is_not_found(exc: Exception) -> bool:
    """Modal raises a different error for a missing volume, file and folder."""
    from grpclib import GRPCError, Status
    from modal.exception import NotFoundError

    if isinstance(exc, GRPCError):
        return exc.status == Status.NOT_FOUND
    return isinstance(exc, (FileNotFoundError, NotFoundError))


@lru_cache(maxsize=1024)
def get_volume_id(workspace_id: int) -> str:
    """Modal's own id for the volume, which its API takes. It never changes."""
    volume = get_volume(workspace_id)
    volume.hydrate()
    return volume.object_id


def get_volume(workspace_id: int | str) -> modal.Volume:
    import modal

    return modal.Volume.from_name(
        f"{settings.MODAL_ARTIFACTS_VOLUME_PREFIX}-{workspace_id}",
        create_if_missing=True,
        version=2,
    )
