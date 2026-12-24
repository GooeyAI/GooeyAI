from starlette.testclient import TestClient

import pytest
from server import app
from daras_ai_v2 import settings


client = TestClient(app)


@pytest.mark.skipif(
    not settings.ENABLE_FIREBASE_AUTH, reason="Firebase auth is not enabled"
)
def test_login_options_sso_link_encodes_next(transactional_db):
    r = client.get("/login/?next=/copilot/integrations")
    assert r.is_success, r.text
    assert 'href="/login/sso/?next=%2Fcopilot%2Fintegrations"' in r.text


@pytest.mark.skipif(
    not settings.ENABLE_FIREBASE_AUTH, reason="Firebase auth is not enabled"
)
def test_login_sso_return_link_encodes_next(transactional_db):
    r = client.get("/login/sso/?next=/copilot/integrations")
    assert r.is_success, r.text
    assert 'href="/login/?next=%2Fcopilot%2Fintegrations"' in r.text


@pytest.mark.skipif(
    not settings.ENABLE_FIREBASE_AUTH, reason="Firebase auth is not enabled"
)
def test_login_page_has_sso_domains_for_google_check(transactional_db):
    r = client.get("/login/")
    assert r.is_success, r.text
    assert 'window.SSO_EMAIL_DOMAINS = ["rca.ac.uk", "remitly.com"]' in r.text
    assert 'id="g_id_signin_login"' in r.text


@pytest.mark.skipif(
    not settings.ENABLE_FIREBASE_AUTH, reason="Firebase auth is not enabled"
)
def test_login_sso_explains_why_google_was_refused(transactional_db):
    message = "Your organization requires you to sign in via SSO"
    r = client.get("/login/sso/?sso_required=1&next=/copilot/")
    assert message in r.text
    assert 'href="/login/?next=%2Fcopilot%2F"' in r.text
    assert message not in client.get("/login/sso/").text
