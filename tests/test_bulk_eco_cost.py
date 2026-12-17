from unittest import mock

import pytest

from app_users.models import AppUser
from bots.models import RetentionPolicy, SavedRun, Workflow
from usage_costs import eco as eco_service
from usage_costs.models import ModelCategory, ModelPricing, ModelSku, UsageCost
from widgets import bulk_eco_cost
from widgets.bulk_eco_cost import (
    BulkEcoCostRow,
    BulkEcoEstimate,
    summarize_bulk_eco_costs,
)


def _row(workflow, co2e, *, inp=100, out=50, confidence="high"):
    return BulkEcoCostRow(
        workflow=workflow,
        run_url="https://gooey.ai/run",
        input_tokens=inp,
        output_tokens=out,
        co2e_grams=_estimate(co2e),
        energy_wh=_estimate(co2e * 2),
        water_ml=_estimate(co2e * 3),
        confidence=confidence,
    )


def _estimate(value):
    return BulkEcoEstimate(value=value, min=value / 2, max=value * 3)


ROWS = [
    _row("A", 1.0, inp=100, out=40),
    _row("B", 4.0, confidence="medium"),
    _row("A", 3.0, inp=300, out=60, confidence="low"),
]


def test_summary_is_the_mean_per_workflow_and_its_least_sure_confidence():
    a, b = summarize_bulk_eco_costs(ROWS)
    assert (a.workflow, a.runs, a.input_tokens, a.output_tokens) == ("A", 2, 200, 50)
    assert a.co2e_grams.model_dump() == pytest.approx(dict(value=2, min=1, max=6))
    assert a.energy_wh.model_dump() == pytest.approx(dict(value=4, min=2, max=12))
    assert a.water_ml.model_dump() == pytest.approx(dict(value=6, min=3, max=18))
    assert (a.confidence, a.confidence_counts) == ("low", {"high": 1, "low": 1})
    assert (b.workflow, b.runs, b.confidence) == ("B", 1, "medium")


def test_render_draws_table_and_charts_only_when_there_are_estimates():
    with mock.patch.object(bulk_eco_cost, "gui") as gui:
        gui.columns.side_effect = lambda n: [mock.MagicMock() for _ in range(n)]
        bulk_eco_cost.render_bulk_eco_costs([])
        gui.write.assert_not_called()
        bulk_eco_cost.render_bulk_eco_costs(ROWS)
    _, a, b = gui.data_table.call_args.args[0]
    assert a[:3] == ["A", "2 (1–6)", "×1.0"]
    assert b[:3] == ["B", "4 (2–12)", "×2.0"]
    assert gui.plotly_chart.call_count == 6


def test_endpoint_estimates_the_saved_workflow_runs(transactional_db):
    children = [_make_run(Workflow.VIDEO_BOTS, f"child-{i}") for i in range(3)]
    unlinked = _make_run(Workflow.VIDEO_BOTS, "unlinked")
    # the last child used no language model, so it has no estimate
    _record_usage([*children[:2], unlinked], "gpt-4o")
    links = [
        dict(
            workflow="Copilot",
            workflow_url="https://gooey.ai/copilot/",
            run_url=sr.get_app_url(),
            row=row,
        )
        for row, sr in enumerate(children, start=1)
    ]
    bulk = _make_run(Workflow.BULK_RUNNER, "bulk", state=dict(workflow_runs=links))

    with mock.patch.object(
        bulk_eco_cost, "bulk_eco_cost_table", wraps=bulk_eco_cost.bulk_eco_cost_table
    ) as table:
        response = _post_eco_costs(bulk)
    assert response.status_code == 200
    names = [node["name"] for node in response.json()["children"]]
    assert "data-table" in names and "plotly-chart" in names
    assert [row["run_url"] for row in response.json()["eco_costs"]] == [
        sr.get_app_url() for sr in children[:2]
    ]
    (summary,) = table.call_args.args[0]
    assert (summary.workflow, summary.runs) == ("Copilot", 2)
    assert (summary.input_tokens, summary.output_tokens) == (1000, 200)


def test_endpoint_estimates_a_single_run(transactional_db):
    sr = _make_run(Workflow.VIDEO_BOTS, "single")
    _record_usage([sr], "gpt-4o")
    (row,) = _post_eco_costs(sr).json()["eco_costs"]
    assert (row["run_url"], row["input_tokens"]) == (sr.get_app_url(), 1000)
    assert row["co2e_grams"]["min"] < row["co2e_grams"]["value"]


def test_endpoint_is_empty_for_bulk_runs_without_saved_links(transactional_db):
    response = _post_eco_costs(_make_run(Workflow.BULK_RUNNER, "old-bulk"))
    assert response.status_code == 200
    assert response.json()["eco_costs"] == []


@pytest.mark.parametrize("reason", ["wrong owner", "deleted", "disabled", "private"])
def test_endpoint_rejects_runs_that_the_page_would_hide(reason, transactional_db):
    from daras_ai_v2.base import BasePage

    sr = _make_run(Workflow.VIDEO_BOTS, "run")
    assert _post_eco_costs(sr).status_code == 200
    if reason == "deleted":
        SavedRun.objects.filter(pk=sr.pk).update(
            retention_policy=RetentionPolicy.delete
        )
    if reason == "disabled":
        AppUser.objects.create(uid=sr.uid, is_anonymous=False, is_disabled=True)
    uid = "other" if reason == "wrong owner" else sr.uid
    is_public = reason != "private"
    with mock.patch.object(
        BasePage, "is_user_authorized_for_run", return_value=is_public
    ):
        assert _post_eco_costs(sr, uid=uid).status_code == 404


def test_estimates_are_batched_and_one_failure_keeps_the_rest(
    db, django_assert_num_queries
):
    runs = [_make_run(Workflow.VIDEO_BOTS, f"run-{i}") for i in range(20)]
    bad = _make_run(Workflow.VIDEO_BOTS, "bad")
    _record_usage(runs, "gpt-4o")
    _record_usage([bad], "no-such-model")
    with (
        mock.patch.object(eco_service, "capture_exception") as capture,
        django_assert_num_queries(2),
    ):
        results = eco_service.run_eco_costs([sr.pk for sr in [*runs, bad]])
    assert set(results) == {sr.pk for sr in runs}
    capture.assert_called_once()


def test_eco_failure_does_not_hide_the_bulk_runs_results():
    from recipes import BulkRunner

    page = mock.Mock()
    page._render_eco_costs.side_effect = ValueError("boom")
    with (
        mock.patch.object(BulkRunner, "gui") as gui,
        mock.patch.object(BulkRunner, "render_bulk_runner_progress"),
        mock.patch.object(BulkRunner, "capture_exception") as capture,
    ):
        gui.session_state = dict(output_documents=["https://example.com/out.csv"])
        BulkRunner.BulkRunnerPage.render_output(page)
    capture.assert_called_once()
    gui.data_table.assert_called_once_with("https://example.com/out.csv")


def _post_eco_costs(sr, uid=None):
    from starlette.testclient import TestClient

    from server import app

    return TestClient(app).post(
        "/__/eco-costs/", json=dict(run_id=sr.run_id, uid=uid or sr.uid)
    )


def _make_run(workflow, run_id, **kwargs):
    return SavedRun.objects.create(
        workflow=workflow, run_id=run_id, uid="owner", **kwargs
    )


def _record_usage(runs, model_id):
    from ai_models.models import ModelProvider

    quantities = {ModelSku.llm_prompt: 1000, ModelSku.llm_completion: 200}
    for sku, quantity in quantities.items():
        pricing = ModelPricing.objects.create(
            model_id=model_id,
            sku=sku,
            unit_cost=1,
            category=ModelCategory.LLM,
            provider=ModelProvider.openai,
            model_name="test-model",
        )
        UsageCost.objects.bulk_create(
            UsageCost(
                saved_run=run,
                pricing=pricing,
                quantity=quantity,
                unit_cost=1,
                unit_quantity=1,
                dollar_amount=quantity,
            )
            for run in runs
        )
