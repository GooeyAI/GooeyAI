import json
from time import time
from unittest import mock

import pytest
from firebase_admin import auth
from starlette.responses import PlainTextResponse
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
FORM = dict(credential=json.dumps(CREDENTIAL))
SIGNED_IN = dict(idToken="id-token")


def test_old_login_is_deleted_and_sso_retried(transactional_db):
    r, delete_user, authentication = _login([_conflict(RCA, "oidc.rca"), SIGNED_IN])
    delete_user.assert_called_once_with("uid-old")
    assert authentication.call_args.args[1] == "id-token"


def test_sso_that_already_works_deletes_nothing(transactional_db):
    r, delete_user, authentication = _login([SIGNED_IN])
    delete_user.assert_not_called()
    assert authentication.call_args.args[1] == "id-token"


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
    r, delete_user, authentication = _login([_conflict(email, provider)])
    _assert_error(r, authentication)
    delete_user.assert_not_called()


def test_old_login_is_kept_if_firebase_refuses_the_credential(transactional_db):
    r, delete_user, authentication = _login([dict(error=dict(message="INVALID"))])
    _assert_error(r, authentication)
    delete_user.assert_not_called()


def test_disabled_login_is_kept(transactional_db):
    r, delete_user, authentication = _login([_conflict(RCA, "oidc.rca")], disabled=True)
    _assert_error(r, authentication)
    delete_user.assert_not_called()


def test_old_login_already_gone(transactional_db):
    r, delete_user, authentication = _login(
        [_conflict(RCA, "oidc.rca"), SIGNED_IN],
        delete_error=auth.UserNotFoundError("gone"),
    )
    authentication.assert_called_once()


def test_failed_retry_shows_an_error(transactional_db):
    r, delete_user, authentication = _login([_conflict(RCA, "oidc.rca")] * 2)
    _assert_error(r, authentication)
    delete_user.assert_called_once()


def test_error_is_shown_on_the_sso_page(transactional_db):
    client = TestClient(app)
    with mock.patch.object(firebase_auth, "sign_in_with_idp", return_value={}):
        r = client.post("/login/sso/?next=/copilot/", data=FORM)
    assert r.url.path == "/login/sso/"
    assert "Something went wrong. Please try again." in r.text
    assert "Something went wrong" not in client.get("/login/sso/").text


def test_credential_is_sent_to_firebase():
    with (
        mock.patch.object(firebase_auth.settings, "FIREBASE_CONFIG", '{"apiKey": "k"}'),
        mock.patch.object(firebase_auth.requests, "post") as post,
    ):
        firebase_auth.sign_in_with_idp(CREDENTIAL)
        assert post.call_args.kwargs["json"]["pendingToken"] == "pending"
        firebase_auth.sign_in_with_idp(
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


def _login(firebase_replies, *, disabled=False, delete_error=None):
    old_login = mock.Mock(uid="uid-old", email=RCA, disabled=disabled)
    with (
        mock.patch.object(
            firebase_auth, "sign_in_with_idp", side_effect=firebase_replies
        ),
        mock.patch.object(
            firebase_auth.auth, "get_user_by_email", return_value=old_login
        ),
        mock.patch.object(
            firebase_auth.auth, "delete_user", side_effect=delete_error
        ) as delete_user,
        mock.patch.object(
            firebase_auth, "authentication", return_value=PlainTextResponse("ok")
        ) as authentication,
    ):
        r = TestClient(app).post(
            "/login/sso/?next=/copilot/", data=FORM, follow_redirects=False
        )
    return r, delete_user, authentication


def _assert_error(r, authentication):
    authentication.assert_not_called()
    assert r.status_code == 303, r.text
    assert r.headers["location"] == "/login/sso/?next=%2Fcopilot%2F"


def _conflict(email, provider):
    return dict(needConfirmation=True, email=email, providerId=provider)
