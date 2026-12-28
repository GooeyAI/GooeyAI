import json
from unittest import mock

import pandas as pd
import pytest

from daras_ai_v2 import settings
from gooey_gui.types.eco_label_props import (
    EcoCostProps,
    EcoModelTokens,
    RunBillingProps,
)
from widgets import bulk_eco_cost
from widgets.bulk_eco_cost import (
    BulkEcoCostRow,
    BulkEcoEstimate,
    summarize_bulk_eco_costs,
)


def _row(workflow_title, co2e, *, cost_usd=0.01, inp=100, out=50, confidence="high"):
    return BulkEcoCostRow(
        workflow_title=workflow_title,
        cost_usd=cost_usd,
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
    _row("A", 1.0, cost_usd=0.02, inp=100, out=40),
    _row("B", 4.0, confidence="medium"),
    _row("A", 3.0, cost_usd=0.05, inp=300, out=60, confidence="low"),
]


@pytest.mark.django_db
def test_rows_use_all_csv_runs_and_keep_estimate_ranges():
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
    with mock.patch.object(
        bulk_eco_cost, "run_eco_costs", return_value={"first": eco}
    ) as costs:
        (row,) = bulk_eco_cost.bulk_eco_cost_rows({"first": "A", "second": "B"})
    assert list(costs.call_args.args[0]) == ["first", "second"]
    assert row.model_dump() == dict(
        workflow_title="A",
        cost_usd=0,
        input_tokens=30,
        output_tokens=3,
        co2e_grams=dict(value=2, min=1, max=3),
        energy_wh=dict(value=5, min=4, max=6),
        water_ml=dict(value=8, min=7, max=9),
        confidence="low",
    )


@pytest.mark.django_db
def test_costs_cover_charged_runs_without_estimates():
    from bots.models import SavedRun, Workflow

    for run_id, price in [("one", 2), ("two", 4), ("failed", 0)]:
        SavedRun.objects.create(
            run_id=run_id, uid="owner", workflow=Workflow.VIDEO_BOTS, price=price
        )
    titles = {"one": "A", "two": "A", "failed": "A", "missing": "B"}
    assert bulk_eco_cost.bulk_eco_cost_rows(titles) == []
    (cost,) = bulk_eco_cost.bulk_workflow_costs(titles)
    assert (cost.workflow_title, cost.run_cost_usd) == ("A", [0.02, 0.04])
    assert cost.cost_usd == pytest.approx(0.03)


def test_summary_is_the_mean_per_workflow_and_its_least_sure_confidence():
    a, b = summarize_bulk_eco_costs(ROWS)
    assert (a.workflow_title, a.runs, a.input_tokens, a.output_tokens) == (
        "A",
        2,
        200,
        50,
    )
    assert a.cost_usd == pytest.approx(0.035)
    assert a.run_cost_usd == [0.02, 0.05]
    assert a.co2e_grams.model_dump() == pytest.approx(dict(value=2, min=1, max=6))
    assert a.energy_wh.model_dump() == pytest.approx(dict(value=4, min=2, max=12))
    assert a.water_ml.model_dump() == pytest.approx(dict(value=6, min=3, max=18))
    assert (a.confidence, a.confidence_counts) == ("low", {"high": 1, "low": 1})
    assert (b.workflow_title, b.runs, b.confidence) == ("B", 1, "medium")


STATE = dict(output_documents=["out.csv"], output_columns={"run_url": "Link"})


def _endpoint(state):
    with (
        mock.patch(
            "daras_ai_v2.workflow_url_input.url_to_runs",
            return_value=(mock.Mock(), mock.Mock(state=state), None),
        ),
        mock.patch.object(bulk_eco_cost, "csv_workflow_titles") as lookup,
        mock.patch.object(bulk_eco_cost, "bulk_eco_cost_rows", return_value=ROWS),
        mock.patch.object(bulk_eco_cost, "bulk_workflow_costs", return_value=[]),
    ):
        return bulk_eco_cost.bulk_eco_cost(mock.Mock(), "https://example.com/bulk/")[
            "eco_cost"
        ], lookup


@pytest.mark.django_db
def test_endpoint_hides_private_runs():
    from fastapi import HTTPException

    from app_users.models import AppUser
    from bots.models import SavedRun, Workflow
    from payments.models import Subscription
    from payments.plans import PricingPlan
    from recipes.BulkRunner import BulkRunnerPage
    from workspaces.models import Workspace

    owner, other = [
        AppUser.objects.create(uid=uid, is_anonymous=False, balance=0)
        for uid in ("owner", "other")
    ]
    workspace = Workspace(name="Team", created_by=owner)
    workspace.create_with_owner()
    workspace.subscription = Subscription.objects.create(
        plan=PricingPlan.TEAM.db_value, payment_provider=1, external_id="x"
    )
    workspace.save()
    BulkRunnerPage.get_root_pr()
    url = SavedRun.objects.create(
        run_id="private",
        uid=owner.uid,
        workflow=Workflow.BULK_RUNNER,
        workspace=workspace,
    ).get_app_url()

    for user in (None, other):
        with pytest.raises(HTTPException) as exc:
            bulk_eco_cost.bulk_eco_cost(mock.Mock(user=user), url)
        assert exc.value.status_code == 404
    assert bulk_eco_cost.bulk_eco_cost(mock.Mock(user=owner), url) == {
        "eco_cost": None,
        "costs": [],
        "methodology_url": settings.ECO_COST_METHODOLOGY_URL,
    }


def test_endpoint_reads_the_output_from_the_saved_run():
    eco, lookup = _endpoint(STATE)
    lookup.assert_called_once_with(["out.csv"], "Link")
    assert (eco.runs, eco.confidence) == (3, "low")
    assert eco.co2e_grams.model_dump() == pytest.approx(dict(value=8, min=4, max=24))
    assert [(w.workflow_title, w.run_co2e_grams) for w in eco.workflows] == [
        ("A", [1, 3]),
        ("B", [4]),
    ]


@pytest.mark.django_db
def test_endpoint_returns_costs_without_eco_estimates():
    from bots.models import SavedRun, Workflow

    SavedRun.objects.create(
        run_id="one", uid="owner", workflow=Workflow.VIDEO_BOTS, price=2
    )
    with (
        mock.patch(
            "daras_ai_v2.workflow_url_input.url_to_runs",
            return_value=(mock.Mock(), mock.Mock(state=STATE), None),
        ),
        mock.patch.object(bulk_eco_cost, "_csv_runs", return_value=[("A", "one")]),
    ):
        response = bulk_eco_cost.bulk_eco_cost(mock.Mock(), "https://example.com/bulk/")
    assert response["eco_cost"] is None
    assert [c.model_dump() for c in response["costs"]] == [
        dict(workflow_title="A", cost_usd=0.02, run_cost_usd=[0.02])
    ]


@pytest.mark.parametrize(
    "state",
    [
        {},
        STATE | dict(output_columns={"price": "Price"}),
        STATE | dict(bulk_progress={"completed_unit_runs": 0}),
    ],
)
def test_endpoint_skips_runs_with_nothing_to_estimate(state):
    eco, lookup = _endpoint(state)
    assert eco is None
    lookup.assert_not_called()


@pytest.mark.django_db
@pytest.mark.parametrize(
    "url",
    ["", "https://example.com/nope", "https://example.com/bulk/?run_id=x&uid=y"],
)
def test_endpoint_404s_on_unknown_runs(url):
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc:
        bulk_eco_cost.bulk_eco_cost(mock.Mock(user=None), url)
    assert exc.value.status_code == 404


def test_cache_key_changes_with_the_output():
    from recipes.BulkRunner import BulkRunnerPage

    page = object.__new__(BulkRunnerPage)
    keys = []
    for documents in (["a.csv"], ["a.csv"], ["b.csv"]):
        page.current_sr = mock.Mock(state=STATE | dict(output_documents=documents))
        keys.append(page._eco_cache_key())
    assert keys[0] == keys[1] != keys[2]


def test_eco_component_only_mounts_in_run_cost():
    from recipes import BulkRunner

    assert "eco_costs" not in BulkRunner.BulkRunnerPage.ResponseModel.model_fields
    with (
        mock.patch.object(BulkRunner, "gui") as gui,
        mock.patch.object(BulkRunner, "render_bulk_runner_progress"),
    ):
        files = ["https://example.com/out.csv"]
        gui.session_state = dict(output_documents=files)
        page = object.__new__(BulkRunner.BulkRunnerPage)
        page.current_sr = mock.Mock(run_id="run")
        page.current_sr.uid = "user"
        page.current_sr.state = dict(
            output_documents=files, output_columns={"run_url": "Run URL"}
        )
        page.current_app_url = mock.Mock(return_value="https://example.com/bulk/")
        page.get_run_cost_credits = mock.Mock(return_value=12)
        page.run_billing_props = mock.Mock(return_value=RunBillingProps(balance="$1"))
        BulkRunner.BulkRunnerPage.render_output(page)
        gui.model_component.assert_not_called()
        BulkRunner.BulkRunnerPage.render_run_cost(page)
    (props,) = gui.model_component.call_args.args
    assert props._component == "BulkEcoCost"
    assert props.cache_key
    assert props.model_dump(exclude={"cache_key"}) == dict(
        credits=12,
        cost_usd=0.12,
        billing=RunBillingProps(balance="$1").model_dump(),
        bulk_run_url="https://example.com/bulk/",
        has_results=True,
        has_run_url=True,
    )
    gui.data_table.assert_called_once_with(files[0])


@pytest.mark.django_db
def test_batch_estimates_keep_each_runs_usage_separate(django_assert_num_queries):
    from bots.models import SavedRun, Workflow
    from usage_costs.models import ModelCategory, ModelPricing, ModelSku, UsageCost

    pricing = ModelPricing.objects.create(
        model_id="gpt-4o",
        model_name="gpt-4o",
        sku=ModelSku.llm_completion,
        category=ModelCategory.LLM,
        unit_cost=1,
    )
    for run_id, tokens, price in [
        ("first", 50, 3),
        ("second", 100, 7),
        ("input", 200, 9),
    ]:
        sr = SavedRun.objects.create(
            run_id=run_id,
            uid="owner",
            workflow=Workflow.VIDEO_BOTS,
            surface=SavedRun.Surface.bulk,
            price=price,
        )
        UsageCost.objects.create(
            saved_run=sr,
            pricing=pricing,
            quantity=tokens,
            unit_cost=1,
            unit_quantity=1,
            dollar_amount=0,
        )
    link = "https://example.com/?run_id={}&uid=owner".format
    csvs = [
        pd.DataFrame(
            {
                "Custom link": [link("input"), ""],
                "(A) Custom link": [link("first")] * 2,
                "(B) Custom link": ["", "invalid"],
            }
        ),
        pd.DataFrame(
            {
                "(B) Custom link": [link("second")],
                "(C) Custom link": [link("missing")],
            }
        ),
    ]
    with (
        mock.patch("recipes.BulkRunner.read_df_any", side_effect=csvs),
        django_assert_num_queries(3),
    ):
        titles = bulk_eco_cost.csv_workflow_titles(["1.csv", "2.csv"], "Custom link")
        rows = bulk_eco_cost.bulk_eco_cost_rows(titles)
    assert [(r.workflow_title, r.output_tokens, r.cost_usd) for r in rows] == [
        ("A", 50, 0.03),
        ("B", 100, 0.07),
    ]


@pytest.mark.parametrize("documents", [[], ["out.csv"]])
def test_one_credit_opens_modal_without_fetching_when_no_csv_runs(documents):
    import gooey_gui as gui
    from recipes.BulkRunner import BulkRunnerPage

    page = object.__new__(BulkRunnerPage)
    page.current_sr = mock.Mock(price=0, state={"output_columns": {"price": "Price"}})
    page.get_price_roundoff = mock.Mock(return_value=1)
    page.run_billing_props = mock.Mock(return_value=RunBillingProps())
    page.current_app_url = mock.Mock(return_value="https://example.com/bulk/")
    response = gui.renderer(page.render_run_cost, state={"output_documents": documents})
    node = json.loads(response.body)["children"][-1]
    assert node["name"] == "BulkEcoCost"
    assert node["props"] == dict(
        billing=RunBillingProps().model_dump(),
        credits=1,
        cost_usd=0.01,
        bulk_run_url="https://example.com/bulk/",
        cache_key=None,
        has_results=bool(documents),
        has_run_url=False,
    )
    assert b"/account/" not in response.body
