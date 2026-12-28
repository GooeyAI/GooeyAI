from __future__ import annotations

from typing import ClassVar, Literal

from pydantic import BaseModel

from gooey_gui.types.eco_label_props import RunBillingProps


class BulkEcoCostProps(BaseModel):
    """The bulk runner's "Run cost = …" and the eco cost modal it opens. The modal
    fetches its `BulkEcoCostReport` from `/__/bulk-eco-cost` when opened."""

    _component: ClassVar[Literal["BulkEcoCost"]] = "BulkEcoCost"

    credits: int
    cost_usd: float
    billing: RunBillingProps
    bulk_run_url: str
    # hash of the run's output, so the browser knows when to fetch the report again;
    # None when there is nothing to estimate
    cache_key: str | None = None
    has_results: bool
    has_run_url: bool


class BulkWorkflowCost(BaseModel):
    """What one workflow's charged runs cost, with or without an eco estimate."""

    workflow_title: str
    cost_usd: float  # the mean per run
    run_cost_usd: list[float]


class BulkEcoEstimate(BaseModel):
    """An estimate and its likely range, as ecocost returns them."""

    value: float
    min: float
    max: float


class BulkEcoCostSummary(BaseModel):
    """The mean across one workflow's runs with estimates."""

    workflow_title: str
    runs: int
    cost_usd: float  # what a run was charged
    input_tokens: float  # includes cached tokens
    output_tokens: float
    co2e_grams: BulkEcoEstimate
    energy_wh: BulkEcoEstimate
    water_ml: BulkEcoEstimate
    # a workflow is as sure as its least sure run
    confidence: Literal["low", "medium", "high"]
    confidence_counts: dict[str, int]
    # each run's own figures, for the spread charts
    run_co2e_grams: list[float]
    run_cost_usd: list[float]


class BulkEcoCostReport(BaseModel):
    """A bulk run's eco cost: the total, and the mean per run of each workflow."""

    runs: int
    co2e_grams: BulkEcoEstimate
    energy_wh: BulkEcoEstimate
    water_ml: BulkEcoEstimate
    confidence: Literal["low", "medium", "high"]
    workflows: list[BulkEcoCostSummary]
    methodology_url: str
