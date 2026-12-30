import typing

import fastapi
from django.db.models import Q, QuerySet
from django.utils.crypto import constant_time_compare
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer
from furl import furl
from pydantic import BaseModel, StringConstraints
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse

from app_users.models import AppUser
from bots.models import SavedRun
from bots.models.workflow import WorkflowAccessLevel
from daras_ai_v2 import settings
from daras_ai_v2.fastapi_tricks import get_route_path
from files.artifact_files import get_download_urls
from files.artifact_links import (
    ACCESS_TOKEN_MAX_AGE,
    can_open,
    create_authorization_code,
    exchange_authorization_code,
    get_host_url,
    is_access_token_valid,
)
from files.models import Artifact
from payments.credits import get_active_membership
from routers.base_auth import get_login_url
from routers.custom_api_router import CustomAPIRouter
from workspaces.models import Workspace
from workspaces.widgets import get_current_workspace

app = CustomAPIRouter()

# auto_error=False: the route handles missing ones
worker_secret_header = APIKeyHeader(name="x-artifacts-worker-secret", auto_error=False)
access_token_header = HTTPBearer(auto_error=False)


# Without a slug: it has no title. The lower decorator's route is matched first, and has to be
# the one with a slug, as the other matches those addresses too.
@app.get("/__/artifacts/{artifact_id}/{path:path}")
@app.get("/__/artifacts/{slug}-{artifact_id}/{path:path}")
def artifact_file_route(
    artifact_id: str,
    path: str,
    slug: str = "",
    worker_secret: str | None = fastapi.Depends(worker_secret_header),
    access_token: HTTPAuthorizationCredentials | None = fastapi.Depends(
        access_token_header
    ),
):
    """For files/artifacts_cf: where to download a file of the artifact an address is for.
    404 when there's no such file, or whoever is asking may not view it (any more). For a
    private artifact without a valid access token, the 404 says where to log in for one."""
    if not is_worker_secret(worker_secret):
        raise fastapi.HTTPException(status_code=403)
    try:
        artifact = Artifact.objects.get(artifact_id=artifact_id)
    except Artifact.DoesNotExist:
        raise fastapi.HTTPException(status_code=404)
    is_public = artifact.public_access == WorkflowAccessLevel.FIND_AND_VIEW
    if not (
        is_public
        or (access_token and is_access_token_valid(access_token.credentials, artifact))
    ):
        authorize_url = get_authorize_url(slug, artifact_id)
        return JSONResponse(dict(authorize_url=authorize_url), status_code=404)
    download_urls = get_download_urls(artifact, path)
    if download_urls is None:
        raise fastapi.HTTPException(status_code=404)
    return dict(download_urls=download_urls, is_private=not is_public)


@app.get("/artifacts/{artifact_id}/authorize/")
@app.get("/artifacts/{slug}-{artifact_id}/authorize/")
def artifact_authorize_route(
    request: Request,
    artifact_id: str,
    redirect_uri: str,
    state: str,
    code_challenge: str,
    code_challenge_method: typing.Literal["S256"],
    # goes in the host name we redirect to: `evil.com?` would be another site
    slug: typing.Annotated[str, StringConstraints(pattern=r"^[a-z0-9-]*$")] = "",
):
    """Sends someone who may view a private artifact back to its address with a code for a
    access token; see files/artifact_links.py."""
    if not request.user or request.user.is_anonymous:
        return RedirectResponse(get_login_url(request), status_code=302)
    artifact = Artifact.objects.filter(artifact_id=artifact_id).first()
    if not (
        settings.ARTIFACTS_BASE_URL and artifact and can_open(artifact, request.user)
    ):
        raise fastapi.HTTPException(status_code=404)
    # the address they came from, where the Worker's cookie is
    label = artifact_id
    if slug:
        label = f"{slug}-{artifact_id}"
    callback_url = furl(get_host_url(label)) / "__gooey/callback"
    if redirect_uri != str(callback_url):
        raise fastapi.HTTPException(status_code=404)
    code = create_authorization_code(
        artifact,
        request.user,
        redirect_uri=redirect_uri,
        code_challenge=code_challenge,
    )
    callback_url.args = dict(code=code, state=state)
    return RedirectResponse(
        str(callback_url), status_code=302, headers={"cache-control": "no-store"}
    )


@app.post("/__/artifacts/token/")
def artifact_token_route(
    client_secret: str = fastapi.Form(""),
    code: str = fastapi.Form(""),
    redirect_uri: str = fastapi.Form(""),
    code_verifier: str = fastapi.Form(""),
):
    """For files/artifacts_cf: exchanges the code from `artifact_authorize_route` for an
    access token."""
    if not is_worker_secret(client_secret):
        return JSONResponse(dict(error="invalid_client"), status_code=401)
    access_token = exchange_authorization_code(
        code, redirect_uri=redirect_uri, code_verifier=code_verifier
    )
    if not access_token:
        return JSONResponse(dict(error="invalid_grant"), status_code=400)
    return JSONResponse(
        dict(
            access_token=access_token,
            token_type="Bearer",
            expires_in=ACCESS_TOKEN_MAX_AGE,
        ),
        headers={"cache-control": "no-store"},
    )


class ArtifactOption(BaseModel):
    value: str
    label: str


@app.post("/__/artifacts/options/")
def artifact_options_route(request: Request) -> list[ArtifactOption]:
    """The current workspace's artifacts to pick from, fetched when the dropdown opens so
    that they don't slow down the page."""
    if not request.user or request.user.is_anonymous:
        return []
    workspace = get_current_workspace(request.user, request.session)
    return [
        ArtifactOption(value=artifact.artifact_id, label=str(artifact))
        for artifact in get_findable_artifacts(request.user, workspace)[:100]
    ]


def get_findable_artifacts(user: AppUser, workspace: Workspace) -> QuerySet[Artifact]:
    membership = get_active_membership(workspace, user)
    if not membership:
        return Artifact.objects.none()
    qs = workspace.artifacts.order_by("-updated_at")
    if membership.can_edit_workspace():
        return qs
    return qs.filter(
        Q(created_by=user) | Q(workspace_access__gt=WorkflowAccessLevel.VIEW_ONLY)
    )


def is_worker_secret(secret: str | None) -> bool:
    expected = settings.ARTIFACTS_WORKER_SECRET
    return bool(expected and secret and constant_time_compare(secret, expected))


def get_authorize_url(slug: str, artifact_id: str) -> str:
    """On Gooey's own domain, where the login cookie is."""
    path_params = dict(artifact_id=artifact_id)
    if slug:
        path_params["slug"] = slug
    path = get_route_path(artifact_authorize_route, path_params)
    return str(furl(settings.APP_BASE_URL) / path)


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
