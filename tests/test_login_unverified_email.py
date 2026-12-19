from time import time
from unittest import mock

import pytest
from starlette.testclient import TestClient

from app_users.models import AppUser, is_firebase_user_allowed
from daras_ai_v2 import settings
from routers.firebase_auth import (
    FIREBASE_SESSION_COOKIE,
    authenticate_session,
    refused_account_login_error,
)
from server import app

RCA = "1234567@network.rca.ac.uk"


def test_refused_account_login_error():
    # an unverified email is refused, whatever the provider
    assert refused_account_login_error(_firebase_user())
    assert refused_account_login_error(
        _firebase_user(providers=[("github.com", "someone@dara.network")])
    )
    # verified email (email link, Google) is fine
    assert refused_account_login_error(_firebase_user(email_verified=True)) is None
    # they're sent back to how they first signed up, or the login page's
    # "Sign in with email" button (its link verifies the email if they own the inbox)
    error = refused_account_login_error(_firebase_user())
    assert "the method you first used" in error
    assert "Sign in with email" in error
    # disabled accounts get their own message, with or without an email
    for user in [
        _firebase_user(email_verified=True, disabled=True),
        _firebase_user(email=None, providers=[], disabled=True),
    ]:
        assert "has been disabled" in refused_account_login_error(user)
    # phone sign-ins have no email
    assert refused_account_login_error(_firebase_user(email=None, providers=[])) is None


def test_sso_provider_email_trusted_for_its_domains():
    # Entra sends no email_verified; trust the provider's own domains
    for email in [RCA, "prof@rca.ac.uk", "x@RCA.AC.UK"]:
        user = _firebase_user(email=email, providers=[("oidc.rca", email)])
        assert refused_account_login_error(user) is None, email
    # but not other domains, or lookalikes
    for email in ["someone@dara.network", "x@evilrca.ac.uk", "x@rca.ac.uk.evil.com"]:
        user = _firebase_user(email=email, providers=[("oidc.rca", email)])
        assert refused_account_login_error(user), email


def test_firebase_email_trusted_from_sso_provider_domain():
    # Entra leaves email_verified false; RCA vouches for its own domain
    assert is_firebase_user_allowed(
        _firebase_user(email=RCA, providers=[("oidc.rca", RCA)])
    )
    # but not when the RCA identity asserted a different address than the account's
    assert not is_firebase_user_allowed(
        _firebase_user(
            email=RCA, providers=[("password", RCA), ("oidc.rca", "other@rca.ac.uk")]
        )
    )
    # nor for an address outside RCA's domains
    assert not is_firebase_user_allowed(
        _firebase_user(
            email="ceo@dara.network", providers=[("oidc.rca", "ceo@dara.network")]
        )
    )
    # nor for RCA's domain through a provider that doesn't own it
    assert not is_firebase_user_allowed(
        _firebase_user(email=RCA, providers=[("password", RCA)])
    )
    assert not is_firebase_user_allowed(
        _firebase_user(email=RCA, providers=[("saml.remitly", RCA)])
    )
    # Remitly's SAML vouches for remitly.com
    remitly = "someone@remitly.com"
    assert is_firebase_user_allowed(
        _firebase_user(email=remitly, providers=[("saml.remitly", remitly)])
    )
    assert is_firebase_user_allowed(_firebase_user(email_verified=True))
    # disabled accounts are never allowed, verified or not
    assert not is_firebase_user_allowed(
        _firebase_user(email_verified=True, disabled=True)
    )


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
        mock.patch(
            "routers.firebase_auth.auth.get_user", return_value=_firebase_user()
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
        mock.patch(
            "routers.firebase_auth.auth.get_user",
            return_value=_firebase_user(uid="uid-old"),
        ),
        mock.patch("routers.firebase_auth.auth.create_session_cookie") as create_cookie,
    ):
        r = client.post("/login/", data={"idToken": "x"}, follow_redirects=False)
        assert r.status_code == 303, r.text
        create_cookie.assert_not_called()
    assert "firebase_session" not in client.cookies


@pytest.mark.skipif(
    not settings.ENABLE_FIREBASE_AUTH, reason="Firebase auth is not enabled"
)
@pytest.mark.django_db(transaction=True)
def test_rca_login_into_unverified_account_of_another_address_is_refused():
    # someone in RCA's directory signs up victim@ with a password (unverified),
    # links their own RCA login, then signs in through RCA. The token only says
    # "oidc.rca" + the account's email; the account record shows RCA vouched
    # for a different address, so the victim's existing account stays safe.
    victim = "victim@network.rca.ac.uk"
    AppUser.objects.create(
        uid="uid-victim", email=victim, is_anonymous=False, balance=0
    )
    client = TestClient(app)
    with (
        mock.patch(
            "routers.firebase_auth.auth.verify_id_token",
            return_value=_claims(uid="uid-attacker", provider="oidc.rca", email=victim),
        ),
        mock.patch(
            "routers.firebase_auth.auth.get_user",
            return_value=_firebase_user(
                uid="uid-attacker",
                email=victim,
                providers=[
                    ("password", victim),
                    ("oidc.rca", "attacker@network.rca.ac.uk"),
                ],
            ),
        ),
        mock.patch("routers.firebase_auth.auth.create_session_cookie") as create_cookie,
    ):
        r = client.post("/login/", data={"idToken": "x"}, follow_redirects=False)
        assert r.status_code == 303, r.text
        create_cookie.assert_not_called()
    assert "firebase_session" not in client.cookies


@pytest.mark.skipif(
    not settings.ENABLE_FIREBASE_AUTH, reason="Firebase auth is not enabled"
)
@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize(
    "firebase_user_kwargs",
    [dict(), dict(email_verified=True, disabled=True)],
    ids=["unverified", "disabled"],
)
def test_session_cookie_of_refused_account_creates_no_user(firebase_user_kwargs):
    firebase_user = _firebase_user(**firebase_user_kwargs)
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


@pytest.mark.skipif(
    not settings.ENABLE_FIREBASE_AUTH, reason="Firebase auth is not enabled"
)
@pytest.mark.django_db(transaction=True)
def test_session_cookie_of_new_rca_user_creates_user():
    session = {FIREBASE_SESSION_COOKIE: "x"}
    with (
        mock.patch(
            "routers.firebase_auth.auth.verify_session_cookie",
            return_value=_claims(provider="oidc.rca", email=RCA),
        ),
        mock.patch(
            "app_users.models.auth.get_user",
            return_value=_firebase_user(email=RCA, providers=[("oidc.rca", RCA)]),
        ),
    ):
        user = authenticate_session(session)
    assert user and user.uid == "uid-new" and user.email == RCA


@pytest.mark.skipif(
    not settings.ENABLE_FIREBASE_AUTH, reason="Firebase auth is not enabled"
)
@pytest.mark.django_db(transaction=True)
def test_session_cookie_of_untrusted_account_is_not_matched_by_email():
    # even if a session cookie for an untrusted account got through, it must
    # never be matched to someone else's existing account by email
    victim = "victim@network.rca.ac.uk"
    AppUser.objects.create(
        uid="uid-victim", email=victim, is_anonymous=False, balance=0
    )
    session = {FIREBASE_SESSION_COOKIE: "x"}
    with (
        mock.patch(
            "routers.firebase_auth.auth.verify_session_cookie",
            return_value=_claims(uid="uid-attacker", provider="oidc.rca", email=victim),
        ),
        mock.patch(
            "app_users.models.auth.get_user",
            return_value=_firebase_user(
                uid="uid-attacker",
                email=victim,
                providers=[
                    ("password", victim),
                    ("oidc.rca", "attacker@network.rca.ac.uk"),
                ],
            ),
        ),
    ):
        assert authenticate_session(session) is None
    assert FIREBASE_SESSION_COOKIE not in session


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


def _firebase_user(
    uid="uid-new",
    email_verified=False,
    disabled=False,
    email="someone@dara.network",
    providers=None,
):
    if providers is None:
        providers = [("password", email)]
    return mock.Mock(
        uid=uid,
        email=email,
        email_verified=email_verified,
        disabled=disabled,
        display_name="Someone",
        phone_number=None,
        photo_url=None,
        user_metadata=mock.Mock(creation_timestamp=time() * 1000),
        provider_data=[
            mock.Mock(provider_id=provider_id, email=provider_email)
            for provider_id, provider_email in providers
        ],
    )
