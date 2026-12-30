"""
Where an artifact's files are served: files/artifacts_cf, a Cloudflare Worker on its own
domain, where each artifact is a subdomain, so any link in its pages works.

An artifact's address is `<slug>-<artifact id>.<domain>`. The slug, from its title, is only
for show: any other, or none, works too, so renaming it breaks no links.

For each file, the Worker asks Gooey (`artifact_file_route`), which checks that whoever is
asking may still view the artifact, and answers with links to download the file from Modal's
storage. The Worker sends that on, as the links alone wouldn't do for a page: each is for one
file, so its relative links would break.

Gooey's login cookie never reaches the artifacts' domain, whose pages run code people write.
So a private artifact's own address opens with an access token, a cookie for that one address:

1. The Worker gets a visit without an access token, and sends them to
   `artifact_authorize_route` on Gooey.
2. Gooey has them log in, checks that they may view it, and sends them back with an
   authorization code.
3. The Worker exchanges the code for an access token (`artifact_token_route`), and sets that
   as a cookie.
4. The Worker sends the access token along with each file it asks Gooey for. It only says who
   it's for; whether they may view the artifact is checked every time.

Steps 1 to 3 are OAuth 2.1's authorization code flow (draft-ietf-oauth-v2-1), where the Worker
is the only client.

Other artifacts count as the same site to a browser, so the Worker ignores the access token
on requests they make.
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets

from django.core import signing
from django.utils.text import slugify
from furl import furl

from app_users.models import AppUser
from daras_ai.image_input import truncate_text_words
from daras_ai_v2 import settings
from daras_ai_v2.redis_cache import get_redis_cache
from files.models import Artifact

AUTHORIZATION_CODE_KEY = "gooey/artifact-authorization-code/v1/{}"
AUTHORIZATION_CODE_MAX_AGE = 60
ACCESS_TOKEN_SALT = "files.artifact_links.access_token"
# as long as the Worker keeps its cookie
ACCESS_TOKEN_MAX_AGE = 12 * 60 * 60


def get_direct_url(artifact: Artifact) -> str | None:
    """Its own address, for whoever may view it."""
    # slugify keeps underscores, which host names can't have. It comes before the cut too, as
    # it can make a title longer, and with the id it has to fit DNS's 63 characters
    words = slugify(artifact.title.replace("_", " ")).replace("-", " ")
    slug = slugify(truncate_text_words(words, maxlen=40))
    if not slug:
        return get_host_url(artifact.artifact_id)
    return get_host_url(f"{slug}-{artifact.artifact_id}")


def get_host_url(label: str) -> str | None:
    if not settings.ARTIFACTS_BASE_URL:
        return None
    url = furl(settings.ARTIFACTS_BASE_URL)
    url.host = f"{label}.{url.host}"
    url.path = "/"
    return str(url)


def create_authorization_code(
    artifact: Artifact, user: AppUser, *, redirect_uri: str, code_challenge: str
) -> str:
    """For someone already checked with `can_open`."""
    code = secrets.token_urlsafe(32)
    data = dict(
        artifact_id=artifact.artifact_id,
        user_id=user.id,
        redirect_uri=redirect_uri,
        code_challenge=code_challenge,
    )
    get_redis_cache().set(
        AUTHORIZATION_CODE_KEY.format(code),
        json.dumps(data),
        ex=AUTHORIZATION_CODE_MAX_AGE,
    )
    return code


def exchange_authorization_code(
    code: str, *, redirect_uri: str, code_verifier: str
) -> str | None:
    """An access token, or None. The code is used up either way."""
    value = get_redis_cache().getdel(AUTHORIZATION_CODE_KEY.format(code))
    if not value:
        return None
    data = json.loads(value)
    # PKCE: only the browser that asked for the code has its verifier
    digest = hashlib.sha256(code_verifier.encode()).digest()
    code_challenge = base64.urlsafe_b64encode(digest).decode().rstrip("=")
    if redirect_uri != data["redirect_uri"] or code_challenge != data["code_challenge"]:
        return None
    return signing.dumps([data["artifact_id"], data["user_id"]], salt=ACCESS_TOKEN_SALT)


def is_access_token_valid(access_token: str, artifact: Artifact) -> bool:
    """Whether it's for this artifact, and whoever it's for may still view it."""
    try:
        artifact_id, user_id = signing.loads(
            access_token, salt=ACCESS_TOKEN_SALT, max_age=ACCESS_TOKEN_MAX_AGE
        )
    except signing.BadSignature:
        return False
    if artifact_id != artifact.artifact_id:
        return False
    return can_open(artifact, AppUser.objects.filter(id=user_id).first())


def can_open(artifact: Artifact, user: AppUser | None) -> bool:
    return bool(user and not user.is_disabled and artifact.can_view(user))
