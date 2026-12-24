import queue
import typing
from collections import defaultdict
from contextlib import contextmanager
from functools import wraps
from unittest.mock import patch

import pytest

from auth import auth_backend
from bots.models import (
    PublishedRun,
    SavedRun,
    WorkflowAccessLevel,
    get_default_published_run_workspace,
)
from celeryapp import app
from daras_ai_v2.base import BasePage, StateKeys
from daras_ai_v2.crypto import get_random_doc_id
from daras_ai_v2.send_email import pytest_outbox
from workspaces.models import Workspace


def flaky(fn):
    max_tries = 5

    @wraps(fn)
    def wrapper(*args, **kwargs):
        for i in range(max_tries):
            try:
                return fn(*args, **kwargs)
            except Exception:
                if i == max_tries - 1:
                    raise

    return wrapper


@pytest.fixture
def make_example(force_authentication):
    """Save a published run of a workflow with the given state."""

    def make(
        page_cls: type[BasePage], state: dict, published_run_id: str | None = None
    ) -> PublishedRun:
        workspace = Workspace.objects.get(id=get_default_published_run_workspace())
        sr = SavedRun.objects.create(
            workflow=page_cls.workflow,
            run_id=get_random_doc_id(),
            uid=force_authentication.uid,
            workspace=workspace,
            state=state,
        )
        return PublishedRun.objects.create_with_version(
            workflow=page_cls.workflow,
            published_run_id=published_run_id or get_random_doc_id(),
            saved_run=sr,
            user=force_authentication,
            workspace=workspace,
            title="Test example",
            public_access=WorkflowAccessLevel.FIND_AND_VIEW,
        )

    return make


@pytest.fixture
def force_authentication():
    with (
        auth_backend.force_authentication() as user,
        patch("daras_ai_v2.settings.ADMIN_EMAILS", [user.email]),
    ):
        yield user


app.conf.task_always_eager = True

redis_qs = defaultdict(queue.Queue)


@pytest.fixture
def mock_celery_tasks():
    with (
        patch("celeryapp.tasks.runner_task", _mock_runner_task),
        patch("celeryapp.tasks.post_runner_tasks", _mock_post_runner_tasks),
        patch("gooey_gui.realtime_subscribe", _mock_realtime_subscribe),
    ):
        yield


@app.task
def _mock_runner_task(
    *, page_cls: typing.Type[BasePage], run_id: str, uid: str, **kwargs
):
    sr = page_cls.get_sr_from_ids(run_id, uid)
    # answer like the example this was run from, keeping the params of the request
    outputs = page_cls.ResponseModel.model_fields.keys() & sr.parent.state.keys()
    sr.set(
        sr.to_dict()
        | {field: sr.parent.state[field] for field in outputs}
        | {StateKeys.run_status: None, StateKeys.run_time: 1}
    )
    channel = page_cls.realtime_channel_name(run_id, uid)
    _mock_realtime_push(channel, sr.to_dict())


@app.task
def _mock_post_runner_tasks(*args, **kwargs):
    pass


def _mock_realtime_push(channel, value):
    redis_qs[channel].put(value)


@contextmanager
def _mock_realtime_subscribe(channel: str):
    def iterq():
        while True:
            yield redis_qs[channel].get()

    yield iterq()


@pytest.fixture(autouse=True)
def clear_pytest_outbox():
    pytest_outbox.clear()


@pytest.fixture(scope="session", autouse=True)
def patch_django_supports_color():
    from django.core.management.base import OutputWrapper

    with (
        patch("django.core.management.color.supports_color", return_value=False),
        patch.object(OutputWrapper, "isatty", _safe_django_output_isatty),
    ):
        yield


def _safe_django_output_isatty(self):
    try:
        return hasattr(self._out, "isatty") and self._out.isatty()
    except ValueError:
        return False
