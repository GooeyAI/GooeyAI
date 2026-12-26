import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import gooey_gui as gui
import pytest
from gooey_gui.core.renderer import NestingCtx, RenderTreeNode

from app_users.models import AppUser
from managed_secrets.models import ManagedSecret
from managed_secrets.widgets import manage_secrets_table
from workspaces.models import Workspace

pytestmark = pytest.mark.django_db
VALUE = "synthetic-value-for-testing-only"
PREVIEW = "synthe...nly"


def test_secrets_table_shows_only_the_preview(vault, secret):
    # what the old show button used to send
    gui.session_state[f"secret:{secret.id}:show"] = True
    root = RenderTreeNode(name="root")
    with NestingCtx(root):
        manage_secrets_table(secret.workspace, secret.created_by)

    page = json.dumps(root.to_dict())
    assert PREVIEW in page
    assert VALUE not in page
    assert "fa-eye" not in page
    vault.get_secret.assert_not_called()


def test_preview_follows_the_value(vault, secret):
    updated_at = secret.updated_at
    secret.value = "short"
    secret.refresh_from_db()
    assert secret.preview == "****"
    # the Model API loads the new value when this changes
    assert secret.updated_at > updated_at


def test_older_secrets_get_a_preview_when_used(vault, secret):
    ManagedSecret.objects.update(preview="")
    secret = ManagedSecret.objects.get()
    secret.load_value()
    secret.refresh_from_db()
    assert secret.preview == PREVIEW


@pytest.fixture
def secret(vault):
    user = AppUser.objects.create(uid="secret_owner", is_anonymous=False)
    workspace = Workspace.objects.create(name="Keys", created_by=user)
    return ManagedSecret.objects.create(
        workspace=workspace, created_by=user, name="KEY", value=VALUE
    )


@pytest.fixture
def vault(monkeypatch):
    values = {}
    client = MagicMock()
    client.set_secret.side_effect = values.__setitem__
    client.get_secret.side_effect = lambda name: SimpleNamespace(value=values[name])
    monkeypatch.setattr("managed_secrets.models._get_az_secret_client", lambda: client)
    return client
