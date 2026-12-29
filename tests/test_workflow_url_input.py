from unittest import mock

import pytest

from bots.models import PublishedRun, SavedRun
from celeryapp.tasks import err_msg_for_exc
from daras_ai_v2 import workflow_url_input
from daras_ai_v2.exceptions import UserError
from daras_ai_v2.workflow_url_input import render_workflow_url_error, url_to_runs
from recipes.VideoBots import VideoBotsPage

RUN_MESSAGE = "This run was deleted or does not exist."
WORKFLOW_MESSAGE = "This workflow was deleted or does not exist."


@pytest.mark.django_db
@pytest.mark.parametrize(
    "query, not_found, message",
    [
        (dict(run_id="gone", uid="someone"), SavedRun.DoesNotExist, RUN_MESSAGE),
        (dict(example_id="gone"), PublishedRun.DoesNotExist, WORKFLOW_MESSAGE),
    ],
)
def test_missing_link_says_what_happened(query, not_found, message):
    # callers catch the model's DoesNotExist, so it must still match
    with pytest.raises(not_found) as exc:
        url_to_runs(VideoBotsPage.app_url(**query))

    assert isinstance(exc.value, UserError)
    # what a failed run shows, and its API status code
    assert err_msg_for_exc(exc.value) == message
    assert exc.value.status_code == 400

    with mock.patch.object(workflow_url_input.gui, "error") as error:
        render_workflow_url_error(exc.value)
    error.assert_called_once_with(message)


@pytest.mark.django_db
def test_existing_links_still_resolve():
    root = VideoBotsPage.get_root_pr()
    run = SavedRun.objects.create(
        workflow=VideoBotsPage.workflow, uid="someone", run_id="here"
    )

    assert url_to_runs(VideoBotsPage.app_url())[1:] == (root.saved_run, root)
    url = VideoBotsPage.app_url(run_id=run.run_id, uid=run.uid)
    assert url_to_runs(url)[1:] == (run, root)
