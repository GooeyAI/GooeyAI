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

import statistics
import typing
from collections import Counter

import gooey_gui as gui
from pydantic import BaseModel, Field

from usage_costs.eco import CONFIDENCE_LEVELS, run_eco_cost
from widgets.plotly_theme import apply_consistent_styling

if typing.TYPE_CHECKING:
    import pandas as pd

    from bots.models import SavedRun


class BulkEcoCostRow(BaseModel):
    """One sub-run's eco estimate. Each min and max is the estimate's likely
    range, not a hard limit."""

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
    co2e_grams: float = Field(description="Estimated carbon, in grams of CO₂e.")
    co2e_grams_min: float | None = None
    co2e_grams_max: float | None = None
    energy_wh: float = Field(description="Estimated energy, in watt-hours.")
    energy_wh_min: float | None = None
    energy_wh_max: float | None = None
    water_ml: float = Field(description="Estimated water, in millilitres.")
    water_ml_min: float | None = None
    water_ml_max: float | None = None
    confidence: typing.Literal["low", "medium", "high"] = Field(
        description="How sure the estimate is."
    )


class BulkEcoCostSummary(BaseModel):
    """The mean of one workflow's rows."""

    workflow: str
    runs: int
    input_tokens: float
    output_tokens: float
    co2e_grams: float
    energy_wh: float
    water_ml: float
    # each estimate's mean (min, max); without the ones whose runs have no range
    ranges: dict[str, tuple[float, float]]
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
        co2e_grams=eco.co2e_grams,
        co2e_grams_min=eco.co2e_min,
        co2e_grams_max=eco.co2e_max,
        energy_wh=eco.energy_wh,
        energy_wh_min=eco.energy_wh_min,
        energy_wh_max=eco.energy_wh_max,
        water_ml=eco.water_ml,
        water_ml_min=eco.water_ml_min,
        water_ml_max=eco.water_ml_max,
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


def summarize_bulk_eco_costs(
    rows: typing.Iterable[BulkEcoCostRow],
) -> list[BulkEcoCostSummary]:
    by_workflow: dict[str, list[BulkEcoCostRow]] = {}
    for row in rows:
        by_workflow.setdefault(row.workflow, []).append(row)
    return [
        BulkEcoCostSummary(
            workflow=workflow,
            runs=len(group),
            input_tokens=statistics.fmean(r.input_tokens for r in group),
            output_tokens=statistics.fmean(r.output_tokens for r in group),
            co2e_grams=statistics.fmean(r.co2e_grams for r in group),
            energy_wh=statistics.fmean(r.energy_wh for r in group),
            water_ml=statistics.fmean(r.water_ml for r in group),
            ranges={
                attr: bounds
                for attr in ("co2e_grams", "energy_wh", "water_ml")
                if (bounds := _mean_range(group, attr))
            },
            confidence=max((r.confidence for r in group), key=CONFIDENCE_LEVELS.index),
            confidence_counts={
                level: n
                for level, n in sorted(
                    Counter(r.confidence for r in group).items(),
                    key=lambda kv: CONFIDENCE_LEVELS.index(kv[0]),
                )
            },
        )
        for workflow, group in by_workflow.items()
    ]


def _mean_range(rows: list[BulkEcoCostRow], attr: str) -> tuple[float, float] | None:
    lows = [getattr(r, attr + "_min") for r in rows]
    highs = [getattr(r, attr + "_max") for r in rows]
    if None in lows or None in highs:
        return None
    return statistics.fmean(lows), statistics.fmean(highs)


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

    help_text = (
        "Estimated environmental cost of each workflow, averaged over the "
        "input rows it ran, from the tokens its language models used. "
        "The range in brackets is where the real figure likely lies. "
        "Confidence is the least sure row's."
    )
    if missing:
        help_text += (
            " A workflow showing — has no estimate: no language model tokens "
            "were recorded for its runs (they may have failed or never run)."
        )
    gui.write("##### 🌱 Eco Cost", help=help_text)
    gui.data_table(bulk_eco_cost_table(summaries, missing))
    _render_eco_charts(summaries, rows)


def bulk_eco_cost_table(
    summaries: list[BulkEcoCostSummary], missing: list[str] = ()
) -> list[list]:
    """Cells for `gui.data_table`, the header row first."""
    import html

    lowest = min((s.co2e_grams for s in summaries if s.co2e_grams), default=None)
    compare = len(summaries) > 1 and lowest
    header = ["Workflow", "Carbon (g CO₂e)"]
    if compare:
        header.append("Carbon vs Lowest")
    header += [
        "Water (mL)",
        "Energy (Wh)",
        "Confidence",
        "Runs",
        "Tokens In",
        "Tokens Out",
    ]

    cells = [header]
    for s in summaries:
        row = [html.escape(s.workflow), _fmt_estimate(s, "co2e_grams")]
        if compare:
            row.append(f"×{s.co2e_grams / lowest:.1f}")
        row += [
            _fmt_estimate(s, "water_ml"),
            _fmt_estimate(s, "energy_wh"),
            _fmt_confidence(s),
            s.runs,
            round(s.input_tokens),
            round(s.output_tokens),
        ]
        cells.append(row)
    for w in missing:
        row = ["—"] * len(header)
        row[0] = html.escape(w)
        # the data table shows a falsy 0 as blank
        row[header.index("Runs")] = "0"
        cells.append(row)
    return cells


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
    """One bar per workflow on each metric: its average per input row. Carbon
    is the one to compare, so the rest are folded away."""
    import plotly.graph_objects as go

    workflows = [s.workflow for s in summaries]
    colors = workflow_colors(workflows)

    def workflow_chart(attr: str, title: str, unit: str) -> None:
        values = [getattr(s, attr) for s in summaries]
        # the likely range, when every workflow has one
        ranges = [s.ranges[attr] for s in summaries if attr in s.ranges]
        if len(ranges) == len(summaries):
            error_y = dict(
                type="data",
                symmetric=False,
                array=[high - v for v, (_, high) in zip(values, ranges)],
                arrayminus=[v - low for v, (low, _) in zip(values, ranges)],
                color="#6b6b6b",
                thickness=1.5,
                width=6,
            )
        else:
            error_y = None
        fig = go.Figure(
            data=[
                go.Bar(
                    x=workflows,
                    y=values,
                    marker=dict(color=[colors[w] for w in workflows], cornerradius=4),
                    error_y=error_y,
                    customdata=[s.runs for s in summaries],
                    hovertemplate="%{y:.3g} "
                    + unit
                    + " per row<br>over %{customdata} rows<extra>%{x}</extra>",
                )
            ],
            layout=dict(
                title=dict(
                    text=f"{title} / row" + ("" if unit == "tokens" else f" ({unit})"),
                    font=dict(size=14),
                ),
                height=320,
                margin=dict(l=0, r=0, t=48, b=0),
                bargap=0.35,
                showlegend=False,
                xaxis=dict(type="category", automargin=True),
                yaxis=dict(rangemode="tozero", gridcolor="#eeeeee"),
                # beside the error bar, which would cross the bar's own text
                annotations=[
                    dict(
                        x=workflow,
                        y=value,
                        text=_fmt(value),
                        yshift=10,
                        xanchor="left" if error_y else "center",
                        xshift=6 if error_y else 0,
                        showarrow=False,
                        font=dict(color="#191919"),
                    )
                    for workflow, value in zip(workflows, values)
                ],
            ),
        )
        _style(fig)
        fig.update_xaxes(showspikes=False)
        fig.update_layout(hovermode="closest")
        gui.plotly_chart(fig)

    def spread_chart() -> None:
        # each workflow's spread of carbon across its rows, a dot per row
        fig = go.Figure(
            data=[
                go.Box(
                    name=workflow,
                    y=[r.co2e_grams for r in rows if r.workflow == workflow],
                    boxpoints="all",
                    jitter=0.4,
                    pointpos=0,
                    marker_color=colors[workflow],
                    hovertemplate="%{y:.3g} g CO₂e<extra>%{x}</extra>",
                )
                for workflow in workflows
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
        fig.update_layout(hovermode="closest")
        gui.plotly_chart(fig)

    carbon, *others = ECO_METRICS
    workflow_chart(*carbon)
    with gui.expander("More charts", key="eco-cost-more-charts"):
        charts = [lambda m=m: workflow_chart(*m) for m in others] + [spread_chart]
        for ix in range(0, len(charts), 2):
            for col, chart in zip(gui.columns(2), charts[ix : ix + 2]):
                with col:
                    chart()


def _style(fig) -> None:
    apply_consistent_styling(fig)
    # transparent, so the chart sits on the page's own background
    fig.update_layout(paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")


def _fmt(value: float) -> str:
    if value >= 100:
        return f"{value:,.0f}"
    return f"{value:.3g}"


def _fmt_estimate(s: BulkEcoCostSummary, attr: str) -> str:
    value = _fmt(getattr(s, attr))
    if attr not in s.ranges:
        return value
    low, high = s.ranges[attr]
    return f"{value} ({_fmt(low)}–{_fmt(high)})"


def _fmt_confidence(s: BulkEcoCostSummary) -> str:
    if len(s.confidence_counts) == 1:
        return s.confidence
    breakdown = ", ".join(f"{n} {level}" for level, n in s.confidence_counts.items())
    return f"{s.confidence} ({breakdown})"
