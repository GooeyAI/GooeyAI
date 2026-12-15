"""Eco cost of a bulk run, per workflow: each workflow's average per input row,
as a table and as charts that compare the workflows side by side.

Each sub-run's estimate is recorded on the response as it finishes, so the
summary fills in live and survives without recomputing every sub-run on read.
Bulk runs from before that have no record, so their estimates are computed on
read from their sub-runs: the URLs in the output spreadsheet's "Run URL"
columns when there are any, else the runs the bulk run's user made of each
workflow while the bulk run was going.
"""

from __future__ import annotations

import html
import statistics
import typing
from collections import Counter

import gooey_gui as gui
from pydantic import BaseModel, Field

from daras_ai_v2 import settings
from usage_costs.eco import CONFIDENCE_LEVELS, run_eco_cost
from widgets.plotly_theme import apply_consistent_styling

if typing.TYPE_CHECKING:
    import pandas as pd
    import plotly.graph_objects as go

    from bots.models import SavedRun


class BulkEcoEstimate(BaseModel):
    """An estimate and its likely range, as ecocost returns them."""

    value: float = Field(description="Best estimate.")
    min: float = Field(description="Low end of the likely range, not a hard limit.")
    max: float = Field(description="High end of the likely range, not a hard limit.")


class BulkEcoCostRow(BaseModel):
    """One sub-run's eco estimate."""

    workflow: str = Field(
        description="The workflow's title, as in the output columns. "
        "Use `workflow_url` to identify the workflow."
    )
    workflow_url: str | None = Field(
        None, description="The workflow's URL, as given in `run_urls`."
    )
    run_url: str = Field(description="The run that this estimate is for.")
    row: int | None = Field(
        None,
        description="The input row it ran, starting from 1 and counted across all documents.",
    )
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


class BulkEcoCostSummary(BaseModel):
    """The mean of one workflow's rows."""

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


def bulk_eco_cost_row(
    *,
    workflow: str,
    sr: SavedRun,
    row: int | None = None,
    workflow_url: str | None = None,
) -> BulkEcoCostRow | None:
    eco = run_eco_cost(sr)
    if not eco:
        return None
    return BulkEcoCostRow(
        workflow=workflow,
        workflow_url=workflow_url,
        run_url=sr.get_app_url(),
        row=row,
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


def bulk_eco_cost_rows_for_past_run(
    bulk_sr: SavedRun, dfs: typing.Iterable[pd.DataFrame] | None = None
) -> tuple[list[str], list[BulkEcoCostRow]]:
    """For a bulk run from before eco costs were recorded: every workflow's
    label, and its sub-runs' estimates, from the URLs in the output
    spreadsheets, else from the sub-runs found by lineage."""
    state = bulk_sr.state
    run_urls = state.get("run_urls") or []
    workflows = bulk_workflow_labels(run_urls)
    run_url_column = (state.get("output_columns") or {}).get("run_url")
    if run_url_column and dfs is not None:
        urls = bulk_run_urls_from_output(
            dfs,
            run_url_column,
            default_workflow=workflows[0][0] if workflows else "1",
        )
        rows = bulk_eco_cost_rows_from_run_urls(urls)
        if rows:
            # older runs labelled their columns differently than BulkRunner does now
            return list(dict.fromkeys(w for w, _, _ in urls)), rows
    labels = [label for label, _ in workflows]
    return labels, bulk_eco_cost_rows_from_sub_runs(bulk_sr, workflows)


def bulk_workflow_labels(run_urls: list[str]) -> list[tuple[str, SavedRun | None]]:
    """Each workflow's label, as BulkRunner names its output columns, and run."""
    from daras_ai_v2.workflow_url_input import url_to_runs

    ret = []
    used_labels: set[str] = set()
    for url_ix, url in enumerate(run_urls):
        try:
            _, sr, pr = url_to_runs(url)
        except Exception:
            sr = pr = None
        label = make_unique_workflow_label(
            (pr and pr.title) or str(url_ix + 1), used_labels
        )
        ret.append((label, sr))
    return ret


def bulk_run_urls_from_output(
    dfs: typing.Iterable[pd.DataFrame],
    run_url_column: str,
    *,
    default_workflow: str,
) -> list[tuple[str, str, int]]:
    """(workflow label, sub-run url, row) for each run in the output spreadsheets.
    BulkRunner names columns `(<workflow label>) <column>`; older runs have a
    bare `<column>`, which is the first workflow's."""
    suffix = f") {run_url_column}"
    ret = []
    row_offset = 0
    for df in dfs:
        for col in df.columns:
            if col == run_url_column:
                workflow = default_workflow
            elif col.startswith("(") and col.endswith(suffix):
                workflow = col[1 : -len(suffix)]
            else:
                continue
            ret += [
                (workflow, url, row_offset + ix + 1)
                for ix, url in enumerate(df[col])
                if url and url != "None"
            ]
        row_offset += len(df)
    return ret


def bulk_eco_cost_rows_from_run_urls(
    run_urls: list[tuple[str, str, int]],
) -> list[BulkEcoCostRow]:
    import yarl

    from bots.models import SavedRun
    from daras_ai_v2.query_params_util import extract_query_params

    keys = []
    for workflow, url, row_number in run_urls:
        try:
            _, run_id, uid = extract_query_params(yarl.URL(str(url)).query)
        except ValueError:
            continue
        if run_id:
            keys.append((workflow, run_id, uid or None, row_number))
    saved_runs = {
        (sr.run_id, sr.uid): sr
        for sr in SavedRun.objects.filter(run_id__in={key[1] for key in keys})
    }
    rows = []
    for workflow, run_id, uid, row_number in keys:
        sr = saved_runs.get((run_id, uid))
        if not sr:
            continue
        row = bulk_eco_cost_row(workflow=workflow, sr=sr, row=row_number)
        if row:
            rows.append(row)
    return rows


def bulk_eco_cost_rows_from_sub_runs(
    bulk_sr: SavedRun, workflows: list[tuple[str, SavedRun | None]]
) -> list[BulkEcoCostRow]:
    """Sub-runs have no link back to their bulk run, but each is a child of its
    workflow's run, made by the bulk run's user while the bulk run was going."""
    from django.db.models import Q

    from bots.models import SavedRun

    label_by_parent_id: dict[int, str] = {}
    for label, sr in workflows:
        if sr:
            label_by_parent_id.setdefault(sr.id, label)
    if not (label_by_parent_id and bulk_sr.created_at and bulk_sr.updated_at):
        return []

    sub_runs = SavedRun.objects.filter(
        # runs from before Surface.bulk have only the deprecated is_api_call
        Q(surface=SavedRun.Surface.bulk) | Q(is_api_call=True),
        parent_id__in=label_by_parent_id,
        uid=bulk_sr.uid,
        workspace_id=bulk_sr.workspace_id,
        created_at__gte=bulk_sr.created_at,
        created_at__lte=bulk_sr.updated_at,
    ).order_by("created_at")
    rows = []
    # BulkRunner runs the rows in order, so a workflow's nth run is its nth row
    row_numbers: Counter[str] = Counter()
    for sr in sub_runs:
        label = label_by_parent_id[sr.parent_id]
        row_numbers[label] += 1
        row = bulk_eco_cost_row(workflow=label, sr=sr, row=row_numbers[label])
        if row:
            rows.append(row)
    return rows


def make_unique_workflow_label(title: str, used_labels: set[str]) -> str:
    label = title
    suffix = 2
    while label in used_labels:
        label = f"{title} - {suffix}"
        suffix += 1
    used_labels.add(label)
    return label


def render_bulk_eco_costs(
    rows: list[dict] | None, workflows: list[str] | None = None
) -> None:
    """`workflows` is every workflow in the bulk run, in order, so the ones
    without an estimate still show."""
    if not rows:
        return
    rows = [BulkEcoCostRow.model_validate(r) for r in rows]
    summaries = summarize_bulk_eco_costs(rows)
    order = {w: i for i, w in enumerate(workflows or [])}
    summaries.sort(key=lambda s: order.get(s.workflow, len(order)))
    estimated = {s.workflow for s in summaries}
    missing = [w for w in workflows or [] if w not in estimated]

    help_text = """
Estimated environmental impact of each workflow, averaged per input row. **Lower values are better.**

- **Range (in brackets):** The actual value is likely to fall within this range.
- **Confidence:** Reliability of the estimate.
"""
    if missing:
        help_text += (
            "- **Not available (—):** No language model usage was recorded "
            "for this workflow.\n"
        )
    help_text += (
        "\nEstimates are based on language model usage only. "
        f'<a target="_blank" href="{settings.ECO_COST_METHODOLOGY_URL}">'
        "View the EcoCost methodology</a>."
    )
    gui.write("##### 🌱 Eco Cost", help=help_text)
    gui.data_table(bulk_eco_cost_table(summaries, missing))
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


def bulk_eco_cost_table(
    summaries: list[BulkEcoCostSummary], missing: typing.Iterable[str] = ()
) -> list[list]:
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
    for workflow in missing:
        # the data table shows a falsy 0 as blank, so "Runs" is text
        row = dict.fromkeys(header, "—")
        rows.append(row | {"Workflow": html.escape(workflow), "Runs": "0"})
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
    """A bar per workflow: its average per input row."""
    import plotly.graph_objects as go

    workflows = [s.workflow for s in summaries]
    values = [getattr(s, attr) for s in summaries]
    if isinstance(values[0], BulkEcoEstimate):
        error_y = _error_bars(values)
        values = [e.value for e in values]
        title = f"{title} / row ({unit})"
        # beside the error bar, which would cross the bar's own text
        label_position = dict(xanchor="left", xshift=6)
    else:
        # tokens are counted, not estimated, so they have no range
        error_y = None
        title = f"{title} / row"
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
                    f"%{{y:.3g}} {unit} per row"
                    "<br>over %{customdata} rows<extra>%{x}</extra>"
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
    """How much each workflow's carbon varies across its rows, a dot per row."""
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
