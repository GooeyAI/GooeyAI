from unittest import mock

import pytest

from gooey_gui.types.eco_label_props import EcoCostProps, EcoModelTokens
from widgets import bulk_eco_cost
from widgets.bulk_eco_cost import BulkEcoCostRow, summarize_bulk_eco_costs


def _row(workflow, co2e, *, inp=100, out=50, confidence="high"):
    return BulkEcoCostRow(
        workflow=workflow,
        run_url="https://gooey.ai/x",
        input_tokens=inp,
        output_tokens=out,
        co2e_grams=co2e,
        energy_wh=co2e * 2,
        water_ml=co2e * 3,
        confidence=confidence,
    )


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
        co2e_grams=2,
        co2e_grams_min=1,
        co2e_grams_max=3,
        energy_wh=5,
        energy_wh_min=4,
        energy_wh_max=6,
        water_ml=8,
        water_ml_min=7,
        water_ml_max=9,
        confidence="low",
    )


def test_summary_is_the_mean_per_workflow_in_first_seen_order():
    a, b = summarize_bulk_eco_costs(ROWS)
    assert (a.workflow, a.runs) == ("A", 2)
    assert a.input_tokens == 200
    assert a.output_tokens == 50
    assert a.co2e_grams == pytest.approx(2.0)
    assert a.energy_wh == pytest.approx(4.0)
    assert a.water_ml == pytest.approx(6.0)
    assert (b.workflow, b.runs, b.co2e_grams) == ("B", 1, 4.0)


def test_confidence_is_the_least_sure_run():
    a, b = summarize_bulk_eco_costs(ROWS)
    assert a.confidence == "low"
    assert a.confidence_counts == {"high": 1, "low": 1}
    assert b.confidence == "medium"


def test_render_draws_table_and_charts():
    with (
        mock.patch.object(bulk_eco_cost.gui, "write"),
        mock.patch.object(bulk_eco_cost.gui, "data_table") as table,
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
    assert first[:3] == ["A", "2", "×1.0"]
    assert first[-4:] == ["low (1 high, 1 low)", 2, 200, 50]
    # carbon, water, energy, tokens in, tokens out, then the carbon spread
    assert chart.call_count == 6
    (carbon,) = chart.call_args_list[0].args[0].data
    # a bar per workflow, its average per row
    assert list(carbon.x) == ["A", "B"]
    assert list(carbon.y) == pytest.approx([2.0, 4.0])
    assert list(carbon.marker.color) == bulk_eco_cost.WORKFLOW_COLORS[:2]


def test_render_nothing_without_rows():
    with mock.patch.object(bulk_eco_cost.gui, "write") as write:
        bulk_eco_cost.render_bulk_eco_costs(None)
        bulk_eco_cost.render_bulk_eco_costs([])
    write.assert_not_called()


def test_run_urls_come_from_each_workflows_run_url_column():
    import pandas as pd

    df = pd.DataFrame(
        {
            "Input": ["q1", "q2", ""],
            "(Copilot v1) Run URL": ["https://gooey.ai/a?run_id=r1&uid=u", "", ""],
            "(Copilot (eco)) Run URL": ["https://gooey.ai/a?run_id=r2&uid=u"] * 2
            + [""],
            "(Copilot v1) Output Text": ["x", "y", ""],
        }
    )
    assert bulk_eco_cost.bulk_run_urls_from_output(
        [df], "Run URL", default_workflow="1"
    ) == [
        ("Copilot v1", "https://gooey.ai/a?run_id=r1&uid=u", 1),
        ("Copilot (eco)", "https://gooey.ai/a?run_id=r2&uid=u", 1),
        ("Copilot (eco)", "https://gooey.ai/a?run_id=r2&uid=u", 2),
    ]


def test_eco_rows_from_run_urls_look_up_each_saved_run_once():
    from bots.models import SavedRun

    srs = [mock.Mock(run_id="r1", uid="u"), mock.Mock(run_id="r2", uid=None)]
    run_urls = [
        ("A", "https://gooey.ai/a?run_id=r1&uid=u", 1),
        ("B", "https://gooey.ai/a?run_id=r2", 1),
        ("B", "https://gooey.ai/a?run_id=missing&uid=u", 2),
        ("B", "not a url", 3),
    ]
    with (
        mock.patch.object(SavedRun.objects, "filter", return_value=srs) as filt,
        mock.patch.object(
            bulk_eco_cost,
            "bulk_eco_cost_row",
            side_effect=lambda workflow, sr, row: _row(workflow, 1.0),
        ) as row,
    ):
        rows = bulk_eco_cost.bulk_eco_cost_rows_from_run_urls(run_urls)
    filt.assert_called_once()
    assert filt.call_args.kwargs["run_id__in"] == {"r1", "r2", "missing"}
    assert [r.workflow for r in rows] == ["A", "B"]
    assert [c.kwargs["sr"] for c in row.call_args_list] == srs


def test_a_bare_run_url_column_is_the_first_workflows():
    import pandas as pd

    df = pd.DataFrame({"Run URL": ["https://gooey.ai/a?run_id=r1", ""]})
    assert bulk_eco_cost.bulk_run_urls_from_output(
        [df], "Run URL", default_workflow="My Copilot"
    ) == [("My Copilot", "https://gooey.ai/a?run_id=r1", 1)]


def test_past_run_falls_back_to_sub_runs_when_the_output_has_no_estimates():
    import pandas as pd

    bulk_sr = mock.Mock(
        state=dict(run_urls=["u1"], output_columns={"run_url": "Run URL"})
    )
    workflows = [("Copilot", mock.Mock(id=1))]
    with (
        mock.patch.object(
            bulk_eco_cost, "bulk_workflow_labels", return_value=workflows
        ),
        mock.patch.object(
            bulk_eco_cost, "bulk_eco_cost_rows_from_run_urls", return_value=[]
        ),
        mock.patch.object(
            bulk_eco_cost,
            "bulk_eco_cost_rows_from_sub_runs",
            return_value=[_row("Copilot", 1.0)],
        ) as sub_runs,
    ):
        labels, rows = bulk_eco_cost.bulk_eco_cost_rows_for_past_run(
            bulk_sr, [pd.DataFrame({"Run URL": ["x"]})]
        )
    sub_runs.assert_called_once_with(bulk_sr, workflows)
    assert labels == ["Copilot"]
    assert [r.workflow for r in rows] == ["Copilot"]


def test_table_compares_carbon_and_lists_workflows_without_estimates():
    a, b = summarize_bulk_eco_costs(ROWS)
    header, *rows = bulk_eco_cost.bulk_eco_cost_table([a, b], missing=["C"])
    assert [row[1:3] for row in rows] == [["2", "×1.0"], ["4", "×2.0"], ["—", "—"]]
    missing = dict(zip(header, rows[-1]))
    assert (missing["Workflow"], missing["Runs"]) == ("C", "0")


def test_ranges_show_in_the_table_and_as_error_bars():
    rows = [
        _row("A", 2.0).model_copy(update=dict(co2e_grams_min=1.0, co2e_grams_max=5.0)),
        _row("A", 4.0).model_copy(update=dict(co2e_grams_min=2.0, co2e_grams_max=7.0)),
    ]
    with (
        mock.patch.object(bulk_eco_cost.gui, "write"),
        mock.patch.object(bulk_eco_cost.gui, "data_table") as table,
        mock.patch.object(bulk_eco_cost.gui, "expander", return_value=mock.MagicMock()),
        mock.patch.object(
            bulk_eco_cost.gui,
            "columns",
            side_effect=lambda n: [mock.MagicMock() for _ in range(n)],
        ),
        mock.patch.object(bulk_eco_cost.gui, "plotly_chart") as chart,
    ):
        bulk_eco_cost.render_bulk_eco_costs([r.model_dump() for r in rows])
    header, row = table.call_args.args[0]
    cells = dict(zip(header, row))
    assert cells["Carbon (g CO₂e)"] == "3 (1.5–6)"
    # no range was recorded for water
    assert cells["Water (mL)"] == "9"
    carbon, water = [c.args[0].data[0] for c in chart.call_args_list[:2]]
    assert list(carbon.error_y.array) == pytest.approx([3.0])
    assert list(carbon.error_y.arrayminus) == pytest.approx([1.5])
    assert water.error_y.array is None


def test_one_run_without_a_range_leaves_the_workflow_without_one():
    with_range = _row("A", 2.0).model_copy(
        update=dict(co2e_grams_min=1.0, co2e_grams_max=5.0)
    )
    (a,) = summarize_bulk_eco_costs([with_range, _row("A", 4.0)])
    assert a.ranges == {}


def test_table_of_one_workflow_has_nothing_to_compare():
    a, _ = summarize_bulk_eco_costs(ROWS)
    header, _ = bulk_eco_cost.bulk_eco_cost_table([a])
    assert "Carbon vs Lowest" not in header


def test_render_orders_by_the_bulk_runs_workflows_and_notes_missing_ones():
    with (
        mock.patch.object(bulk_eco_cost.gui, "write") as write,
        mock.patch.object(bulk_eco_cost.gui, "data_table") as table,
        mock.patch.object(bulk_eco_cost.gui, "expander", return_value=mock.MagicMock()),
        mock.patch.object(
            bulk_eco_cost.gui,
            "columns",
            side_effect=lambda n: [mock.MagicMock() for _ in range(n)],
        ),
        mock.patch.object(bulk_eco_cost.gui, "plotly_chart"),
    ):
        bulk_eco_cost.render_bulk_eco_costs(
            [r.model_dump() for r in ROWS], workflows=["B", "C", "A"]
        )
    assert [row[0] for row in table.call_args.args[0][1:]] == ["B", "A", "C"]
    assert "has no estimate" in write.call_args_list[0].kwargs["help"]


def test_workflows_past_the_palette_share_grey_instead_of_repeating_a_hue():
    colors = bulk_eco_cost.workflow_colors([str(i) for i in range(10)])
    assert list(colors.values())[:8] == bulk_eco_cost.WORKFLOW_COLORS
    assert colors["8"] == colors["9"] == bulk_eco_cost.OVERFLOW_COLOR


def test_past_run_lookup_returns_no_rows_when_it_fails():
    from recipes import BulkRunner

    with (
        mock.patch.object(
            BulkRunner.SavedRun.objects, "get", side_effect=ValueError("boom")
        ),
        mock.patch.object(BulkRunner, "capture_exception") as capture,
    ):
        past = BulkRunner.eco_costs_for_past_run("run", "uid")
    assert past == dict(workflows=[], rows=[])
    capture.assert_called_once()


@pytest.mark.parametrize(
    "run_state, expected_workflows",
    [("running", None), ("completed", ["A", "B"])],
)
def test_missing_workflows_are_only_listed_once_the_run_is_done(
    run_state, expected_workflows
):
    from daras_ai_v2.base import RecipeRunState
    from recipes import BulkRunner

    page = mock.MagicMock()
    page.get_run_state.return_value = RecipeRunState[run_state]
    state = dict(run_urls=["a", "b"], eco_costs=[ROWS[0].model_dump()])
    with (
        mock.patch.object(BulkRunner.gui, "session_state", state),
        mock.patch.object(BulkRunner, "bulk_workflows", return_value=["A", "B"]),
    ):
        eco_costs, workflows = BulkRunner.BulkRunnerPage._eco_costs(page)
    assert eco_costs == state["eco_costs"]
    assert workflows == expected_workflows
