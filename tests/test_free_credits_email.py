from types import SimpleNamespace
from unittest import mock

import pytest

from app_users import models as app_users_models
from app_users.models import AppUser, canonicalize_email


@pytest.fixture
def firebase_auth_enabled():
    # the code reads daras_ai_v2.settings, not django.conf.settings
    with mock.patch.object(app_users_models.settings, "ENABLE_FIREBASE_AUTH", True):
        yield


def _mk(email: str, uid: str | None = None):
    return AppUser.objects.create(
        uid=uid or f"uid-{email}", email=email, balance=0, is_anonymous=False
    )


def test_canonicalize_email():
    assert canonicalize_email(None) is None
    assert canonicalize_email("") == ""
    assert canonicalize_email("D.Ra.Fc27+x@GoogleMail.com") == "drafc27@gmail.com"
    assert canonicalize_email("d.r.a.f.c@gmail.com") == "drafc@gmail.com"
    # dots and plus tags are significant elsewhere; only case is folded
    assert canonicalize_email("J.Doe+x@Hotmail.com") == "j.doe+x@hotmail.com"


@pytest.mark.django_db
def test_find_same_inbox_matches_gmail_aliases_of_canonical_row():
    user = _mk("drafc27super@gmail.com")
    for alias in (
        "drafc27super@gmail.com",
        "d.ra.fc.2.7su.p.e.r@gmail.com",
        "drafc27.su.p.er@googlemail.com",
        "DRAFC27SUPER@GoogleMail.com",
        "drafc27super+promo@gmail.com",
    ):
        assert AppUser.objects.find_same_inbox(alias) == user, alias
    # genuinely different inboxes
    assert AppUser.objects.find_same_inbox("drafc27supers@gmail.com") is None
    assert AppUser.objects.find_same_inbox("rafc27super@gmail.com") is None
    assert AppUser.objects.find_same_inbox(None) is None


@pytest.mark.django_db
def test_find_same_inbox_matches_legacy_row_by_exact_email_only():
    # rows created before canonicalization keep their dotted spelling: they
    # match the exact address as entered, but not other permutations
    user = _mk("d.ra.fc.2.7su.p.e.r@gmail.com")
    assert AppUser.objects.find_same_inbox("d.ra.fc.2.7su.p.e.r@gmail.com") == user
    assert AppUser.objects.find_same_inbox("drafc27super@gmail.com") is None


@pytest.mark.django_db
def test_find_same_inbox_does_not_dot_normalize_other_domains():
    user = _mk("j.doe@hotmail.com")
    assert AppUser.objects.find_same_inbox("j.doe@hotmail.com") == user
    assert AppUser.objects.find_same_inbox("jdoe@hotmail.com") is None


def _firebase_user(uid: str, email: str):
    return SimpleNamespace(
        uid=uid,
        email=email,
        disabled=False,
        display_name="",
        phone_number=None,
        photo_url=None,
        provider_data=[SimpleNamespace(provider_id="password")],
        user_metadata=SimpleNamespace(creation_timestamp=1_700_000_000_000),
    )


@pytest.mark.django_db
def test_get_or_create_from_uid_resolves_gmail_alias_to_existing_user(
    firebase_auth_enabled,
):
    existing = _mk("drafc27super@gmail.com", uid="uid-original")
    with mock.patch(
        "app_users.models.auth.get_user",
        return_value=_firebase_user("uid-alias", "d.r.a.f.c.27.super@googlemail.com"),
    ):
        user, created = AppUser.objects.get_or_create_from_uid("uid-alias")
    assert user == existing
    assert not created
    assert AppUser.objects.count() == 1


@pytest.mark.django_db
def test_get_or_create_from_uid_stores_canonical_email_for_new_user(
    firebase_auth_enabled,
):
    with (
        mock.patch(
            "app_users.models.auth.get_user",
            return_value=_firebase_user("uid-new", "New.Person@googlemail.com"),
        ),
        mock.patch(
            "app_users.models.Handle.create_default_for_workspace", return_value=None
        ),
    ):
        user, created = AppUser.objects.get_or_create_from_uid("uid-new")
    assert created
    assert user.email == "newperson@gmail.com"
    assert user.balance == app_users_models.settings.VERIFIED_EMAIL_USER_FREE_CREDITS


@pytest.mark.django_db
def test_get_or_create_from_uid_phone_only_user_has_no_email(firebase_auth_enabled):
    _mk("someone@gmail.com", uid="uid-someone")
    phone_user = _firebase_user("uid-phone", None)
    phone_user.phone_number = "+919999999999"
    phone_user.provider_data = [SimpleNamespace(provider_id="phone")]
    with (
        mock.patch("app_users.models.auth.get_user", return_value=phone_user),
        mock.patch(
            "app_users.models.Handle.create_default_for_workspace", return_value=None
        ),
    ):
        user, created = AppUser.objects.get_or_create_from_uid("uid-phone")
    assert created
    assert user.uid == "uid-phone"
    assert user.email is None
    assert AppUser.objects.count() == 2


@pytest.mark.django_db
def test_new_user_gets_no_free_credits_past_daily_limit(firebase_auth_enabled):
    with (
        mock.patch(
            "app_users.models.auth.get_user",
            return_value=_firebase_user("uid-new", "new.person@gmail.com"),
        ),
        mock.patch(
            "app_users.models.Handle.create_default_for_workspace", return_value=None
        ),
        mock.patch(
            "payments.credits.is_free_credits_daily_limit_reached", return_value=True
        ),
    ):
        user, created = AppUser.objects.get_or_create_from_uid("uid-new")
    assert created
    assert user.balance == 0
    assert user.get_or_create_personal_workspace()[0].balance == 0


@pytest.mark.django_db
@pytest.mark.parametrize("limit_reached", [False, True])
def test_anonymous_user_gets_no_free_credits_past_daily_limit(limit_reached):
    from routers import firebase_auth

    request = SimpleNamespace(session={})
    with (
        mock.patch.object(firebase_auth.settings, "ENABLE_FIREBASE_AUTH", True),
        mock.patch.object(
            firebase_auth.auth, "create_user", return_value=SimpleNamespace(uid="anon")
        ),
        mock.patch.object(
            firebase_auth,
            "is_free_credits_daily_limit_reached",
            return_value=limit_reached,
        ),
    ):
        user = firebase_auth.init_firebase_anonymous_user(request)
    if limit_reached:
        assert user.balance == 0
    else:
        assert user.balance == firebase_auth.settings.ANON_USER_FREE_CREDITS


@pytest.mark.django_db
@pytest.mark.parametrize(
    "provider_id, email, phone, expect_credits",
    [
        ("phone", None, "+48459000000", False),
        ("google.com", "new.person@example.com", None, True),
        ("password", "new.person@example.com", None, False),
    ],
)
def test_new_user_free_credits_by_provider(
    firebase_auth_enabled, provider_id, email, phone, expect_credits
):
    fb_user = _firebase_user("uid-new", email)
    fb_user.phone_number = phone
    fb_user.provider_data = [SimpleNamespace(provider_id=provider_id)]
    with (
        mock.patch("app_users.models.auth.get_user", return_value=fb_user),
        mock.patch(
            "app_users.models.Handle.create_default_for_workspace", return_value=None
        ),
        mock.patch(
            "payments.credits.is_free_credits_daily_limit_reached", return_value=False
        ),
    ):
        user, created = AppUser.objects.get_or_create_from_uid("uid-new")
    assert created
    expected = (
        app_users_models.settings.VERIFIED_EMAIL_USER_FREE_CREDITS
        if expect_credits
        else 0
    )
    assert user.balance == expected
    assert user.get_or_create_personal_workspace()[0].balance == expected


@pytest.mark.django_db
@pytest.mark.parametrize(
    "provider_id, email, expect_credits",
    [
        ("password", "new.person@icloud.com", False),
        ("password", "New.Person@ICloud.COM", False),
        ("password", "new.person@me.com", False),
        ("password", "new.person@mac.com", False),
        ("apple.com", "abc123@privaterelay.appleid.com", False),
        ("apple.com", "new.person@icloud.com", False),
        ("google.com", "new.person@icloud.com", False),
        ("password", "new.person@gmail.com", True),
        ("apple.com", "new.person@example.com", True),
    ],
)
def test_icloud_users_get_no_free_credits(
    firebase_auth_enabled, provider_id, email, expect_credits
):
    fb_user = _firebase_user("uid-new", email)
    fb_user.provider_data = [SimpleNamespace(provider_id=provider_id)]
    with (
        mock.patch("app_users.models.auth.get_user", return_value=fb_user),
        mock.patch(
            "app_users.models.Handle.create_default_for_workspace", return_value=None
        ),
        mock.patch(
            "payments.credits.is_free_credits_daily_limit_reached", return_value=False
        ),
    ):
        user, created = AppUser.objects.get_or_create_from_uid("uid-new")
    assert created
    expected = (
        app_users_models.settings.VERIFIED_EMAIL_USER_FREE_CREDITS
        if expect_credits
        else 0
    )
    assert user.balance == expected
    assert user.get_or_create_personal_workspace()[0].balance == expected
