"""Eco cost of a bulk run, per workflow: the mean across its rows, and charts
that compare the workflows side by side.

Each sub-run's estimate is recorded on the response as it finishes, so the
summary fills in live and survives without recomputing every sub-run on read.
Bulk runs from before that have no record, so their estimates are computed from
the sub-run URLs in the output spreadsheet's "Run URL" columns instead.
"""

from __future__ import annotations

import statistics
import typing
from collections import Counter

import gooey_gui as gui
from pydantic import BaseModel

from usage_costs.eco import CONFIDENCE_LEVELS, run_eco_cost
from widgets.plotly_theme import COLOR_PALETTE, apply_consistent_styling

if typing.TYPE_CHECKING:
    import pandas as pd

    from bots.models import SavedRun


class BulkEcoCostRow(BaseModel):
    """One sub-run's eco estimate."""

    workflow: str
    run_url: str
    input_tokens: int
    output_tokens: int
    co2e_grams: float
    energy_wh: float
    water_ml: float
    confidence: typing.Literal["low", "medium", "high"]


class BulkEcoCostSummary(BaseModel):
    """The mean of one workflow's rows."""

    workflow: str
    runs: int
    input_tokens: float
    output_tokens: float
    co2e_grams: float
    energy_wh: float
    water_ml: float
    # a workflow is as sure as its least sure run
    confidence: typing.Literal["low", "medium", "high"]
    confidence_counts: dict[str, int]


def bulk_eco_cost_row(*, workflow: str, sr: SavedRun) -> BulkEcoCostRow | None:
    eco = run_eco_cost(sr)
    if not eco:
        return None
    return BulkEcoCostRow(
        workflow=workflow,
        run_url=sr.get_app_url(),
        input_tokens=sum(m.input_tokens for m in eco.models),
        output_tokens=sum(m.output_tokens for m in eco.models),
        co2e_grams=eco.co2e_grams,
        energy_wh=eco.energy_wh,
        water_ml=eco.water_ml,
        confidence=eco.confidence,
    )


def bulk_run_urls_from_output(
    dfs: typing.Iterable[pd.DataFrame], run_url_column: str
) -> list[tuple[str, str]]:
    """(workflow label, sub-run url) for each run in the output spreadsheets,
    whose columns BulkRunner names `(<workflow label>) <column>`."""
    suffix = f") {run_url_column}"
    ret = []
    for df in dfs:
        for col in df.columns:
            if not (col.startswith("(") and col.endswith(suffix)):
                continue
            workflow = col[1 : -len(suffix)]
            ret += [(workflow, url) for url in df[col] if url and url != "None"]
    return ret


def bulk_eco_cost_rows_from_run_urls(
    run_urls: list[tuple[str, str]],
) -> list[BulkEcoCostRow]:
    import yarl

    from bots.models import SavedRun
    from daras_ai_v2.query_params_util import extract_query_params

    keys = []
    for workflow, url in run_urls:
        try:
            _, run_id, uid = extract_query_params(yarl.URL(str(url)).query)
        except ValueError:
            continue
        if run_id:
            keys.append((workflow, run_id, uid or None))
    saved_runs = {
        (sr.run_id, sr.uid): sr
        for sr in SavedRun.objects.filter(run_id__in={run_id for _, run_id, _ in keys})
    }
    rows = []
    for workflow, run_id, uid in keys:
        sr = saved_runs.get((run_id, uid))
        if not sr:
            continue
        row = bulk_eco_cost_row(workflow=workflow, sr=sr)
        if row:
            rows.append(row)
    return rows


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


def render_bulk_eco_costs(rows: list[dict] | None) -> None:
    if not rows:
        return
    summaries = summarize_bulk_eco_costs(BulkEcoCostRow.model_validate(r) for r in rows)

    gui.write(
        "##### 🌱 Eco Cost",
        help="Mean estimated environmental cost per run of each workflow, "
        "from the tokens each run's language models used. "
        "Confidence is the least sure run's.",
    )
    gui.data_table(
        [
            [
                "Workflow",
                "Runs",
                "Tokens In",
                "Tokens Out",
                "Carbon (g CO₂e)",
                "Water (mL)",
                "Energy (Wh)",
                "Confidence",
            ]
        ]
        + [
            [
                s.workflow,
                s.runs,
                round(s.input_tokens),
                round(s.output_tokens),
                _fmt(s.co2e_grams),
                _fmt(s.water_ml),
                _fmt(s.energy_wh),
                _fmt_confidence(s),
            ]
            for s in summaries
        ]
    )
    _render_eco_charts(summaries, [BulkEcoCostRow.model_validate(r) for r in rows])


def _render_eco_charts(
    summaries: list[BulkEcoCostSummary], rows: list[BulkEcoCostRow]
) -> None:
    import plotly.graph_objects as go
    from plotly.subplots import make_subplots

    labels = [s.workflow for s in summaries]
    colors = [COLOR_PALETTE[i % len(COLOR_PALETTE)] for i in range(len(labels))]

    # mean per workflow, with each run's spread as the error bar
    metrics = [
        ("co2e_grams", "Carbon (g CO₂e)"),
        ("water_ml", "Water (mL)"),
        ("energy_wh", "Energy (Wh)"),
    ]
    fig = make_subplots(
        rows=2,
        cols=2,
        subplot_titles=["Tokens / run"] + [title + " / run" for _, title in metrics],
        vertical_spacing=0.18,
    )
    fig.add_trace(
        go.Bar(
            name="Tokens In",
            x=labels,
            y=[s.input_tokens for s in summaries],
            marker_color="#45B7D1",
            hovertemplate="%{y:,.0f}",
        ),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Bar(
            name="Tokens Out",
            x=labels,
            y=[s.output_tokens for s in summaries],
            marker_color="#9B59B6",
            hovertemplate="%{y:,.0f}",
        ),
        row=1,
        col=1,
    )
    for i, (attr, title) in enumerate(metrics, start=1):
        fig.add_trace(
            go.Bar(
                name=title,
                x=labels,
                y=[getattr(s, attr) for s in summaries],
                error_y=dict(
                    type="data",
                    array=[
                        _stdev([getattr(r, attr) for r in rows if r.workflow == label])
                        for label in labels
                    ],
                    thickness=1,
                ),
                marker_color=colors,
                showlegend=False,
                hovertemplate="%{y:.3g}",
            ),
            row=(i // 2) + 1,
            col=(i % 2) + 1,
        )
    fig.update_layout(
        barmode="group",
        height=560,
        margin=dict(l=0, r=0, t=40, b=0),
        legend=dict(orientation="h", y=1.12, x=0),
    )
    apply_consistent_styling(fig)
    fig.update_layout(hovermode="closest")
    gui.plotly_chart(fig)

    # each run's carbon, so outliers and overlap between workflows show
    if len(rows) > len(labels):
        fig = go.Figure(
            data=[
                go.Box(
                    name=label,
                    y=[r.co2e_grams for r in rows if r.workflow == label],
                    boxpoints="all",
                    jitter=0.4,
                    pointpos=0,
                    marker_color=color,
                    hovertemplate="%{y:.3g} g",
                )
                for label, color in zip(labels, colors)
            ],
            layout=dict(
                title=dict(text="Carbon per run (g CO₂e)", font=dict(size=14)),
                showlegend=False,
                height=360,
                margin=dict(l=0, r=0, t=40, b=0),
            ),
        )
        apply_consistent_styling(fig)
        fig.update_layout(hovermode="closest")
        gui.plotly_chart(fig)


def _stdev(values: list[float]) -> float:
    return statistics.stdev(values) if len(values) > 1 else 0


def _fmt(value: float) -> str:
    if value >= 100:
        return f"{value:,.0f}"
    return f"{value:.3g}"


def _fmt_confidence(s: BulkEcoCostSummary) -> str:
    if len(s.confidence_counts) == 1:
        return s.confidence
    breakdown = ", ".join(f"{n} {level}" for level, n in s.confidence_counts.items())
    return f"{s.confidence} ({breakdown})"
