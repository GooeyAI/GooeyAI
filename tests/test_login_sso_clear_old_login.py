from time import time
from unittest import mock

import pytest
from firebase_admin import auth
from starlette.testclient import TestClient

from app_users.models import AppUser
from daras_ai_v2 import settings
from routers import firebase_auth
from server import app

pytestmark = pytest.mark.skipif(
    not settings.ENABLE_FIREBASE_AUTH, reason="Firebase auth is not enabled"
)

RCA = "1234567@network.rca.ac.uk"
CREDENTIAL = dict(providerId="oidc.rca", pendingToken="pending")


def test_old_login_is_deleted_when_sso_vouches_for_its_email(transactional_db):
    r, delete_user = _clear_old_login(_conflict(RCA, "oidc.rca"))
    assert r.status_code == 200, r.text
    delete_user.assert_called_once_with("uid-old")


@pytest.mark.parametrize(
    "email,provider",
    [
        ("someone@gmail.com", "oidc.rca"),
        ("x@remitly.com", "oidc.rca"),
        (RCA, "saml.remitly"),
        (RCA, "google.com"),
        (None, "oidc.rca"),
        (RCA, None),
    ],
)
def test_old_login_is_kept_if_provider_does_not_own_the_email(
    transactional_db, email, provider
):
    r, delete_user = _clear_old_login(_conflict(email, provider))
    assert r.status_code == 403, r.text
    delete_user.assert_not_called()


def test_old_login_is_kept_if_firebase_refuses_the_credential(transactional_db):
    r, delete_user = _clear_old_login(dict(error={}), ok=False)
    assert r.status_code == 401, r.text
    delete_user.assert_not_called()


def test_old_login_is_kept_if_sso_already_works(transactional_db):
    r, delete_user = _clear_old_login(dict(email=RCA, providerId="oidc.rca"))
    assert r.status_code == 200, r.text
    delete_user.assert_not_called()


def test_disabled_login_is_kept(transactional_db):
    r, delete_user = _clear_old_login(_conflict(RCA, "oidc.rca"), disabled=True)
    assert r.status_code == 403, r.text
    assert "disabled" in r.json()["error"]
    delete_user.assert_not_called()


def test_old_login_already_gone(transactional_db):
    with mock.patch.object(
        firebase_auth.auth, "delete_user", side_effect=auth.UserNotFoundError("gone")
    ):
        r = _post(_conflict(RCA, "oidc.rca"))
    assert r.status_code == 200, r.text


def test_credential_is_sent_to_firebase():
    with (
        mock.patch.object(firebase_auth.settings, "FIREBASE_CONFIG", '{"apiKey": "k"}'),
        mock.patch.object(firebase_auth.requests, "post") as post,
    ):
        firebase_auth.verify_idp_credential(CREDENTIAL)
        assert post.call_args.kwargs["json"]["pendingToken"] == "pending"
        firebase_auth.verify_idp_credential(
            dict(providerId="oidc.rca", oauthIdToken="a+b", nonce="n")
        )
        assert (
            post.call_args.kwargs["json"]["postBody"]
            == "providerId=oidc.rca&id_token=a%2Bb&nonce=n"
        )


def test_anonymous_visitor_signs_in_to_their_existing_account(transactional_db):
    owner = AppUser.objects.create(
        uid="uid-deleted", email=RCA, is_anonymous=False, balance=0
    )
    anon = AppUser.objects.create(uid="uid-new", is_anonymous=True, balance=0)
    claims = dict(
        uid="uid-new", auth_time=time(), firebase=dict(sign_in_provider="oidc.rca")
    )
    firebase_user = mock.Mock(
        uid="uid-new",
        email=RCA,
        email_verified=False,
        disabled=False,
        provider_data=[mock.Mock(provider_id="oidc.rca", email=RCA)],
    )
    with (
        mock.patch.object(firebase_auth.auth, "verify_id_token", return_value=claims),
        mock.patch.object(firebase_auth.auth, "get_user", return_value=firebase_user),
        mock.patch.object(
            firebase_auth.auth, "create_session_cookie", return_value="c"
        ),
        mock.patch.object(
            firebase_auth.auth, "verify_session_cookie", return_value=claims
        ),
    ):
        r = TestClient(app).post(
            "/login/?next=/copilot/", data={"idToken": "x"}, follow_redirects=False
        )
        assert r.status_code == 303, r.text
        assert r.headers["location"] == "/copilot/"
        session = {firebase_auth.FIREBASE_SESSION_COOKIE: "c"}
        assert firebase_auth.authenticate_session(session) == owner
    owner.refresh_from_db()
    assert owner.last_login_at
    anon.refresh_from_db()
    assert anon.is_anonymous and anon.uid == "uid-new-merged"


def _clear_old_login(data, *, ok=True, disabled=False):
    with mock.patch.object(firebase_auth.auth, "delete_user") as delete_user:
        return _post(data, ok=ok, disabled=disabled), delete_user


def _post(data, *, ok=True, disabled=False):
    old_login = mock.Mock(uid="uid-old", email=RCA, disabled=disabled)
    response = mock.Mock(ok=ok, status_code=200 if ok else 400)
    response.json.return_value = data
    with (
        mock.patch.object(
            firebase_auth, "verify_idp_credential", return_value=response
        ),
        mock.patch.object(
            firebase_auth.auth, "get_user_by_email", return_value=old_login
        ),
    ):
        return TestClient(app).post("/__/login/sso/clear-old-login/", json=CREDENTIAL)


def _conflict(email, provider):
    return dict(needConfirmation=True, email=email, providerId=provider)
