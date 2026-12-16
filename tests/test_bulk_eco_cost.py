from unittest import mock

import pytest

from gooey_gui.types.eco_label_props import EcoCostProps, EcoModelTokens
from usage_costs import eco as eco_service
from usage_costs.models import ModelSku, UsageCost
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


def test_past_run_only_counts_valid_linked_runs_once():
    import pandas as pd

    from bots.models import SavedRun
    from daras_ai_v2 import workflow_url_input

    bulk = mock.Mock(
        state=dict(run_urls=["workflow"], output_columns={"run_url": "Link"}),
        uid="u",
        workspace_id=12,
    )
    url = "https://gooey.ai/a?run_id=r1&uid=u"
    df = pd.DataFrame(
        {
            "Link": [url.replace("r1", "input")] * 5,
            "(Copilot (eco)) Link": [
                url,
                url,
                url.replace("uid=u", "uid=other"),
                url.replace("gooey.ai", "example.org").replace("r1", "r2"),
                url.replace("r1", "missing"),
            ],
        }
    )
    sr = mock.Mock(pk=31, run_id="r1", get_app_url=lambda: url)
    other = mock.Mock(run_id="r2", get_app_url=lambda: url.replace("r1", "r2"))
    with (
        mock.patch.object(
            workflow_url_input,
            "url_to_runs",
            return_value=(None, mock.Mock(id=7), None),
        ),
        mock.patch.object(SavedRun.objects, "filter", return_value=[sr, other]) as filt,
        mock.patch.object(
            bulk_eco_cost, "run_eco_costs", return_value={31: mock.sentinel.eco}
        ) as batch,
        mock.patch.object(bulk_eco_cost, "_eco_row", return_value=ROWS[0]) as row,
    ):
        assert bulk_eco_cost.bulk_eco_cost_rows_for_past_run(bulk, [df]) == [ROWS[0]]
    filt.assert_called_once_with(
        run_id__in={"r1", "r2", "missing"},
        uid="u",
        workspace_id=12,
        parent_id__in={7},
        surface=SavedRun.Surface.bulk,
        created_at__gte=bulk.created_at,
        created_at__lte=bulk.updated_at,
    )
    batch.assert_called_once_with([31])
    row.assert_called_once_with(mock.sentinel.eco, "Copilot (eco)", url, 1)


def test_bare_run_url_is_only_used_for_a_single_legacy_workflow():
    import pandas as pd

    df = pd.DataFrame({"Run URL": ["https://gooey.ai/a?run_id=r1&uid=u", ""]})
    assert list(
        bulk_eco_cost.bulk_run_urls_from_output([df], "Run URL", allow_bare=True)
    ) == [("1", "https://gooey.ai/a?run_id=r1&uid=u", 1)]
    assert not list(
        bulk_eco_cost.bulk_run_urls_from_output([df], "Run URL", allow_bare=False)
    )


@pytest.mark.parametrize("column", ["Run URL", "Missing", None])
def test_no_usable_links_never_triggers_sub_run_discovery(column):
    import pandas as pd
    from bots.models import SavedRun

    bulk = mock.Mock(
        state=dict(run_urls=["workflow"], output_columns={"run_url": column}), uid="u"
    )
    df = pd.DataFrame(
        {"Run URL": ["", None, "invalid", "https://gooey.ai/?run_id=x&uid=other"]}
    )
    with mock.patch.object(SavedRun.objects, "filter") as filt:
        assert bulk_eco_cost.bulk_eco_cost_rows_for_past_run(bulk, [df]) == []
    filt.assert_not_called()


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


def test_past_run_lookup_returns_no_rows_when_it_fails():
    from recipes import BulkRunner

    with (
        mock.patch.object(
            BulkRunner,
            "_cached_eco_costs_for_past_run",
            side_effect=ValueError("boom"),
        ),
        mock.patch.object(BulkRunner, "capture_exception") as capture,
    ):
        past = BulkRunner.eco_costs_for_past_run(mock.Mock(pk=1))
    assert past == []
    capture.assert_called_once()


def test_past_run_lookup_caches_results_but_not_failures():
    from daras_ai_v2 import redis_cache
    from recipes import BulkRunner

    store = {}
    redis = mock.MagicMock()
    redis.get.side_effect = store.get
    redis.set.side_effect = lambda key, value, ex: store.update({key: value})
    rows = [ROWS[0]]
    with (
        mock.patch.object(redis_cache, "get_redis_cache", return_value=redis),
        mock.patch.object(BulkRunner.SavedRun.objects, "get"),
        mock.patch.object(BulkRunner, "capture_exception"),
        mock.patch.object(
            BulkRunner, "map_parallel", side_effect=[ValueError("boom"), []]
        ) as download,
        mock.patch.object(
            BulkRunner, "bulk_eco_cost_rows_for_past_run", return_value=rows
        ),
    ):
        results = [BulkRunner.eco_costs_for_past_run(mock.Mock(pk=1)) for _ in range(3)]
    expected = [row.model_dump() for row in rows]
    assert results == [[], expected, expected]
    assert download.call_count == 2


@pytest.mark.parametrize("stored", [[], [ROWS[0].model_dump()]])
def test_completed_run_uses_stored_estimates_even_after_form_edits(stored):
    from recipes import BulkRunner

    state = dict(run_urls=["new-workflow"], eco_costs=stored)
    with mock.patch.object(BulkRunner.gui, "session_state", state):
        assert BulkRunner.BulkRunnerPage._eco_costs(mock.Mock()) == stored


def test_legacy_run_without_url_column_skips_spreadsheet_download():
    from recipes import BulkRunner

    page = mock.Mock()
    page.current_sr.state = {
        "output_columns": {"text": "Answer"},
        "output_documents": ["file"],
        "run_urls": ["workflow"],
    }
    with (
        mock.patch.object(BulkRunner.gui, "session_state", {}),
        mock.patch.object(BulkRunner.gui, "run_in_thread") as lookup,
    ):
        assert BulkRunner.BulkRunnerPage._eco_costs(page) is None
    lookup.assert_not_called()


def test_estimation_failure_is_reported_to_sentry_without_interrupting_run():
    error = ValueError("query failed")
    with (
        mock.patch.object(UsageCost.objects, "filter", side_effect=error),
        mock.patch.object(eco_service, "capture_exception") as capture,
    ):
        assert bulk_eco_cost.bulk_eco_cost_row(workflow="A", sr=mock.Mock(pk=1)) is None
    capture.assert_called_once_with(error)


def test_no_token_usage_skips_model_lookup_without_reporting_an_error(
    db, django_assert_num_queries
):
    with (
        mock.patch.object(eco_service, "capture_exception") as capture,
        django_assert_num_queries(1),
    ):
        assert eco_service.run_eco_costs([-1]) == {}
    capture.assert_not_called()


@pytest.mark.parametrize("count", [1, 100])
def test_eco_lookup_batches_usage_and_specs(count, db, django_assert_num_queries):
    from bots.models import SavedRun, Workflow

    runs = SavedRun.objects.bulk_create(
        [
            SavedRun(workflow=Workflow.VIDEO_BOTS, run_id=f"eco-{i}")
            for i in range(count)
        ]
    )
    _record_usage(
        runs,
        "claude-sonnet-5",
        {
            ModelSku.llm_prompt: [2, 3],
            ModelSku.llm_cache_write: [1, 2],
            ModelSku.llm_cached_prompt: [20],
            ModelSku.llm_completion: [3],
        },
    )
    ids = [run.pk for run in runs]
    with django_assert_num_queries(2):
        results = eco_service.run_eco_costs(ids)
    assert set(results) == set(ids)
    for result in results.values():
        (tokens,) = result.models
        assert tokens.input_tokens == 28
        assert tokens.cached_input_tokens == 20
        assert tokens.output_tokens == 3


def test_failed_model_does_not_discard_other_runs(db):
    from bots.models import SavedRun, Workflow

    bad = SavedRun.objects.create(workflow=Workflow.VIDEO_BOTS, run_id="bad")
    good = SavedRun.objects.create(workflow=Workflow.VIDEO_BOTS, run_id="good")
    _record_usage([bad], "missing-model", {ModelSku.llm_prompt: [10]})
    _record_usage([good], "claude-sonnet-5", {ModelSku.llm_prompt: [20]})
    with mock.patch.object(eco_service, "capture_exception") as capture:
        results = eco_service.run_eco_costs([bad.pk, good.pk])
    assert list(results) == [good.pk]
    capture.assert_called_once()


def _record_usage(runs, model_id, quantities):
    from ai_models.models import ModelProvider
    from usage_costs.models import ModelCategory, ModelPricing

    for sku, amounts in quantities.items():
        pricing = ModelPricing.objects.create(
            model_id=model_id,
            sku=sku,
            unit_cost=1,
            category=ModelCategory.LLM,
            provider=ModelProvider.openai,
            model_name="test-model",
        )
        UsageCost.objects.bulk_create(
            [
                UsageCost(
                    saved_run=run,
                    pricing=pricing,
                    quantity=quantity,
                    unit_cost=1,
                    unit_quantity=1,
                    dollar_amount=quantity,
                )
                for run in runs
                for quantity in amounts
            ]
        )
