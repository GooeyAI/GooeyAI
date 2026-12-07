from unittest.mock import PropertyMock, patch

import gooey_gui as gui
import pandas as pd
import pytest

from bots.models import SavedRun
from daras_ai_v2.crypto import get_random_doc_id
from recipes.BulkRunner import (
    RESUME_FROM_KEY,
    BulkRunnerPage,
    get_resumable_sub_run_urls,
    load_reusable_sub_run,
)
from recipes.TextToSpeech import TextToSpeechPage

ROWS = ["first", "second", "third"]


@pytest.fixture
def root_run_url(transactional_db) -> str:
    # before force_authentication, which renames the default workspace's owner
    BulkRunnerPage.get_root_pr()
    return TextToSpeechPage.get_root_pr().get_app_url()


@pytest.fixture
def bulk_run(root_run_url, force_authentication):
    """Runs the bulk runner over ROWS with the sub runs and uploads stubbed out."""
    user = force_authentication
    workspace, _ = user.get_or_create_personal_workspace()
    request = BulkRunnerPage.RequestModel(
        documents=["https://example.com/input.csv"],
        run_urls=[root_run_url],
        input_columns={"text_prompt": "text"},
        output_columns={"audio_url": "audio"},
    )

    def run(*, failing: set[str] = frozenset(), resume_from: SavedRun | None = None):
        submitted = []
        uploads = []

        def submit_api_call(self, *, request_body, **kwargs):
            text = request_body["text_prompt"]
            submitted.append(text)
            sr = _create_sub_run(user, failed=text in failing)
            return None, sr

        def upload_file_from_bytes(filename, data, content_type):
            uploads.append(filename)
            return f"https://example.com/{filename}"

        unsaved_state = {}
        if resume_from:
            unsaved_state[RESUME_FROM_KEY] = resume_from.get_app_url()
        gui.set_session_state(unsaved_state)

        page = BulkRunnerPage(user=user)
        response = BulkRunnerPage.ResponseModel.model_construct()
        with (
            patch(
                "recipes.BulkRunner.read_df_any",
                return_value=pd.DataFrame({"text": ROWS}),
            ),
            patch("recipes.BulkRunner.upload_file_from_bytes", upload_file_from_bytes),
            patch.object(SavedRun, "submit_api_call", submit_api_call),
            patch.object(SavedRun, "wait_for_celery_result", lambda self, result: None),
            patch.object(
                BulkRunnerPage,
                "current_workspace",
                new_callable=PropertyMock,
                return_value=workspace,
            ),
        ):
            yields = list(page.run_v2(request, response))

        bulk_sr = SavedRun.objects.create(
            workflow=BulkRunnerPage.workflow,
            uid=user.uid,
            run_id=get_random_doc_id(),
            state=response.model_dump(mode="json", exclude_unset=True),
        )
        return bulk_sr, submitted, uploads, yields

    return run


def test_retry_runs_only_failed_sub_runs(bulk_run):
    prev_sr, submitted, _, _ = bulk_run(failing={"second"})
    assert submitted == ROWS
    assert prev_sr.state["bulk_progress"]["failed_unit_runs"] == 1
    assert prev_sr.state["failed_rows"] == [[1]]

    sr, submitted, uploads, _ = bulk_run(resume_from=prev_sr)

    assert submitted == ["second"]
    prev_urls = prev_sr.state["sub_run_urls"]
    urls = sr.state["sub_run_urls"]
    assert [urls[0], urls[2]] == [prev_urls[0], prev_urls[2]]
    assert urls[1] != prev_urls[1]
    progress = sr.state["bulk_progress"]
    assert progress["completed_unit_runs"] == 3
    assert progress["failed_unit_runs"] == 0
    assert sr.state["failed_rows"] == [[]]
    # the third (reused) sub run is in the output even though it came last
    assert uploads[-1] == "bulk-runner-0-resumed.csv"
    assert sr.state["output_documents"] == [f"https://example.com/{uploads[-1]}"]


def test_reused_sub_runs_skip_upload_and_progress_push(bulk_run):
    prev_sr, _, prev_uploads, prev_yields = bulk_run(failing={"third"})

    _, _, uploads, yields = bulk_run(resume_from=prev_sr)

    # input csv + one per sub run, vs input csv + the retried sub run + final csv
    assert len(prev_uploads) == 1 + len(ROWS)
    assert len(uploads) == 3
    # a started and a completed push per sub run that actually ran
    assert len(prev_yields) == 2 * len(ROWS)
    assert len(yields) == 2


def test_resume_runs_what_a_stopped_run_never_reached(bulk_run):
    prev_sr, _, _, _ = bulk_run()
    # stopped after the first sub run
    prev_sr.state["sub_run_urls"] = prev_sr.state["sub_run_urls"][:1]
    prev_sr.save()

    _, submitted, _, _ = bulk_run(resume_from=prev_sr)

    assert submitted == ["second", "third"]


def test_changed_sheet_reruns_everything(bulk_run):
    prev_sr, _, _, _ = bulk_run()
    # the previous run saw a different number of rows
    prev_sr.state["bulk_progress"]["total_unit_runs"] = len(ROWS) + 1
    prev_sr.save()

    _, submitted, _, _ = bulk_run(resume_from=prev_sr)

    assert submitted == ROWS


def test_get_resumable_sub_run_urls_without_pointer():
    assert get_resumable_sub_run_urls(None, total_unit_runs=3) == []


def test_load_reusable_sub_run(root_run_url, force_authentication):
    user = force_authentication
    ok = _create_sub_run(user)
    failed = _create_sub_run(user, failed=True)
    running = _create_sub_run(user)
    running.run_status = "Running..."
    running.save()
    urls = [sr.get_app_url() for sr in (ok, failed, running)]

    assert load_reusable_sub_run(urls, unit_ix=0) == ok
    assert load_reusable_sub_run(urls, unit_ix=1) is None
    assert load_reusable_sub_run(urls, unit_ix=2) is None
    assert load_reusable_sub_run(urls, unit_ix=3) is None


def _create_sub_run(user, *, failed: bool = False) -> SavedRun:
    run_id = get_random_doc_id()
    return SavedRun.objects.create(
        workflow=TextToSpeechPage.workflow,
        uid=user.uid,
        run_id=run_id,
        state={"audio_url": f"https://example.com/{run_id}.mp3"},
        error_msg="boom" if failed else "",
    )
