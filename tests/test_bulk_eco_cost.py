from unittest import mock

import pytest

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
        mock.patch.object(bulk_eco_cost.gui, "table") as table,
        mock.patch.object(bulk_eco_cost.gui, "div", return_value=mock.MagicMock()),
        mock.patch.object(
            bulk_eco_cost.gui,
            "columns",
            side_effect=lambda n: [mock.MagicMock() for _ in range(n)],
        ),
        mock.patch.object(bulk_eco_cost.gui, "plotly_chart") as chart,
    ):
        bulk_eco_cost.render_bulk_eco_costs([r.model_dump() for r in ROWS])
    df = table.call_args.args[0]
    assert list(df.columns)[0] == "Workflow"
    assert list(df.columns)[-2:] == ["Confidence", "Carbon vs Lowest"]
    first = df.iloc[0].tolist()
    assert first[:4] == ["A", 2, "200", "50"]
    assert first[-2] == "low (1 high, 1 low)"
    # carbon, water, energy, tokens in, tokens out, then the carbon spread
    assert chart.call_count == 6
    carbon = chart.call_args_list[0].args[0]
    assert [trace.name for trace in carbon.data] == ["A", "B"]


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


def test_series_put_each_workflows_runs_in_row_order():
    rows = [
        _row("A", 3.0).model_copy(update=dict(row=2)),
        _row("B", 4.0).model_copy(update=dict(row=1)),
        _row("A", 1.0).model_copy(update=dict(row=1)),
        _row("B", 5.0),  # row unknown: follows on from B's last
    ]
    series = bulk_eco_cost.bulk_eco_cost_series(rows, ["A", "B"], "co2e_grams")
    assert series == {"A": ([1, 2], [1.0, 3.0]), "B": ([1, 2], [4.0, 5.0])}


def test_table_compares_carbon_and_lists_workflows_without_estimates():
    a, b = summarize_bulk_eco_costs(ROWS)
    df = bulk_eco_cost.bulk_eco_cost_table([a, b], missing=["C"])
    assert df["Carbon vs Lowest"].tolist()[:2] == ["×1.0", "×2.0"]
    last = df.iloc[-1]
    assert (last["Workflow"], last["Runs"], last["Carbon (g CO₂e)"]) == ("C", 0, "—")


def test_render_orders_by_the_bulk_runs_workflows_and_notes_missing_ones():
    with (
        mock.patch.object(bulk_eco_cost.gui, "write"),
        mock.patch.object(bulk_eco_cost.gui, "caption") as caption,
        mock.patch.object(bulk_eco_cost.gui, "table") as table,
        mock.patch.object(bulk_eco_cost.gui, "div", return_value=mock.MagicMock()),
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
    assert table.call_args.args[0]["Workflow"].tolist() == ["B", "A", "C"]
    assert "**C**" in caption.call_args.args[0]
