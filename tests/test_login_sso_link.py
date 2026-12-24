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
    r, link, authentication = _login(_conflict(RCA, "oidc.rca"), linked=SIGNED_IN)
    assert link.call_args.args[0] == "pending"
    assert link.call_args.args[1].uid == "uid-old"
    assert authentication.call_args.args[1] == "id-token"


def test_sso_that_already_works_links_nothing(transactional_db):
    r, link, authentication = _login(SIGNED_IN)
    link.assert_not_called()
    assert authentication.call_args.args[1] == "id-token"


def test_id_token_signs_in_directly(transactional_db):
    r, link, authentication = _login({}, form=dict(idToken="id-token"))
    link.assert_not_called()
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
    r, link, authentication = _login(_conflict(email, provider))
    _assert_error(r, authentication)
    link.assert_not_called()


def test_nothing_is_linked_if_firebase_refuses_the_credential(transactional_db):
    r, link, authentication = _login(dict(error=dict(message="INVALID")))
    _assert_error(r, authentication)
    link.assert_not_called()


def test_disabled_login_is_refused(transactional_db):
    r, link, authentication = _login(_conflict(RCA, "oidc.rca"), disabled=True)
    _assert_error(r, authentication)
    link.assert_not_called()


def test_failed_link_shows_an_error(transactional_db):
    r, link, authentication = _login(_conflict(RCA, "oidc.rca"), linked=dict(error={}))
    _assert_error(r, authentication)
    link.assert_called_once()


def test_error_is_shown_on_the_sso_page(transactional_db):
    client = TestClient(app)
    with mock.patch.object(firebase_auth, "call_firebase_auth_api", return_value={}):
        r = client.post("/login/sso/?next=/copilot/", data=FORM)
    assert r.url.path == "/login/sso/"
    assert "Something went wrong. Please try again." in r.text
    assert "Something went wrong" not in client.get("/login/sso/").text


def test_link_signs_in_to_the_existing_login_first():
    data, api, fb = _link(_old_login(), [dict(idToken="old-login"), SIGNED_IN])
    assert data == SIGNED_IN
    fb.create_custom_token.assert_called_once_with("uid-old")
    assert api.call_args.args[0] == "signInWithIdp"
    assert api.call_args.args[1]["idToken"] == "old-login"
    assert api.call_args.args[1]["pendingToken"] == "pending"


def test_link_never_falls_back_to_a_sign_in_without_it():
    data, api, fb = _link(_old_login(), [dict(error={})])
    assert "idToken" not in data
    assert api.call_count == 1


def test_link_keeps_the_sign_in_methods_of_a_verified_login():
    data, api, fb = _link(_old_login(["google.com"]), [SIGNED_IN, SIGNED_IN])
    fb.update_user.assert_not_called()
    fb.revoke_refresh_tokens.assert_not_called()


def test_link_locks_out_whoever_created_an_unverified_login():
    login = _old_login(["password", "google.com"], email_verified=False)
    data, api, fb = _link(login, [SIGNED_IN, SIGNED_IN])
    assert [c[0] for c in fb.method_calls] == [
        "update_user",
        "revoke_refresh_tokens",
        "create_custom_token",
    ]
    fb.update_user.assert_called_once_with(
        "uid-old", providers_to_delete=["password", "google.com"]
    )


def test_link_to_an_unverified_login_with_no_sign_in_methods():
    data, api, fb = _link(_old_login(email_verified=False), [SIGNED_IN, SIGNED_IN])
    assert data == SIGNED_IN
    fb.update_user.assert_not_called()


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


def _login(firebase_reply, *, linked=None, disabled=False, form=FORM):
    with (
        mock.patch.object(
            firebase_auth, "call_firebase_auth_api", return_value=firebase_reply
        ),
        mock.patch.object(
            firebase_auth, "link_sso_to_login", return_value=linked
        ) as link,
        mock.patch.object(
            firebase_auth.auth,
            "get_user_by_email",
            return_value=_old_login(disabled=disabled),
        ),
        mock.patch.object(
            firebase_auth, "authentication", return_value=PlainTextResponse("ok")
        ) as authentication,
    ):
        r = TestClient(app).post(
            "/login/sso/?next=/copilot/", data=form, follow_redirects=False
        )
    return r, link, authentication


def _link(login, firebase_replies):
    with (
        mock.patch.object(
            firebase_auth, "call_firebase_auth_api", side_effect=firebase_replies
        ) as api,
        mock.patch.object(firebase_auth, "auth") as fb,
    ):
        fb.create_custom_token.return_value = b"custom"
        data = firebase_auth.link_sso_to_login("pending", login)
    return data, api, fb


def _old_login(providers=(), *, email_verified=True, disabled=False):
    return mock.Mock(
        uid="uid-old",
        email=RCA,
        email_verified=email_verified,
        disabled=disabled,
        provider_data=[mock.Mock(provider_id=p) for p in providers],
    )


def _assert_error(r, authentication):
    authentication.assert_not_called()
    assert r.status_code == 303, r.text
    assert r.headers["location"] == "/login/sso/?next=%2Fcopilot%2F"


def _conflict(email, provider):
    return dict(needConfirmation=True, email=email, providerId=provider)
