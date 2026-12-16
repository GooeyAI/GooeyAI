from unittest import mock

import pytest

from gooey_gui.types.eco_label_props import EcoCostProps, EcoModelTokens
from widgets import bulk_eco_cost
from widgets.bulk_eco_cost import (
    BulkEcoCostRow,
    BulkEcoEstimate,
    summarize_bulk_eco_costs,
)


def _row(workflow, co2e, *, inp=100, out=50, confidence="high"):
    return BulkEcoCostRow(
        workflow=workflow,
        run_url="https://gooey.ai/x",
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


def test_row_has_each_estimates_range_and_the_workflow_url():
    eco = EcoCostProps(
        confidence="low",
        models=[
            EcoModelTokens(model_id="a", label="a", input_tokens=10, output_tokens=1),
            EcoModelTokens(model_id="b", label="b", input_tokens=20, output_tokens=2),
        ],
        co2e_grams=2,
        co2e_min=1,
        co2e_max=3,
        energy_wh=5,
        energy_wh_min=4,
        energy_wh_max=6,
        water_ml=8,
        water_ml_min=7,
        water_ml_max=9,
        water_data_center_ml=1,
    )
    sr = mock.Mock(get_app_url=lambda: "https://gooey.ai/run")
    with mock.patch.object(bulk_eco_cost, "run_eco_cost", return_value=eco):
        row = bulk_eco_cost.bulk_eco_cost_row(
            workflow="A", workflow_url="https://gooey.ai/a", sr=sr, row=1
        )
    assert row.model_dump() == dict(
        workflow="A",
        workflow_url="https://gooey.ai/a",
        run_url="https://gooey.ai/run",
        row=1,
        input_tokens=30,
        output_tokens=3,
        co2e_grams=dict(value=2, min=1, max=3),
        energy_wh=dict(value=5, min=4, max=6),
        water_ml=dict(value=8, min=7, max=9),
        confidence="low",
    )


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
        bulk_eco_cost.render_bulk_eco_costs(None)
        gui.write.assert_not_called()
        bulk_eco_cost.render_bulk_eco_costs([r.model_dump() for r in ROWS])
    _, a, b = gui.data_table.call_args.args[0]
    assert a[:3] == ["A", "2 (1–6)", "×1.0"]
    assert b[:3] == ["B", "4 (2–12)", "×2.0"]
    assert gui.plotly_chart.call_count == 6


def test_row_failure_does_not_interrupt_the_bulk_run():
    with (
        mock.patch.object(bulk_eco_cost, "run_eco_cost", return_value=mock.Mock()),
        mock.patch.object(bulk_eco_cost, "_eco_row", side_effect=ValueError("boom")),
        mock.patch.object(bulk_eco_cost, "capture_exception") as capture,
    ):
        row = bulk_eco_cost.bulk_eco_cost_row(workflow="A", sr=mock.Mock())
    assert row is None
    capture.assert_called_once()


def test_eco_failure_does_not_hide_the_bulk_runs_results():
    from recipes import BulkRunner

    with (
        mock.patch.object(BulkRunner, "gui") as gui,
        mock.patch.object(BulkRunner, "render_bulk_runner_progress"),
        mock.patch.object(
            BulkRunner, "render_bulk_eco_costs", side_effect=ValueError("boom")
        ),
        mock.patch.object(BulkRunner, "capture_exception") as capture,
    ):
        gui.session_state = dict(output_documents=["https://example.com/out.csv"])
        BulkRunner.BulkRunnerPage.render_output(mock.Mock())
    capture.assert_called_once()
    gui.data_table.assert_called_once_with("https://example.com/out.csv")
