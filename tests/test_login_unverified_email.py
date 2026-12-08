from time import time
from unittest import mock

import pytest
from starlette.testclient import TestClient

from app_users.models import AppUser
from daras_ai_v2 import settings
from routers.firebase_auth import (
    FIREBASE_SESSION_COOKIE,
    authenticate_session,
    unverified_email_login_error,
)
from server import app


def _claims(uid="uid-new", email_verified=False, provider="password", **kwargs):
    return dict(
        uid=uid,
        email="someone@dara.network",
        email_verified=email_verified,
        firebase=dict(sign_in_provider=provider),
        auth_time=time(),
        **kwargs,
    )


def test_unverified_email_login_error():
    # an unverified email is refused, whatever the provider
    assert unverified_email_login_error(_claims())
    assert unverified_email_login_error(_claims(provider="github.com"))
    # verified email (email link, Google) is fine
    assert unverified_email_login_error(_claims(email_verified=True)) is None
    # phone sign-ins have no email
    assert unverified_email_login_error(dict(uid="uid-new")) is None


@pytest.mark.skipif(
    not settings.ENABLE_FIREBASE_AUTH, reason="Firebase auth is not enabled"
)
@pytest.mark.django_db(transaction=True)
def test_login_with_unverified_email_sets_no_session():
    client = TestClient(app)
    with (
        mock.patch(
            "routers.firebase_auth.auth.verify_id_token", return_value=_claims()
        ),
        mock.patch("routers.firebase_auth.auth.create_session_cookie") as create_cookie,
    ):
        r = client.post("/login/", data={"idToken": "x"}, follow_redirects=False)
        assert r.status_code == 303, r.text
        create_cookie.assert_not_called()
    assert "firebase_session" not in client.cookies
    assert not AppUser.objects.filter(uid="uid-new").exists()


@pytest.mark.skipif(
    not settings.ENABLE_FIREBASE_AUTH, reason="Firebase auth is not enabled"
)
@pytest.mark.django_db(transaction=True)
def test_existing_account_with_unverified_email_is_refused():
    AppUser.objects.create(
        uid="uid-old", email="someone@dara.network", is_anonymous=False, balance=0
    )
    client = TestClient(app)
    with (
        mock.patch(
            "routers.firebase_auth.auth.verify_id_token",
            return_value=_claims(uid="uid-old"),
        ),
        mock.patch("routers.firebase_auth.auth.create_session_cookie") as create_cookie,
    ):
        r = client.post("/login/", data={"idToken": "x"}, follow_redirects=False)
        assert r.status_code == 303, r.text
        create_cookie.assert_not_called()
    assert "firebase_session" not in client.cookies


def _firebase_user(email_verified=False, disabled=False):
    return mock.Mock(
        uid="uid-new",
        email="someone@dara.network",
        email_verified=email_verified,
        disabled=disabled,
    )


@pytest.mark.skipif(
    not settings.ENABLE_FIREBASE_AUTH, reason="Firebase auth is not enabled"
)
@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize(
    "firebase_user",
    [_firebase_user(), _firebase_user(email_verified=True, disabled=True)],
    ids=["unverified", "disabled"],
)
def test_session_cookie_of_refused_account_creates_no_user(firebase_user):
    session = {FIREBASE_SESSION_COOKIE: "x"}
    with (
        mock.patch(
            "routers.firebase_auth.auth.verify_session_cookie",
            return_value=_claims(email_verified=True),
        ),
        mock.patch("app_users.models.auth.get_user", return_value=firebase_user),
    ):
        assert authenticate_session(session) is None
    assert FIREBASE_SESSION_COOKIE not in session
    assert not AppUser.objects.filter(uid="uid-new").exists()
