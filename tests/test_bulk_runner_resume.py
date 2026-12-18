from unittest.mock import PropertyMock, patch

import gooey_gui as gui
import pandas as pd
import pytest

from app_users.models import AppUser
from bots.models import BulkSubRun, SavedRun
from daras_ai_v2.base import STARTING_STATE, BasePage
from daras_ai_v2.crypto import get_random_doc_id
from functions.gooey_builder_workflow_tools import RunWorkflowLLMTool
from recipes.BulkEval import BulkEvalPage
from recipes.BulkRunner import (
    RESUME_FROM_KEY,
    BulkRunnerPage,
    link_successful_sub_runs,
)
from recipes.TextToSpeech import TextToSpeechPage
from widgets.bulk_progress_display import render_bulk_runner_progress

ROWS = ["first", "second", "third"]


def test_retry_runs_only_failed_sub_runs(bulk_run):
    prev_sr, submitted = bulk_run(failing={"second"})
    assert submitted == ROWS
    assert prev_sr.state["bulk_progress"]["failed_unit_runs"] == 1
    assert prev_sr.state["bulk_progress"]["credits_used"] == 30
    assert prev_sr.state["failed_rows"] == [[1]]

    sr, submitted = bulk_run(resume_from=prev_sr)

    assert submitted == ["second"]
    prev_ids = _sub_run_ids(prev_sr)
    ids = _sub_run_ids(sr)
    assert len(ids) == 3
    assert [ids[0], ids[2]] == [prev_ids[0], prev_ids[2]]
    assert ids[1] != prev_ids[1]
    progress = sr.state["bulk_progress"]
    assert progress["completed_unit_runs"] == 3
    assert progress["failed_unit_runs"] == 0
    assert sr.state["failed_rows"] == [[]]
    # only the sub run that ran again is charged for
    assert progress["credits_used"] == 10


def test_resume_runs_what_a_stopped_run_never_reached(bulk_run):
    prev_sr, _ = bulk_run(stop_after=1)

    sr, submitted = bulk_run(resume_from=prev_sr)

    assert submitted == ["third"]
    assert _sub_run_ids(sr)[:2] == _sub_run_ids(prev_sr)


def test_restarted_job_continues_the_same_bulk_run(bulk_run):
    sr, submitted = bulk_run(failing={"first"}, stop_after=1)
    # the second sub run was in progress when the worker was replaced
    assert submitted == ["first", "second"]

    _, submitted = bulk_run(restart=sr)

    assert submitted == ["third"]
    progress = sr.state["bulk_progress"]
    assert progress["completed_unit_runs"] == 3
    assert progress["failed_unit_runs"] == 1
    # unlike a resumed run, this run paid for all of them
    assert progress["credits_used"] == 30


def test_restarted_job_keeps_finished_evaluation(bulk_run):
    sr, submitted = bulk_run(with_eval=True)
    assert submitted == [*ROWS, "eval"]

    _, submitted = bulk_run(with_eval=True, restart=sr)

    assert submitted == []
    assert sr.state["bulk_progress"]["credits_used"] == 40


def test_retry_runs_only_the_failed_evaluation(bulk_run):
    prev_sr, _ = bulk_run(with_eval=True, failing={"eval"})
    assert prev_sr.state["bulk_progress"]["failed_eval_runs"] == 1

    sr, submitted = bulk_run(with_eval=True, resume_from=prev_sr)

    assert submitted == ["eval"]
    assert sr.state["bulk_progress"].get("failed_eval_runs", 0) == 0
    assert sr.state["bulk_progress"]["credits_used"] == 10

    # nothing failed, so there is nothing left to run or pay for
    sr, submitted = bulk_run(with_eval=True, resume_from=sr)
    assert submitted == []
    assert sr.state["bulk_progress"]["credits_used"] == 0


def test_retrying_a_failed_row_evaluates_again(bulk_run):
    prev_sr, _ = bulk_run(with_eval=True, failing={"second"})
    assert prev_sr.state["bulk_progress"].get("failed_eval_runs", 0) == 0

    # the finished evaluation scored the old outputs
    _, submitted = bulk_run(with_eval=True, resume_from=prev_sr)

    assert submitted == ["second", "eval"]


def test_ask_gooey_rerunning_a_bulk_run_starts_from_scratch(bulk_run):
    sr, _ = bulk_run()
    # ask gooey edits and runs the same saved run again within one builder run
    builder_sr = _create_sub_run(sr)
    sr.parent_builder_saved_run = builder_sr
    sr.save()
    tool = RunWorkflowLLMTool(BulkRunnerPage, sr, None, builder_sr)
    with (
        patch("celeryapp.tasks.runner_task.delay") as delay,
        patch.object(SavedRun, "wait_for_celery_result"),
        patch.object(tool, "handle_redirect"),
    ):
        delay.return_value.id = get_random_doc_id()
        tool.call()

    _, submitted = bulk_run(restart=sr, rows=["edited", "second", "third"])

    assert submitted == ["edited", "second", "third"]


def test_two_copies_of_a_job_share_the_same_sub_run(bulk_run):
    created = []

    def other_copy_starts_first(link, *args, **kwargs):
        if not created:
            created.append(link.sub_run)
            winner = _create_sub_run(link.bulk_run)
            BulkSubRun.objects.create(
                bulk_run=link.bulk_run, position=link.position, sub_run=winner
            )
        return save(link, *args, **kwargs)

    save = BulkSubRun.save
    with patch.object(BulkSubRun, "save", other_copy_starts_first):
        sr, submitted = bulk_run()

    # ours lost, so it was never queued, and isn't left behind as "Starting..."
    assert submitted == ["second", "third"]
    assert not SavedRun.objects.filter(pk=created[0].pk).exists()
    assert len(_sub_run_ids(sr)) == 3


def test_sub_run_that_was_never_queued_is_queued_again(bulk_run):
    sr, _ = bulk_run(stop_after=0)
    sub_run = sr.bulk_sub_runs.get().sub_run
    SavedRun.objects.filter(pk=sub_run.pk).update(
        run_status=STARTING_STATE, celery_task_id=""
    )

    with patch("recipes.BulkRunner.sleep") as sleep:
        _, submitted = bulk_run(restart=sr)

    assert sleep.called
    assert submitted == ROWS
    assert _sub_run_ids(sr)[0] == sub_run.pk


def test_stopping_a_retry_keeps_successes_it_did_not_reach(bulk_run):
    first_sr, _ = bulk_run(failing={"first"})
    stopped_sr, _ = bulk_run(failing={"first"}, resume_from=first_sr, stop_after=0)

    _, submitted = bulk_run(resume_from=stopped_sr)

    assert submitted == ["first"]


def test_changed_sheet_size_reruns_everything(bulk_run):
    prev_sr, _ = bulk_run()

    _, submitted = bulk_run(resume_from=prev_sr, rows=[*ROWS, "fourth"])

    assert submitted == [*ROWS, "fourth"]


def test_only_successful_sub_runs_are_linked(bulk_run):
    prev_sr, _ = bulk_run(rows=["ok", "failed", "running", "cancelled", "deleted"])
    ok, failed, running, cancelled, deleted = _sub_run_ids(prev_sr)
    SavedRun.objects.filter(pk=failed).update(error_msg="boom")
    SavedRun.objects.filter(pk=running).update(run_status="Running...")
    SavedRun.objects.filter(pk=cancelled).update(is_cancelled=True)
    SavedRun.objects.get(pk=deleted).delete()

    sr = _create_bulk_run(prev_sr.uid)
    for _ in range(2):  # the worker can be replaced while resuming
        link_successful_sub_runs(
            bulk_sr=sr, resume_from_url=prev_sr.get_app_url(), total_unit_runs=5
        )

    assert _sub_run_ids(sr) == [ok]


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


def test_resume_is_only_offered_for_runs_that_saved_sub_runs(bulk_run):
    sr, _ = bulk_run()
    page = BulkRunnerPage(
        user=_get_user(sr), query_params=dict(run_id=sr.run_id, uid=sr.uid)
    )
    assert page.can_resume_bulk_run()

    # bulk runs from before sub runs were saved
    sr.bulk_sub_runs.all().delete()
    assert not page.can_resume_bulk_run()


def test_progress_saved_before_failed_runs_were_counted():
    gui.set_session_state(
        {
            "run_time": 5,
            "bulk_progress": {"completed_unit_runs": 1, "total_unit_runs": 3},
        }
    )

    with patch("gooey_gui.model_component") as component:
        render_bulk_runner_progress(is_cancelled=True)

    assert component.call_args.args[0].snapshot.failed_unit_runs == 0


@pytest.fixture
def root_run_url(transactional_db) -> str:
    # before force_authentication, which renames the default workspace's owner
    BulkRunnerPage.get_root_pr()
    BulkEvalPage.get_root_pr()
    return TextToSpeechPage.get_root_pr().get_app_url()


@pytest.fixture
def bulk_run(root_run_url, force_authentication):
    """Runs the bulk runner with the celery queue and uploads stubbed out."""
    user = force_authentication
    workspace, _ = user.get_or_create_personal_workspace()

    def run(
        *,
        rows: list[str] = ROWS,
        failing: set[str] = frozenset(),
        with_eval: bool = False,
        resume_from: SavedRun | None = None,
        restart: SavedRun | None = None,
        stop_after: int | None = None,
    ) -> tuple[SavedRun, list[str]]:
        submitted = []

        def call_runner_task(self, sr, **kwargs):
            # the link has to be saved before the sub run is queued
            assert sr.used_by_bulk_runs.exists()
            text = sr.state.get("text_prompt", "eval")
            submitted.append(text)
            SavedRun.objects.filter(pk=sr.pk).update(
                run_status="",
                celery_task_id=get_random_doc_id(),
                error_msg="boom" if text in failing else "",
                price=10,
            )
            sr.refresh_from_db()

        request = BulkRunnerPage.RequestModel(
            documents=["https://example.com/input.csv"],
            run_urls=[root_run_url],
            input_columns={"text_prompt": "text"},
            output_columns={"audio_url": "audio"},
            eval_urls=[BulkEvalPage.get_root_pr().get_app_url()] if with_eval else None,
        )
        response = BulkRunnerPage.ResponseModel.model_construct()
        bulk_sr = restart or _create_bulk_run(user.uid, workspace=workspace)
        gui.set_session_state(
            {RESUME_FROM_KEY: resume_from.get_app_url()} if resume_from else {}
        )
        page = BulkRunnerPage(
            user=user, query_params=dict(run_id=bulk_sr.run_id, uid=bulk_sr.uid)
        )
        with (
            patch(
                "recipes.BulkRunner.read_df_any",
                return_value=pd.DataFrame({"text": rows}),
            ),
            patch(
                "recipes.BulkRunner.upload_file_from_bytes",
                lambda filename, **kwargs: f"https://example.com/{filename}",
            ),
            patch.object(BasePage, "call_runner_task", call_runner_task),
            patch.object(
                BulkRunnerPage,
                "current_workspace",
                new_callable=PropertyMock,
                return_value=workspace,
            ),
        ):
            for _ in page.run_v2(request, response):
                # stop while the next sub run is in progress
                progress = response.bulk_progress
                if (
                    progress.completed_unit_runs == stop_after
                    and progress.current_row_number == stop_after + 1
                ):
                    break

        bulk_sr.state = response.model_dump(mode="json", exclude_unset=True)
        bulk_sr.save()
        return bulk_sr, submitted

    return run


def _get_user(sr: SavedRun) -> AppUser:
    return AppUser.objects.get(uid=sr.uid)


def _sub_run_ids(bulk_sr: SavedRun) -> list[int]:
    return list(
        bulk_sr.bulk_sub_runs.order_by("position").values_list("sub_run_id", flat=True)
    )


def _create_bulk_run(uid: str, **kwargs) -> SavedRun:
    return SavedRun.objects.create(
        workflow=BulkRunnerPage.workflow,
        uid=uid,
        run_id=get_random_doc_id(),
        **kwargs,
    )


def _create_sub_run(bulk_sr: SavedRun) -> SavedRun:
    return SavedRun.objects.create(
        workflow=TextToSpeechPage.workflow,
        uid=bulk_sr.uid,
        run_id=get_random_doc_id(),
        price=10,
    )
