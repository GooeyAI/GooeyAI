from unittest import mock

import pytest

from gooey_gui.types.eco_label_props import EcoCostProps, EcoModelTokens
from usage_costs import eco as eco_service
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


def test_summary_is_the_mean_per_workflow_in_first_seen_order():
    a, b = summarize_bulk_eco_costs(ROWS)
    assert (a.workflow, a.runs) == ("A", 2)
    assert a.input_tokens == 200
    assert a.output_tokens == 50
    assert a.co2e_grams.model_dump() == pytest.approx(dict(value=2, min=1, max=6))
    assert a.energy_wh.model_dump() == pytest.approx(dict(value=4, min=2, max=12))
    assert a.water_ml.model_dump() == pytest.approx(dict(value=6, min=3, max=18))
    assert (b.workflow, b.runs, b.co2e_grams.value) == ("B", 1, 4.0)


def test_confidence_is_the_least_sure_run():
    a, b = summarize_bulk_eco_costs(ROWS)
    assert a.confidence == "low"
    assert a.confidence_counts == {"high": 1, "low": 1}
    assert b.confidence == "medium"


def test_render_draws_table_and_charts():
    with (
        mock.patch.object(bulk_eco_cost.gui, "write"),
        mock.patch.object(bulk_eco_cost.gui, "data_table") as table,
        mock.patch.object(bulk_eco_cost.gui, "div", return_value=mock.MagicMock()),
        mock.patch.object(bulk_eco_cost.gui, "expander", return_value=mock.MagicMock()),
        mock.patch.object(
            bulk_eco_cost.gui,
            "columns",
            side_effect=lambda n: [mock.MagicMock() for _ in range(n)],
        ),
        mock.patch.object(bulk_eco_cost.gui, "plotly_chart") as chart,
    ):
        bulk_eco_cost.render_bulk_eco_costs([r.model_dump() for r in ROWS])
    header, first, _ = table.call_args.args[0]
    assert header[0] == "Workflow"
    # what people compare comes first
    assert header[1:3] == ["Carbon (g CO₂e)", "Carbon vs Lowest"]
    assert first[:3] == ["A", "2 (1–6)", "×1.0"]
    assert first[-4:] == ["low (1 high, 1 low)", 2, 200, 50]
    # carbon, water, energy, tokens in, tokens out, then the carbon spread
    assert chart.call_count == 6
    (carbon,) = chart.call_args_list[0].args[0].data
    for call in chart.call_args_list[:5]:
        figure = call.args[0]
        assert "per run" in figure.layout.title.text
        assert "Average per run" in figure.data[0].hovertemplate
    assert list(carbon.customdata) == [2, 1]
    assert list(carbon.x) == ["A", "B"]
    assert list(carbon.y) == pytest.approx([2.0, 4.0])
    assert list(carbon.marker.color) == bulk_eco_cost.WORKFLOW_COLORS[:2]
    # its likely range as error bars, which counted tokens don't have
    assert list(carbon.error_y.array) == pytest.approx([4.0, 8.0])
    assert list(carbon.error_y.arrayminus) == pytest.approx([1.0, 2.0])
    (tokens_in,) = chart.call_args_list[3].args[0].data
    assert tokens_in.error_y.array is None


def test_render_nothing_without_rows():
    with mock.patch.object(bulk_eco_cost.gui, "write") as write:
        bulk_eco_cost.render_bulk_eco_costs(None)
        bulk_eco_cost.render_bulk_eco_costs([])
    write.assert_not_called()


def test_table_compares_carbon_for_estimated_workflows():
    _, *rows = bulk_eco_cost.bulk_eco_cost_table(summarize_bulk_eco_costs(ROWS))
    assert [row[1:3] for row in rows] == [
        ["2 (1–6)", "×1.0"],
        ["4 (2–12)", "×2.0"],
    ]


def test_table_of_one_workflow_has_nothing_to_compare():
    a, _ = summarize_bulk_eco_costs(ROWS)
    header, _ = bulk_eco_cost.bulk_eco_cost_table([a])
    assert "Carbon vs Lowest" not in header


def test_workflows_past_the_palette_share_grey_instead_of_repeating_a_hue():
    colors = bulk_eco_cost.workflow_colors([str(i) for i in range(10)])
    assert list(colors.values())[:8] == bulk_eco_cost.WORKFLOW_COLORS
    assert colors["8"] == colors["9"] == bulk_eco_cost.OVERFLOW_COLOR


def test_estimation_failure_is_reported_to_sentry_without_interrupting_run():
    error = ValueError("query failed")
    sr = mock.Mock()
    sr.usage_costs.filter.side_effect = error
    with mock.patch.object(eco_service, "capture_exception") as capture:
        assert bulk_eco_cost.bulk_eco_cost_row(workflow="A", sr=sr) is None
    capture.assert_called_once_with(error)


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
