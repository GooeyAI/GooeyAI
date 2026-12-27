"""
Where an artifact's files are served: files/artifacts_cf, a Cloudflare Worker on its own
domain, where each artifact is a subdomain, so any link in its pages works.

- `<artifact id>.<domain>`: anyone, once it's shared with a public link
- `<artifact id>-<user>-<day>-<signature>.<domain>`: one person's preview, which only loads
  inside Gooey's page. The token is in the address, not a cookie, so every file the page
  asks for carries it, and browsers' limits on cookies in frames don't matter.

For each file, the Worker asks Gooey (`artifact_file_route`), which checks that whoever the
address was made for may still view the artifact, and answers with links to download the
file from Modal's storage. The Worker sends that on, as the links alone wouldn't do for a
page: each is for one file, so its relative links would break.
"""

from __future__ import annotations

import base64
import typing

from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from django.utils.http import base36_to_int, int_to_base36, urlencode
from furl import furl

from app_users.models import AppUser
from bots.models.workflow import WorkflowAccessLevel
from daras_ai_v2 import settings
from files.models import Artifact

# 130 bits; the whole label has to fit DNS's 63 characters
SIGNATURE_LENGTH = 26


def get_public_url(artifact: Artifact) -> str | None:
    """None unless anyone with the link may view it."""
    if artifact.public_access != WorkflowAccessLevel.FIND_AND_VIEW:
        return None
    return get_host_url(artifact.artifact_id)


def get_preview_url(artifact: Artifact, user: AppUser | None) -> str | None:
    """For a page already checked with `can_view`. The same all day, so rendering the page
    again doesn't reload the frame or lose what the artifact keeps in local storage."""
    if artifact.public_access == WorkflowAccessLevel.FIND_AND_VIEW:
        return get_public_url(artifact)
    if not user or user.is_anonymous:
        return None
    payload = "-".join(
        [artifact.artifact_id, int_to_base36(user.id), int_to_base36(get_today())]
    )
    return get_host_url(f"{payload}-{sign(payload)}")


def get_host_url(label: str) -> str | None:
    if not settings.ARTIFACTS_BASE_URL:
        return None
    url = furl(settings.ARTIFACTS_BASE_URL)
    url.host = f"{label}.{url.host}"
    url.path = "/"
    return str(url)


def get_file_url(host_url: str, path: str, **query: str) -> str:
    url = furl(host_url)
    url.path.segments = path.split("/")
    return str(url) + "?" + urlencode(query)


class ResolvedHost(typing.NamedTuple):
    artifact: Artifact
    is_preview: bool


def resolve_host_label(label: str) -> ResolvedHost | None:
    """The artifact an address is for, if whoever it was made for may still view it."""
    match label.split("-"):
        case [artifact_id]:
            artifact = Artifact.objects.filter(
                artifact_id=artifact_id,
                public_access=WorkflowAccessLevel.FIND_AND_VIEW,
            ).first()
            return ResolvedHost(artifact, is_preview=False) if artifact else None
        case [artifact_id, user_id, day, signature]:
            payload = f"{artifact_id}-{user_id}-{day}"
            if not constant_time_compare(signature, sign(payload)):
                return None
            # yesterday's too, for a page left open past midnight
            if base36_to_int(day) not in (get_today(), get_today() - 1):
                return None
            artifact = Artifact.objects.filter(artifact_id=artifact_id).first()
            user = AppUser.objects.filter(
                id=base36_to_int(user_id), is_disabled=False
            ).first()
            if not (artifact and user and artifact.can_view(user)):
                return None
            return ResolvedHost(artifact, is_preview=True)
        case _:
            return None


def sign(payload: str) -> str:
    # base32, as host names ignore case
    digest = salted_hmac(
        "files.artifact_links", payload, secret=settings.SECRET_KEY, algorithm="sha256"
    ).digest()
    return base64.b32encode(digest).decode().lower()[:SIGNATURE_LENGTH]


def get_today() -> int:
    return timezone.now().date().toordinal()
