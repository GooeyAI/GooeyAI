import uuid

import pytest
from starlette.requests import Request

from app_users.models import AppUser
from bots.models import SavedRun, Workflow
from daras_ai_v2 import settings
from widgets.history import _is_mine_only, _load_history
from workspaces.models import Workspace

Surface = SavedRun.Surface


@pytest.mark.parametrize(
    ("is_admin", "is_personal", "surface", "query", "mine_only"),
    [
        # members: Just me by default, and ?for=all only counts on the shared tabs
        (False, False, Surface.deployment, b"", True),
        (False, False, Surface.deployment, b"for=all", False),
        (False, False, Surface.tool_call, b"for=all", False),
        (False, False, Surface.api, b"for=all", False),
        (False, False, Surface.analysis, b"for=all", False),
        (False, False, Surface.export, b"for=all", False),
        (False, False, Surface.run, b"for=all", True),
        (False, False, Surface.builder_child, b"for=all", True),
        (False, False, Surface.bulk, b"for=all", True),
        # Gooey admins: every tab, still Just me by default
        (True, False, Surface.run, b"", True),
        (True, False, Surface.run, b"for=all", False),
        (True, False, Surface.internal, b"for=all", False),
        # a personal workspace has nobody else's runs to list
        (True, True, Surface.deployment, b"for=all", True),
    ],
)
def test_is_mine_only(monkeypatch, is_admin, is_personal, surface, query, mine_only):
    user = AppUser(uid="me", email="me@example.com")
    monkeypatch.setattr(settings, "ADMIN_EMAILS", [user.email] if is_admin else [])
    workspace = Workspace(is_personal=is_personal)

    assert _is_mine_only(user, workspace, surface, _request(query)) is mine_only


@pytest.mark.parametrize("mine_only", [True, False])
def test_load_history_lists_teammates_runs_only_when_asked(transactional_db, mine_only):
    me = AppUser.objects.create(uid="me", is_anonymous=False)
    teammate = AppUser.objects.create(uid="teammate", is_anonymous=False)
    team = Workspace.objects.create(name="Team", created_by=me)
    mine = _make_run(me, team)
    theirs = _make_run(teammate, team)

    cards, _ = _load_history(
        user=me,
        workspace=team,
        surface=Surface.run,
        workflow=None,
        mine_only=mine_only,
        request=_request(b""),
    )

    expected = [mine] if mine_only else [theirs, mine]
    assert [card.href for card in cards] == [sr.get_app_url() for sr in expected]


def _make_run(user: AppUser, workspace: Workspace) -> SavedRun:
    return SavedRun.objects.create(
        workflow=Workflow.VIDEO_BOTS,
        run_id=uuid.uuid4().hex,
        uid=user.uid,
        workspace=workspace,
    )


def _request(query: bytes) -> Request:
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/history/",
            "query_string": query,
            "headers": [],
            "scheme": "http",
            "server": ("testserver", 80),
        }
    )
