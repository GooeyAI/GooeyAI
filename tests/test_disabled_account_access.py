import pytest

from api_keys.models import ApiKey
from app_users.models import AppUser
from auth.token_authentication import (
    DISABLED_ACCOUNT_ERROR_MESSAGE,
    AuthenticationError,
    authenticate_credentials,
)
from routers import firebase_auth
from workspaces.models import Workspace


@pytest.fixture
def owner(transactional_db):
    return AppUser.objects.create(uid="owner_uid", is_anonymous=False)


@pytest.fixture
def member(transactional_db):
    return AppUser.objects.create(uid="member_uid", is_anonymous=False)


@pytest.fixture
def team_workspace(owner):
    return Workspace.objects.create(created_by=owner, name="team")


def test_api_key_works_for_enabled_member(team_workspace, member):
    api_key, secret = ApiKey.objects.create_api_key(team_workspace, created_by=member)
    assert authenticate_credentials(secret) == api_key


def test_api_key_rejected_when_creator_is_disabled(team_workspace, member):
    _, secret = ApiKey.objects.create_api_key(team_workspace, created_by=member)
    member.is_disabled = True
    member.save()

    with pytest.raises(AuthenticationError) as exc_info:
        authenticate_credentials(secret)
    assert exc_info.value.detail == {"error": DISABLED_ACCOUNT_ERROR_MESSAGE}


def test_api_key_rejected_when_workspace_owner_is_disabled(
    team_workspace, owner, member
):
    _, secret = ApiKey.objects.create_api_key(team_workspace, created_by=member)
    owner.is_disabled = True
    owner.save()

    with pytest.raises(AuthenticationError):
        authenticate_credentials(secret)


def test_firebase_session_rejected_for_disabled_user(member, monkeypatch):
    monkeypatch.setattr(firebase_auth, "_verify_session_cookie", lambda _: member)
    session = {firebase_auth.FIREBASE_SESSION_COOKIE: "cookie"}
    assert firebase_auth.authenticate_session(session) == member

    member.is_disabled = True
    member.save()
    assert firebase_auth.authenticate_session(session) is None
    assert firebase_auth.FIREBASE_SESSION_COOKIE not in session
