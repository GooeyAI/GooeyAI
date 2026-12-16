from unittest.mock import PropertyMock, patch

import gooey_gui as gui
import pandas as pd
import pytest

from bots.models import SavedRun
from daras_ai_v2.crypto import get_random_doc_id
from recipes.BulkRunner import (
    RESUME_FROM_KEY,
    RESUME_KEY,
    BulkRunnerPage,
    load_successful_sub_run,
)
from recipes.TextToSpeech import TextToSpeechPage
from widgets.bulk_progress_display import render_bulk_runner_progress

ROWS = ["first", "second", "third"]


def test_retry_runs_only_failed_sub_runs(bulk_run):
    prev_sr, submitted = bulk_run(failing={"second"})
    assert submitted == ROWS
    assert prev_sr.state["bulk_progress"]["failed_unit_runs"] == 1
    assert prev_sr.state["bulk_progress"]["credits_used"] == 30

    sr, submitted = bulk_run(resume_from=prev_sr)

    assert submitted == ["second"]
    prev_urls = prev_sr.state["sub_run_urls"]
    urls = sr.state["sub_run_urls"]
    assert len(urls) == 3
    assert [urls[0], urls[2]] == [prev_urls[0], prev_urls[2]]
    assert urls[1] != prev_urls[1]
    progress = sr.state["bulk_progress"]
    assert progress["completed_unit_runs"] == 3
    assert progress["failed_unit_runs"] == 0
    # only the sub run that ran again is charged for
    assert progress["credits_used"] == 10


def test_resume_runs_what_a_stopped_run_never_reached(bulk_run):
    prev_sr, _ = bulk_run(stop_after=1)
    assert len(prev_sr.state["sub_run_urls"]) == 1

    sr, submitted = bulk_run(resume_from=prev_sr)

    assert submitted == ["second", "third"]
    assert sr.state["sub_run_urls"][0] == prev_sr.state["sub_run_urls"][0]


def test_stopping_a_retry_keeps_successes_it_did_not_reach(bulk_run):
    first_sr, _ = bulk_run(failing={"first"})
    stopped_sr, _ = bulk_run(resume_from=first_sr, stop_after=0)

    _, submitted = bulk_run(resume_from=stopped_sr)

    assert submitted == ["first"]


def test_changed_sheet_size_reruns_everything(bulk_run):
    prev_sr, _ = bulk_run()

    _, submitted = bulk_run(resume_from=prev_sr, rows=[*ROWS, "fourth"])

    assert submitted == [*ROWS, "fourth"]


def test_resuming_a_run_without_sub_run_urls_reruns_everything(bulk_run):
    prev_sr, _ = bulk_run()
    del prev_sr.state["sub_run_urls"]
    prev_sr.save()

    _, submitted = bulk_run(resume_from=prev_sr)

    assert submitted == ROWS


def test_load_successful_sub_run(root_run_url, force_authentication):
    user = force_authentication
    ok = _create_sub_run(user)
    unusable = [
        _create_sub_run(user, error_msg="boom"),
        _create_sub_run(user, run_status="Running..."),
        _create_sub_run(user, is_cancelled=True),
        _create_sub_run(user),
    ]
    urls = [sr.get_app_url() for sr in [ok, *unusable]]
    unusable[-1].delete()

    assert load_successful_sub_run(urls, 0) == ok
    for ix in range(1, len(urls) + 1):
        assert load_successful_sub_run(urls, ix) is None


def test_resume_ignores_unsaved_form_edits(root_run_url, force_authentication):
    user = force_authentication
    prev_sr = SavedRun.objects.create(
        workflow=BulkRunnerPage.workflow,
        uid=user.uid,
        run_id=get_random_doc_id(),
        state={"documents": ["https://example.com/saved.csv"]},
    )
    gui.set_session_state(
        {
            "documents": ["https://example.com/edited.csv"],
            "eval_urls": ["https://example.com/added-later"],
        }
    )
    page = BulkRunnerPage(user=user)
    with (
        patch.object(
            BulkRunnerPage,
            "current_sr",
            new_callable=PropertyMock,
            return_value=prev_sr,
        ),
        patch.object(BulkRunnerPage, "submit_and_redirect") as submit,
    ):
        page.resume_bulk_run()

    assert gui.session_state["documents"] == ["https://example.com/saved.csv"]
    assert "eval_urls" not in gui.session_state
    submit.assert_called_once_with(
        unsaved_state={RESUME_FROM_KEY: prev_sr.get_app_url()}
    )


@pytest.mark.parametrize(
    "sub_run_urls, resume_key",
    [(None, None), (["https://example.com/run"], RESUME_KEY)],
)
def test_resume_is_only_offered_for_runs_that_saved_sub_runs(sub_run_urls, resume_key):
    # progress saved before failed runs were counted
    state = {
        "run_time": 5,
        "bulk_progress": {"completed_unit_runs": 1, "total_unit_runs": 3},
    }
    if sub_run_urls:
        state["sub_run_urls"] = sub_run_urls
    gui.set_session_state(state)

    with patch("gooey_gui.model_component") as component:
        render_bulk_runner_progress(is_cancelled=True, resume_key=RESUME_KEY)

    props = component.call_args.args[0]
    assert props.resume_key == resume_key
    assert props.snapshot.failed_unit_runs == 0


@pytest.fixture
def root_run_url(transactional_db) -> str:
    # before force_authentication, which renames the default workspace's owner
    BulkRunnerPage.get_root_pr()
    return TextToSpeechPage.get_root_pr().get_app_url()


@pytest.fixture
def bulk_run(root_run_url, force_authentication):
    """Runs the bulk runner with the sub runs and uploads stubbed out."""
    user = force_authentication
    workspace, _ = user.get_or_create_personal_workspace()
    request = BulkRunnerPage.RequestModel(
        documents=["https://example.com/input.csv"],
        run_urls=[root_run_url],
        input_columns={"text_prompt": "text"},
        output_columns={"audio_url": "audio"},
    )

    def run(
        *,
        rows: list[str] = ROWS,
        failing: set[str] = frozenset(),
        resume_from: SavedRun | None = None,
        stop_after: int | None = None,
    ) -> tuple[SavedRun, list[str]]:
        submitted = []

        def submit_api_call(self, *, request_body, **kwargs):
            text = request_body["text_prompt"]
            submitted.append(text)
            error_msg = "boom" if text in failing else ""
            return None, _create_sub_run(user, error_msg=error_msg)

        unsaved_state = {}
        if resume_from:
            unsaved_state[RESUME_FROM_KEY] = resume_from.get_app_url()
        gui.set_session_state(unsaved_state)

        response = BulkRunnerPage.ResponseModel.model_construct()
        with (
            patch(
                "recipes.BulkRunner.read_df_any",
                return_value=pd.DataFrame({"text": rows}),
            ),
            patch(
                "recipes.BulkRunner.upload_file_from_bytes",
                lambda filename, **kwargs: f"https://example.com/{filename}",
            ),
            patch.object(SavedRun, "submit_api_call", submit_api_call),
            patch.object(SavedRun, "wait_for_celery_result", lambda self, result: None),
            patch.object(
                BulkRunnerPage,
                "current_workspace",
                new_callable=PropertyMock,
                return_value=workspace,
            ),
        ):
            for _ in BulkRunnerPage(user=user).run_v2(request, response):
                # stop while the next sub run is in progress
                progress = response.bulk_progress
                if (
                    progress.completed_unit_runs == stop_after
                    and progress.current_row_number == stop_after + 1
                ):
                    break

        bulk_sr = SavedRun.objects.create(
            workflow=BulkRunnerPage.workflow,
            uid=user.uid,
            run_id=get_random_doc_id(),
            state=response.model_dump(mode="json", exclude_unset=True),
        )
        return bulk_sr, submitted

    return run


def _create_sub_run(user, **kwargs) -> SavedRun:
    run_id = get_random_doc_id()
    return SavedRun.objects.create(
        workflow=TextToSpeechPage.workflow,
        uid=user.uid,
        run_id=run_id,
        state={"audio_url": f"https://example.com/{run_id}.mp3"},
        price=10,
        **kwargs,
    )
