"""Eco cost of a bulk run, per workflow: each workflow's average per run,
as a table and as charts that compare the workflows side by side.

The bulk run only saves links to its workflow runs. The estimates are worked out
from their usage each time the page asks, so they follow ecocost's updates.
Bulk runs from before the links were saved don't show an eco cost.
"""

from __future__ import annotations

import html
import statistics
import typing
from collections import Counter

import gooey_gui as gui
from furl import furl
from pydantic import BaseModel, Field

from daras_ai_v2 import settings
from gooey_gui.types.eco_label_props import EcoCostProps
from usage_costs.eco import CONFIDENCE_LEVELS, run_eco_costs
from widgets.plotly_theme import apply_consistent_styling

if typing.TYPE_CHECKING:
    import plotly.graph_objects as go

    from bots.models import SavedRun


class BulkEcoEstimate(BaseModel):
    """An estimate and its likely range, as ecocost returns them."""

    value: float = Field(description="Best estimate.")
    min: float = Field(description="Low end of the likely range, not a hard limit.")
    max: float = Field(description="High end of the likely range, not a hard limit.")


class BulkWorkflowRun(BaseModel):
    """One run that a bulk run started."""

    workflow: str = Field(
        description="The workflow's title, as in the output columns. "
        "Use `workflow_url` to identify the workflow."
    )
    workflow_url: str = Field(description="The workflow's URL, as given in `run_urls`.")
    run_url: str = Field(description="The run's URL.")
    row: int = Field(
        description="The input row it ran, starting from 1 and counted across all documents.",
    )


class BulkEcoCostRow(BaseModel):
    """One run's eco estimate."""

    workflow: str
    run_url: str
    input_tokens: int
    output_tokens: int
    co2e_grams: BulkEcoEstimate
    energy_wh: BulkEcoEstimate
    water_ml: BulkEcoEstimate
    confidence: typing.Literal["low", "medium", "high"]


class BulkEcoCostSummary(BaseModel):
    """The mean across one workflow's runs with estimates."""

    workflow: str
    runs: int
    input_tokens: float
    output_tokens: float
    co2e_grams: BulkEcoEstimate
    energy_wh: BulkEcoEstimate
    water_ml: BulkEcoEstimate
    # a workflow is as sure as its least sure run
    confidence: typing.Literal["low", "medium", "high"]
    confidence_counts: dict[str, int]


def eco_cost_rows(sr: SavedRun) -> list[BulkEcoCostRow]:
    """The estimates of a run, or of each run that a bulk run started."""
    from bots.models import SavedRun, Workflow

    if sr.workflow == Workflow.BULK_RUNNER:
        runs = _bulk_workflow_runs(sr)
    else:
        runs = {sr.run_id: (Workflow(sr.workflow).label, sr.get_app_url())}
    pks = dict(
        SavedRun.objects.filter(run_id__in=runs, uid=sr.uid).values_list("run_id", "pk")
    )
    estimates = run_eco_costs(list(pks.values()))
    return [
        _eco_row(eco, workflow, run_url)
        for run_id, (workflow, run_url) in runs.items()
        # runs that used no language model have no estimate
        if (eco := estimates.get(pks.get(run_id)))
    ]


def _bulk_workflow_runs(bulk_sr: SavedRun) -> dict[str, tuple[str, str]]:
    """Each run's id, with its workflow's title and its URL."""
    return {
        furl(run["run_url"]).query.params.get("run_id"): (
            run["workflow"],
            run["run_url"],
        )
        for run in bulk_sr.state.get("workflow_runs") or []
    }


def _eco_row(eco: EcoCostProps, workflow: str, run_url: str) -> BulkEcoCostRow:
    return BulkEcoCostRow(
        workflow=workflow,
        run_url=run_url,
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


def render_bulk_eco_costs(rows: list[BulkEcoCostRow]) -> None:
    if not rows:
        return
    summaries = summarize_bulk_eco_costs(rows)
    help_text = f"""
Estimated environmental impact of each workflow, shown as the mean per run. **Lower values are better.**

The mean includes only runs with estimates. A run can cover multiple input rows.

- **Range (in brackets):** The actual value is likely to fall within this range.
- **Confidence:** Reliability of the estimate.

Estimates are based on language model usage only. <a target="_blank" href="{settings.ECO_COST_METHODOLOGY_URL}">View the EcoCost methodology</a>.
"""
    gui.write("##### 🌱 Eco Cost · Aggregate: Mean", help=help_text)
    gui.data_table(bulk_eco_cost_table(summaries))
    _render_eco_charts(summaries, rows)
    # separates it from the bulk run's results below
    gui.write("---")


def summarize_bulk_eco_costs(
    rows: typing.Iterable[BulkEcoCostRow],
) -> list[BulkEcoCostSummary]:
    by_workflow: dict[str, list[BulkEcoCostRow]] = {}
    for row in rows:
        by_workflow.setdefault(row.workflow, []).append(row)
    return [_summarize_workflow(w, group) for w, group in by_workflow.items()]


def _summarize_workflow(
    workflow: str, rows: list[BulkEcoCostRow]
) -> BulkEcoCostSummary:
    counts = Counter(r.confidence for r in rows)
    return BulkEcoCostSummary(
        workflow=workflow,
        runs=len(rows),
        input_tokens=statistics.fmean(r.input_tokens for r in rows),
        output_tokens=statistics.fmean(r.output_tokens for r in rows),
        co2e_grams=_mean_estimate([r.co2e_grams for r in rows]),
        energy_wh=_mean_estimate([r.energy_wh for r in rows]),
        water_ml=_mean_estimate([r.water_ml for r in rows]),
        confidence=max(counts, key=CONFIDENCE_LEVELS.index),
        confidence_counts={
            level: counts[level] for level in CONFIDENCE_LEVELS if counts[level]
        },
    )


def _mean_estimate(estimates: list[BulkEcoEstimate]) -> BulkEcoEstimate:
    return BulkEcoEstimate(
        value=statistics.fmean(e.value for e in estimates),
        min=statistics.fmean(e.min for e in estimates),
        max=statistics.fmean(e.max for e in estimates),
    )


def bulk_eco_cost_table(summaries: list[BulkEcoCostSummary]) -> list[list]:
    """Cells for `gui.data_table`, the header row first."""
    carbon = [s.co2e_grams.value for s in summaries]
    lowest = min(filter(None, carbon), default=None)
    compare = len(summaries) > 1 and lowest

    rows = []
    for s in summaries:
        row = {
            "Workflow": html.escape(s.workflow),
            "Carbon (g CO₂e)": _fmt_estimate(s.co2e_grams),
        }
        if compare:
            row["Carbon vs Lowest"] = f"×{s.co2e_grams.value / lowest:.1f}"
        row |= {
            "Water (mL)": _fmt_estimate(s.water_ml),
            "Energy (Wh)": _fmt_estimate(s.energy_wh),
            "Confidence": _fmt_confidence(s),
            "Runs": s.runs,
            "Tokens In": round(s.input_tokens),
            "Tokens Out": round(s.output_tokens),
        }
        rows.append(row)

    header = list(rows[0])
    return [header] + [list(row.values()) for row in rows]


def _fmt_estimate(e: BulkEcoEstimate) -> str:
    return f"{_fmt(e.value)} ({_fmt(e.min)}–{_fmt(e.max)})"


def _fmt_confidence(s: BulkEcoCostSummary) -> str:
    if len(s.confidence_counts) == 1:
        return s.confidence
    breakdown = ", ".join(f"{n} {level}" for level, n in s.confidence_counts.items())
    return f"{s.confidence} ({breakdown})"


ECO_METRICS = [
    # attr, title, unit
    ("co2e_grams", "Carbon", "g CO₂e"),
    ("water_ml", "Water", "mL"),
    ("energy_wh", "Energy", "Wh"),
    ("input_tokens", "Tokens In", "tokens"),
    ("output_tokens", "Tokens Out", "tokens"),
]


def _render_eco_charts(
    summaries: list[BulkEcoCostSummary], rows: list[BulkEcoCostRow]
) -> None:
    """Carbon is the one to compare, so the rest are folded away."""
    colors = workflow_colors([s.workflow for s in summaries])
    carbon, *others = [
        _workflow_chart(summaries, colors, *metric) for metric in ECO_METRICS
    ]
    others.append(_carbon_spread_chart(rows, colors))

    gui.plotly_chart(carbon)
    with (
        gui.div(className="my-3"),
        gui.expander("More charts", key="eco-cost-more-charts"),
    ):
        for ix in range(0, len(others), 2):
            for col, chart in zip(gui.columns(2), others[ix : ix + 2]):
                with col:
                    gui.plotly_chart(chart)


# Categorical hues in a fixed order, checked for colour-blind separation as
# adjacent bars on a white chart: blue, orange, aqua, yellow, magenta, green,
# violet, red. Workflows past the eighth share a neutral grey rather than a
# cycled hue that would repeat another workflow's colour.
WORKFLOW_COLORS = [
    "#257de0",
    "#f47230",
    "#00b894",
    "#f2a600",
    "#ee7fac",
    "#008a17",
    "#6a4ce2",
    "#ec4647",
]
OVERFLOW_COLOR = "#9c9c9c"


def workflow_colors(workflows: list[str]) -> dict[str, str]:
    return {
        w: WORKFLOW_COLORS[i] if i < len(WORKFLOW_COLORS) else OVERFLOW_COLOR
        for i, w in enumerate(workflows)
    }


def _workflow_chart(
    summaries: list[BulkEcoCostSummary],
    colors: dict[str, str],
    attr: str,
    title: str,
    unit: str,
) -> go.Figure:
    """Each bar shows one workflow's average per run."""
    import plotly.graph_objects as go

    workflows = [s.workflow for s in summaries]
    values = [getattr(s, attr) for s in summaries]
    if isinstance(values[0], BulkEcoEstimate):
        error_y = _error_bars(values)
        values = [e.value for e in values]
        title = f"{title} per run ({unit})"
        # beside the error bar, which would cross the bar's own text
        label_position = dict(xanchor="left", xshift=6)
    else:
        # tokens are counted, not estimated, so they have no range
        error_y = None
        title = f"{title} per run"
        label_position = dict(xanchor="center", xshift=0)

    fig = go.Figure(
        data=[
            go.Bar(
                x=workflows,
                y=values,
                marker=dict(color=[colors[w] for w in workflows], cornerradius=4),
                error_y=error_y,
                customdata=[s.runs for s in summaries],
                hovertemplate=(
                    f"Average per run: %{{y:.3g}} {unit}"
                    "<br>Runs: %{customdata}<extra>%{x}</extra>"
                ),
            )
        ],
        layout=dict(
            title=dict(text=title, font=dict(size=14)),
            height=320,
            margin=dict(l=0, r=0, t=48, b=0),
            bargap=0.35,
            showlegend=False,
            xaxis=dict(type="category", automargin=True),
            yaxis=dict(rangemode="tozero", gridcolor="#eeeeee"),
            annotations=[
                dict(
                    x=workflow,
                    y=value,
                    text=_fmt(value),
                    yshift=10,
                    showarrow=False,
                    font=dict(color="#191919"),
                    **label_position,
                )
                for workflow, value in zip(workflows, values)
            ],
        ),
    )
    _style(fig)
    fig.update_xaxes(showspikes=False)
    return fig


def _error_bars(estimates: list[BulkEcoEstimate]) -> dict:
    return dict(
        type="data",
        symmetric=False,
        array=[e.max - e.value for e in estimates],
        arrayminus=[e.value - e.min for e in estimates],
        color="#6b6b6b",
        thickness=1.5,
        width=6,
    )


def _carbon_spread_chart(
    rows: list[BulkEcoCostRow], colors: dict[str, str]
) -> go.Figure:
    """Each dot shows the carbon estimate for one run."""
    import plotly.graph_objects as go

    fig = go.Figure(
        data=[
            go.Box(
                name=workflow,
                y=[r.co2e_grams.value for r in rows if r.workflow == workflow],
                boxpoints="all",
                jitter=0.4,
                pointpos=0,
                marker_color=color,
                hovertemplate="%{y:.3g} g CO₂e<extra>%{x}</extra>",
            )
            for workflow, color in colors.items()
        ],
        layout=dict(
            title=dict(text="Carbon spread (g CO₂e)", font=dict(size=14)),
            showlegend=False,
            height=320,
            margin=dict(l=0, r=0, t=40, b=0),
            yaxis=dict(rangemode="tozero", gridcolor="#eeeeee"),
        ),
    )
    _style(fig)
    return fig


def _style(fig: go.Figure) -> None:
    apply_consistent_styling(fig)
    fig.update_layout(
        hovermode="closest",
        # transparent, so the chart sits on the page's own background
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
    )


def _fmt(value: float) -> str:
    if value >= 100:
        return f"{value:,.0f}"
    return f"{value:.3g}"
