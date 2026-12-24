from time import time
from unittest import mock

import pytest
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
FORM = dict(pendingToken="pending")
SIGNED_IN = dict(idToken="id-token")


def test_sso_is_linked_to_the_existing_login(transactional_db):
    r, idp, authentication = _login([_conflict(RCA, "oidc.rca"), SIGNED_IN])
    assert idp.call_args == mock.call("pending", link_to_uid="uid-old")
    assert authentication.call_args.args[1] == "id-token"


def test_sso_that_already_works_links_nothing(transactional_db):
    r, idp, authentication = _login([SIGNED_IN])
    idp.assert_called_once_with("pending")
    assert authentication.call_args.args[1] == "id-token"


def test_id_token_signs_in_directly(transactional_db):
    r, idp, authentication = _login([], form=dict(idToken="id-token"))
    idp.assert_not_called()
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
def test_nothing_is_linked_if_provider_does_not_own_the_email(
    transactional_db, email, provider
):
    r, idp, authentication = _login([_conflict(email, provider)])
    _assert_error(r, authentication)
    idp.assert_called_once_with("pending")


def test_nothing_is_linked_if_firebase_refuses_the_credential(transactional_db):
    r, idp, authentication = _login([dict(error=dict(message="INVALID"))])
    _assert_error(r, authentication)
    idp.assert_called_once_with("pending")


def test_disabled_login_is_refused(transactional_db):
    r, idp, authentication = _login([_conflict(RCA, "oidc.rca")], disabled=True)
    _assert_error(r, authentication)
    idp.assert_called_once_with("pending")


def test_failed_link_shows_an_error(transactional_db):
    r, idp, authentication = _login([_conflict(RCA, "oidc.rca")] * 2)
    _assert_error(r, authentication)
    assert idp.call_count == 2


def test_error_is_shown_on_the_sso_page(transactional_db):
    client = TestClient(app)
    with mock.patch.object(
        firebase_auth, "sign_in_with_pending_token", return_value={}
    ):
        r = client.post("/login/sso/?next=/copilot/", data=FORM)
    assert r.url.path == "/login/sso/"
    assert "Something went wrong. Please try again." in r.text
    assert "Something went wrong" not in client.get("/login/sso/").text


def test_link_signs_in_to_the_existing_login_first():
    with (
        mock.patch.object(firebase_auth, "call_firebase_auth_api") as api,
        mock.patch.object(
            firebase_auth.auth, "create_custom_token", return_value=b"custom"
        ) as create_custom_token,
    ):
        api.side_effect = [dict(idToken="old-login"), SIGNED_IN]
        data = firebase_auth.sign_in_with_pending_token(
            "pending", link_to_uid="uid-old"
        )
        assert data == SIGNED_IN
        create_custom_token.assert_called_once_with("uid-old")
        assert api.call_args.args[0] == "signInWithIdp"
        assert api.call_args.args[1]["idToken"] == "old-login"
        assert api.call_args.args[1]["pendingToken"] == "pending"

        # never falls back to a sign-in without the link
        api.reset_mock(side_effect=True)
        api.side_effect = [dict(error={})]
        data = firebase_auth.sign_in_with_pending_token(
            "pending", link_to_uid="uid-old"
        )
        assert "idToken" not in data
        assert api.call_count == 1


def test_new_sso_login_opens_the_existing_account(transactional_db):
    owner = AppUser.objects.create(
        uid="uid-deleted", email=RCA, is_anonymous=False, balance=0
    )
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
            "/login/sso/?next=/copilot/", data={"idToken": "x"}, follow_redirects=False
        )
        assert r.status_code == 303, r.text
        assert r.headers["location"] == "/copilot/"
        session = {firebase_auth.FIREBASE_SESSION_COOKIE: "c"}
        assert firebase_auth.authenticate_session(session) == owner


def _login(firebase_replies, *, disabled=False, form=FORM):
    old_login = mock.Mock(uid="uid-old", email=RCA, disabled=disabled)
    with (
        mock.patch.object(
            firebase_auth, "sign_in_with_pending_token", side_effect=firebase_replies
        ) as idp,
        mock.patch.object(
            firebase_auth.auth, "get_user_by_email", return_value=old_login
        ),
        mock.patch.object(
            firebase_auth, "authentication", return_value=PlainTextResponse("ok")
        ) as authentication,
    ):
        r = TestClient(app).post(
            "/login/sso/?next=/copilot/", data=form, follow_redirects=False
        )
    return r, idp, authentication


def _assert_error(r, authentication):
    authentication.assert_not_called()
    assert r.status_code == 303, r.text
    assert r.headers["location"] == "/login/sso/?next=%2Fcopilot%2F"


def _conflict(email, provider):
    return dict(needConfirmation=True, email=email, providerId=provider)
