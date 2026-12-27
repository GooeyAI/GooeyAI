import re

import fastapi
from django.utils.crypto import constant_time_compare
from django.utils.text import slugify
from furl import furl
from starlette.requests import Request

import gooey_gui as gui
from bots.models import SavedRun
from bots.models.workflow import WorkflowAccessLevel
from daras_ai.image_input import truncate_text_words
from daras_ai_v2 import settings
from daras_ai_v2.fastapi_tricks import get_route_path
from daras_ai_v2.meta_content import raw_build_meta_tags
from files.artifact_files import (
    FRAME_ALLOW,
    FRAME_SANDBOX,
    get_download_urls,
    read_index_html,
)
from files.artifact_links import get_preview_url, resolve_host_label
from files.models import Artifact
from routers.base_auth import get_login_url
from routers.custom_api_router import CustomAPIRouter
from routers.root import get_og_url_path

app = CustomAPIRouter()

ARTIFACT_PATH_RE = re.compile(r"^/artifacts/[^/]+-([a-z0-9]+)/?$")


@gui.route(app, "/artifacts/{title}-{artifact_id}/")
def artifact_route(request: Request, title: str, artifact_id: str):
    artifact = (
        Artifact.objects.select_related("workspace", "created_by")
        .filter(artifact_id=artifact_id)
        .first()
    )
    if not (artifact and artifact.can_view(request.user)):
        if artifact and (not request.user or request.user.is_anonymous):
            raise gui.RedirectException(get_login_url(request))
        raise fastapi.HTTPException(status_code=404)
    if title != get_artifact_slug(artifact):
        raise gui.RedirectException(get_artifact_url(artifact))

    render_artifact_frame(request, artifact)
    return dict(
        meta=raw_build_meta_tags(
            url=get_og_url_path(request),
            title=f"{artifact.title or 'Untitled'} • Gooey.AI",
            robots=(
                None
                if artifact.public_access == WorkflowAccessLevel.FIND_AND_VIEW
                else "noindex,nofollow"
            ),
        )
    )


@app.get("/__/artifact-file/{label}/")
def artifact_file_route(request: Request, label: str, path: str):
    """For files/artifacts_cf: where to download a file of the artifact an address is for.
    404 when there's no such file, or whoever the address was made for may not view it (any
    more)."""
    secret = settings.ARTIFACTS_WORKER_SECRET
    authorization = request.headers.get("authorization", "")
    if not secret or not constant_time_compare(authorization, f"Bearer {secret}"):
        raise fastapi.HTTPException(status_code=403)
    resolved = resolve_host_label(label)
    if not resolved:
        raise fastapi.HTTPException(status_code=404)
    artifact = resolved.artifact
    download_urls = get_download_urls(artifact, path)
    if download_urls is None:
        raise fastapi.HTTPException(status_code=404)
    return dict(
        download_urls=download_urls,
        is_preview=resolved.is_preview,
        gooey_origin=furl(settings.APP_BASE_URL).origin,
        app_url=get_artifact_url(artifact),
    )


def render_artifact_frame(request: Request, artifact: Artifact):
    """Only the artifact, over the whole page. Framed, as a private one's own address loads
    nowhere but inside Gooey."""
    sandbox = FRAME_SANDBOX
    src = get_preview_url(artifact, request.user)
    srcdoc = None
    if src:
        # its origin is its own, never Gooey's, so it can have local storage and such
        sandbox += " allow-same-origin"
    else:
        srcdoc = read_index_html(artifact)
    if not (src or srcdoc):
        gui.write("Nothing here yet.")
        return
    gui.tag(
        "iframe",
        src=src,
        srcDoc=srcdoc,
        title=artifact.title or "Untitled",
        sandbox=sandbox,
        allow=FRAME_ALLOW,
        className="position-fixed top-0 start-0 w-100 border-0",
        style=dict(height="100dvh", background="#fff", zIndex=1050),
    )


def get_artifact_from_url(url: str) -> Artifact | None:
    match = ARTIFACT_PATH_RE.match(furl(url).pathstr)
    if not match:
        return None
    return Artifact.objects.filter(artifact_id=match.group(1)).first()


def get_chat_artifact(builder_sr: SavedRun) -> Artifact | None:
    """The artifact an Ask Gooey chat edits, found from any turn of it: also the ones
    before the turn that made it, through their thread."""
    if builder_sr.artifact:
        return builder_sr.artifact
    if not builder_sr.message_thread_id:
        return None
    return (
        Artifact.objects.filter(
            saved_runs__message_thread_id=builder_sr.message_thread_id
        )
        .order_by("-saved_runs__created_at")
        .first()
    )


def get_artifact_url(artifact: Artifact) -> str:
    return str(
        furl(settings.APP_BASE_URL)
        / get_route_path(
            artifact_route,
            dict(title=get_artifact_slug(artifact), artifact_id=artifact.artifact_id),
        )
    )


def get_artifact_slug(artifact: Artifact) -> str:
    return slugify(truncate_text_words(artifact.title, maxlen=60)) or "untitled"
