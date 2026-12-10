from time import time
from unittest import mock

import pytest
from starlette.testclient import TestClient

from app_users.models import AppUser
from daras_ai_v2 import settings
from routers.firebase_auth import unverified_email_login_error
from server import app


def _claims(
    uid="uid-new",
    email_verified=False,
    provider="password",
    email="someone@dara.network",
    **kwargs,
):
    return dict(
        uid=uid,
        email=email,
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


def test_sso_provider_email_trusted():
    # Entra and SAML providers send no email_verified; trust SSO sign-ins
    for provider in ["oidc.rca", "saml.remitly"]:
        claims = _claims(provider=provider, email="1234567@network.rca.ac.uk")
        assert unverified_email_login_error(claims) is None, provider
    # but not the same email through a non-SSO provider
    for provider in ["password", "github.com"]:
        claims = _claims(provider=provider, email="1234567@network.rca.ac.uk")
        assert unverified_email_login_error(claims), provider
    # or claims without a sign-in provider
    claims = dict(uid="uid-new", email="1234567@network.rca.ac.uk")
    assert unverified_email_login_error(claims)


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
