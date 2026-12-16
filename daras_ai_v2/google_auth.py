from __future__ import annotations

import threading
import typing
from functools import lru_cache

if typing.TYPE_CHECKING:
    from google.auth.transport.requests import AuthorizedSession

_session_lock = threading.Lock()


@lru_cache
def get_google_auth_session(*scopes: str) -> tuple[AuthorizedSession, str]:
    if not scopes:
        scopes = ("https://www.googleapis.com/auth/cloud-platform",)
    with _session_lock:
        import google.auth
        from google.auth.transport.requests import AuthorizedSession

        creds, project = google.auth.default(scopes=scopes)
        # AuthorizedSession takes care of refreshing the token and adding it to request headers
        return AuthorizedSession(credentials=creds), project
