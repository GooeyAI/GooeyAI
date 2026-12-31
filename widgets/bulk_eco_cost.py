"""Eco cost of a bulk run: its total, and each workflow's average per run.
Drawn by `BulkEcoCost.tsx`.
"""

import statistics
import typing
from collections import Counter

from fastapi import Body, HTTPException
from furl import furl
from pydantic import BaseModel, Field
from starlette.requests import Request

from bots.models import PublishedRun, SavedRun
from daras_ai_v2 import settings
from daras_ai_v2.query_params_util import extract_query_params
from gooey_gui.types.bulk_eco_cost_props import (
    BulkEcoCostReport,
    BulkEcoCostSummary,
    BulkEcoEstimate,
    BulkWorkflowCost,
)
from gooey_gui.types.eco_label_props import EcoCostProps
from routers.custom_api_router import CustomAPIRouter
from usage_costs.eco import CONFIDENCE_LEVELS, run_eco_costs


class BulkEcoCostRow(BaseModel):
    """One sub-run's price and eco estimate."""

    workflow_title: str
    cost_usd: float = Field(description="What the run was charged, in dollars.")
    input_tokens: int = Field(
        description="Tokens sent to the language models, cached ones included."
    )
    output_tokens: int = Field(description="Tokens the language models generated.")
    co2e_grams: BulkEcoEstimate = Field(
        description="Estimated carbon, in grams of CO₂e."
    )
    energy_wh: BulkEcoEstimate = Field(description="Estimated energy, in watt-hours.")
    water_ml: BulkEcoEstimate = Field(description="Estimated water, in millilitres.")
    confidence: typing.Literal["low", "medium", "high"] = Field(
        description="How sure the estimate is."
    )


app = CustomAPIRouter()


@app.post("/__/bulk-eco-cost", include_in_schema=False)
def bulk_eco_cost(request: Request, bulk_run_url: str = Body(embed=True)):
    from daras_ai_v2.gooey_builder import url_to_authorized_runs

    try:
        sr, _ = url_to_authorized_runs(request.user, bulk_run_url)
    except (
        AssertionError,
        KeyError,
        SavedRun.DoesNotExist,
        PublishedRun.DoesNotExist,
    ):
        raise HTTPException(status_code=404)
    csvs = get_bulk_eco_cost_args(sr)
    if not csvs:
        return {
            "eco_cost": None,
            "costs": [],
            "methodology_url": settings.ECO_COST_METHODOLOGY_URL,
        }
    workflow_titles = csv_workflow_titles(*csvs)
    return {
        "eco_cost": bulk_eco_cost_report(bulk_eco_cost_rows(workflow_titles)),
        "costs": bulk_workflow_costs(workflow_titles),
        "methodology_url": settings.ECO_COST_METHODOLOGY_URL,
    }


def get_bulk_eco_cost_args(sr: SavedRun) -> tuple[list[str], str] | None:
    """A bulk run's output CSVs and the name of their Run URL column, if it has both.

    Both come from the saved run, not the page's state: the form may have changed
    since the run, and results reach the page just before they are saved.
    """
    documents = sr.state.get("output_documents")
    column = (sr.state.get("output_columns") or {}).get("run_url")
    progress = sr.state.get("bulk_progress")
    if not (documents and column):
        return None
    if progress and not progress.get("completed_unit_runs"):
        return None
    return documents, column


def csv_workflow_titles(
    output_documents: list[str], run_url_column: str
) -> dict[str, str]:
    """The workflow title of each run linked in the output, by run_id."""
    # A single child run can cover several rows. Keep the first occurrence.
    workflow_titles = {}
    for document in output_documents:
        for workflow_title, run_id in _csv_runs(document, run_url_column):
            workflow_titles.setdefault(run_id, workflow_title)
    return workflow_titles


def bulk_workflow_costs(workflow_titles: dict[str, str]) -> list[BulkWorkflowCost]:
    prices = dict(
        SavedRun.objects.filter(run_id__in=workflow_titles, price__gt=0).values_list(
            "run_id", "price"
        )
    )
    by_workflow: dict[str, list[float]] = {}
    for run_id, workflow_title in workflow_titles.items():
        if run_id in prices:
            by_workflow.setdefault(workflow_title, []).append(
                prices[run_id] / settings.ADDON_CREDITS_PER_DOLLAR
            )
    return [
        BulkWorkflowCost(
            workflow_title=title, cost_usd=statistics.fmean(costs), run_cost_usd=costs
        )
        for title, costs in by_workflow.items()
    ]


def bulk_eco_cost_rows(workflow_titles: dict[str, str]) -> list[BulkEcoCostRow]:
    if not workflow_titles:
        return []

    costs = run_eco_costs(workflow_titles)
    # the same price that the bulk run's progress adds up to its run cost
    prices = dict(
        SavedRun.objects.filter(run_id__in=costs).values_list("run_id", "price")
    )
    return [
        _eco_row(
            cost,
            workflow_title,
            cost_usd=prices.get(run_id, 0) / settings.ADDON_CREDITS_PER_DOLLAR,
        )
        for run_id, workflow_title in workflow_titles.items()
        if (cost := costs.get(run_id))
    ]


def _csv_runs(document: str, column: str) -> typing.Iterator[tuple[str, str]]:
    """The (workflow_title, run_id) of each link in the "(workflow) Run URL" columns."""
    from recipes.BulkRunner import read_df_any

    df = read_df_any(document)
    for name, urls in df.filter(like=f") {column}").items():
        workflow_title = name.removeprefix("(").removesuffix(f") {column}")
        for url in urls:
            _, run_id, _ = extract_query_params(furl(url).query.params)
            if run_id:
                yield workflow_title, run_id


def _eco_row(
    eco: EcoCostProps, workflow_title: str, *, cost_usd: float
) -> BulkEcoCostRow:
    return BulkEcoCostRow(
        workflow_title=workflow_title,
        cost_usd=cost_usd,
        input_tokens=sum(m.input_tokens for m in eco.models),
        output_tokens=sum(m.output_tokens for m in eco.models),
        co2e_grams=BulkEcoEstimate(
            value=eco.co2e_grams, min=eco.co2e_min, max=eco.co2e_max
        ),
        energy_wh=BulkEcoEstimate(
            value=eco.energy_wh, min=eco.energy_wh_min, max=eco.energy_wh_max
        ),
        water_ml=BulkEcoEstimate(
            value=eco.water_ml, min=eco.water_ml_min, max=eco.water_ml_max
        ),
        confidence=eco.confidence,
    )


def bulk_eco_cost_report(rows: list[BulkEcoCostRow]) -> BulkEcoCostReport | None:
    if not rows:
        return None
    return BulkEcoCostReport(
        runs=len(rows),
        co2e_grams=_combine_estimates(sum, [r.co2e_grams for r in rows]),
        energy_wh=_combine_estimates(sum, [r.energy_wh for r in rows]),
        water_ml=_combine_estimates(sum, [r.water_ml for r in rows]),
        confidence=max((r.confidence for r in rows), key=CONFIDENCE_LEVELS.index),
        workflows=summarize_bulk_eco_costs(rows),
        methodology_url=settings.ECO_COST_METHODOLOGY_URL,
    )


def summarize_bulk_eco_costs(
    rows: typing.Iterable[BulkEcoCostRow],
) -> list[BulkEcoCostSummary]:
    by_workflow: dict[str, list[BulkEcoCostRow]] = {}
    for row in rows:
        by_workflow.setdefault(row.workflow_title, []).append(row)
    return [_summarize_workflow(w, group) for w, group in by_workflow.items()]


def _summarize_workflow(
    workflow_title: str, rows: list[BulkEcoCostRow]
) -> BulkEcoCostSummary:
    counts = Counter(r.confidence for r in rows)
    return BulkEcoCostSummary(
        workflow_title=workflow_title,
        runs=len(rows),
        cost_usd=statistics.fmean(r.cost_usd for r in rows),
        input_tokens=statistics.fmean(r.input_tokens for r in rows),
        output_tokens=statistics.fmean(r.output_tokens for r in rows),
        co2e_grams=_combine_estimates(statistics.fmean, [r.co2e_grams for r in rows]),
        energy_wh=_combine_estimates(statistics.fmean, [r.energy_wh for r in rows]),
        water_ml=_combine_estimates(statistics.fmean, [r.water_ml for r in rows]),
        confidence=max(counts, key=CONFIDENCE_LEVELS.index),
        confidence_counts={
            level: counts[level] for level in CONFIDENCE_LEVELS if counts[level]
        },
        run_co2e_grams=[r.co2e_grams.value for r in rows],
        run_cost_usd=[r.cost_usd for r in rows],
    )


def _combine_estimates(
    combine: typing.Callable[[typing.Iterable[float]], float],
    estimates: list[BulkEcoEstimate],
) -> BulkEcoEstimate:
    return BulkEcoEstimate(
        value=combine(e.value for e in estimates),
        min=combine(e.min for e in estimates),
        max=combine(e.max for e in estimates),
    )
