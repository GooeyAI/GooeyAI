from time import time
from unittest import mock

import pytest
from starlette.testclient import TestClient

from app_users.models import AppUser
from daras_ai_v2 import settings
from routers.firebase_auth import sso_required_login_error
from server import app

RCA = "1234567@network.rca.ac.uk"


@pytest.mark.parametrize(
    "provider", ["google.com", "apple.com", "github.com", "password", "saml.remitly"]
)
def test_sso_domain_email_is_refused_from_other_providers(provider):
    for email in [RCA, "prof@rca.ac.uk", "x@RCA.AC.UK"]:
        error = sso_required_login_error(
            _firebase_user(email, [provider]), _claims(provider)
        )
        assert error and email in error and "SSO" in error


def test_sso_domain_email_is_allowed_from_its_sso_provider():
    for email, provider in [(RCA, "oidc.rca"), ("x@remitly.com", "saml.remitly")]:
        user = _firebase_user(email, [provider])
        assert sso_required_login_error(user, _claims(provider)) is None


def test_other_emails_are_not_required_to_use_sso():
    for email in ["someone@dara.network", "x@evilrca.ac.uk", "x@rca.ac.uk.evil.com"]:
        user = _firebase_user(email, ["google.com"])
        assert sso_required_login_error(user, _claims("google.com")) is None
    # phone sign-ins have no email
    assert sso_required_login_error(_firebase_user(None, []), _claims("phone")) is None


def test_google_sign_in_is_refused_even_if_sso_is_linked():
    user = _firebase_user(RCA, ["google.com", "oidc.rca"])
    assert sso_required_login_error(user, _claims("google.com"))
    assert sso_required_login_error(user, _claims("oidc.rca")) is None


def test_disabled_account_keeps_its_own_error():
    user = _firebase_user(RCA, ["google.com"], disabled=True)
    assert sso_required_login_error(user, _claims("google.com")) is None


@pytest.mark.skipif(
    not settings.ENABLE_FIREBASE_AUTH, reason="Firebase auth is not enabled"
)
@pytest.mark.django_db(transaction=True)
def test_google_login_with_sso_email_redirects_to_sso_page_with_error():
    client = TestClient(app)
    with (
        mock.patch(
            "routers.firebase_auth.auth.verify_id_token",
            return_value=_claims("google.com"),
        ),
        mock.patch(
            "routers.firebase_auth.auth.get_user",
            return_value=_firebase_user(RCA, ["google.com"]),
        ),
        mock.patch("routers.firebase_auth.auth.create_session_cookie") as create_cookie,
    ):
        r = client.post(
            "/login/?next=/copilot/", data={"idToken": "x"}, follow_redirects=False
        )
        assert r.status_code == 303, r.text
        assert r.headers["location"] == "/login/sso/?next=%2Fcopilot%2F"
        create_cookie.assert_not_called()
        page = client.get(r.headers["location"])
    assert f"{RCA} must sign in via SSO" in page.text
    # the message is shown once, then cleared
    assert "must sign in via SSO" not in client.get("/login/sso/").text
    assert not AppUser.objects.filter(uid="uid-new").exists()


@pytest.mark.skipif(
    not settings.ENABLE_FIREBASE_AUTH, reason="Firebase auth is not enabled"
)
@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize(
    "providers, email_verified, can_link",
    [
        (["google.com"], True, True),
        # SSO is linked already, so signing in with it works
        (["google.com", "oidc.rca"], True, False),
        # signed up with a password for an email they may not own
        (["password"], False, False),
    ],
)
def test_refused_login_can_be_linked_to_sso_once(providers, email_verified, can_link):
    client = TestClient(app)
    user = _firebase_user(RCA, providers)
    user.email_verified = email_verified
    with mock.patch(
        "routers.firebase_auth.auth.create_custom_token", return_value=b"link-token"
    ) as create_token:
        r = _login(client, user, providers[0])
        assert r.headers["location"] == "/login/sso/"
        page = client.get(r.headers["location"])
        has_token = 'window._anonymous_user_token = "link-token"' in page.text
        assert has_token == can_link
        if can_link:
            create_token.assert_called_once_with("uid-new")
        # the token is handed out once
        assert "link-token" not in client.get("/login/sso/").text


@pytest.mark.skipif(
    not settings.ENABLE_FIREBASE_AUTH, reason="Firebase auth is not enabled"
)
@pytest.mark.django_db(transaction=True)
def test_anonymous_sso_login_opens_existing_account_with_same_email():
    owner = AppUser.objects.create(
        uid="uid-old", email=RCA, is_anonymous=False, balance=0
    )
    anon = AppUser.objects.create(uid="uid-new", is_anonymous=True, balance=0)
    user = _firebase_user(RCA, ["oidc.rca"])
    r = _login(TestClient(app), user, "oidc.rca")
    assert r.status_code == 303, r.text
    assert r.headers["location"] != "/login/sso/"

    with mock.patch("app_users.models.auth.get_user", return_value=user):
        assert AppUser.objects.get_or_create_from_uid("uid-new") == (owner, False)
    owner.refresh_from_db()
    assert owner.uid == "uid-old" and owner.last_login_at
    # the anonymous user is kept, without the login
    anon.refresh_from_db()
    assert anon.is_anonymous and anon.uid == "uid-new-merged"


def _login(client, firebase_user, provider):
    with (
        mock.patch(
            "routers.firebase_auth.auth.verify_id_token",
            return_value=_claims(provider),
        ),
        mock.patch("routers.firebase_auth.auth.get_user", return_value=firebase_user),
        mock.patch(
            "routers.firebase_auth.auth.create_session_cookie", return_value="cookie"
        ),
    ):
        return client.post("/login/", data={"idToken": "x"}, follow_redirects=False)


def _claims(provider):
    return dict(
        uid="uid-new", auth_time=time(), firebase=dict(sign_in_provider=provider)
    )


def _firebase_user(email, providers, disabled=False):
    return mock.Mock(
        uid="uid-new",
        email=email,
        email_verified=True,
        disabled=disabled,
        provider_data=[
            mock.Mock(provider_id=provider_id, email=email) for provider_id in providers
        ],
    )
