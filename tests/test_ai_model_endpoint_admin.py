from unittest.mock import Mock

import pytest
from django.core.exceptions import ValidationError
from django.db.models.deletion import ProtectedError
from django.urls import reverse
from django.utils import timezone

from ai_models.models import AIModelEndpoint, AIModelSpec
from app_users.models import AppUser
from managed_secrets.models import ManagedSecret
from workspaces.models import Workspace

pytestmark = pytest.mark.django_db


def test_endpoint_admin_links_existing_secret_without_vault_access(
    admin_client, settings, monkeypatch
):
    settings.MIDDLEWARE = [
        mw for mw in settings.MIDDLEWARE if not mw.startswith("silk.")
    ]
    settings.STORAGES = settings.STORAGES | {
        "staticfiles": {
            "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"
        }
    }
    vault = Mock(side_effect=AssertionError("Admin should never access the vault"))
    monkeypatch.setattr("managed_secrets.models._get_az_secret_client", vault)
    owner = AppUser.objects.create(uid="owner", is_anonymous=False)
    team = Workspace.objects.create(name="Keys", created_by=owner)
    other = Workspace.objects.create(name="Other", created_by=owner)
    allowed = make_secret(team, "TEAM_MODEL_KEY")
    second = make_secret(other, "OTHER_TEAM_KEY")
    deleted = Workspace.objects.create(name="Deleted", created_by=owner)
    unavailable = make_secret(deleted, "DELETED_TEAM_KEY")
    Workspace.objects.filter(pk=deleted.pk).update(deleted=timezone.now())

    url = reverse("admin:ai_models_aimodelendpoint_add")
    page = admin_client.get(url)
    assert page.status_code == 200
    assert b'type="password"' not in page.content
    choices = admin_client.get(
        reverse("admin:autocomplete"),
        {
            "app_label": "ai_models",
            "model_name": "aimodelendpoint",
            "field_name": "api_key",
            "term": "KEY",
        },
    ).json()["results"]
    assert {item["id"] for item in choices} == {str(allowed.pk), str(second.pk)}
    data = {"name": "model API", "base_url": "https://example.org/v1"}
    assert admin_client.post(url, data | {"api_key": unavailable.pk}).status_code == 200
    assert not AIModelEndpoint.objects.exists()
    assert admin_client.post(url, data | {"api_key": allowed.pk}).status_code == 302
    endpoint = AIModelEndpoint.objects.get()
    assert endpoint.api_key_id == allowed.pk
    change_url = reverse("admin:ai_models_aimodelendpoint_change", args=[endpoint.pk])
    data.update(api_key=allowed.pk, base_url="https://example.org/v2")
    assert admin_client.post(change_url, data).status_code == 302
    endpoint.refresh_from_db()
    assert endpoint.base_url == data["base_url"]
    assert endpoint.api_key_id == allowed.pk
    with pytest.raises(ProtectedError):
        allowed.delete()
    vault.assert_not_called()


def test_spec_keeps_legacy_credentials_during_rollout():
    spec = AIModelSpec.objects.create(
        name="old",
        label="Old",
        model_id="test",
        category=AIModelSpec.Categories.llm,
        api_key="legacy",
        base_url="https://legacy.example.org",
    )
    assert spec.endpoint_id is None
    endpoint = AIModelEndpoint.objects.create(
        name="new", base_url="https://example.org/v1"
    )
    spec.endpoint = endpoint
    spec.save(update_fields=["endpoint"])
    spec.refresh_from_db()
    assert spec.api_key == "legacy"
    assert spec.base_url == "https://legacy.example.org"
    for name in ("api_key", "base_url"):
        field = AIModelSpec._meta.get_field(name)
        assert "Deprecated" in field.help_text and not field.editable
    with pytest.raises(ProtectedError):
        endpoint.delete()


@pytest.mark.parametrize(
    "url",
    [
        "http://example.org",
        "https://user:pwd@example.org",
        "https://example.org?key=abc",
        "https://example.org#fragment",
        "https://example.org:invalid",
    ],
)
def test_endpoint_rejects_insecure_urls(url):
    with pytest.raises(ValidationError):
        AIModelEndpoint(name="invalid", base_url=url).full_clean()


def make_secret(workspace, name):
    secret = ManagedSecret(
        workspace=workspace, name=name, created_by=workspace.created_by
    )
    secret.save()
    return secret
