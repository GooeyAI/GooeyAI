"""Eco cost of a bulk run, per workflow: the mean across its rows, and charts
that compare the workflows side by side.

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
            return list(dict.fromkeys(w for w, _ in urls)), rows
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
) -> list[tuple[str, str]]:
    """(workflow label, sub-run url) for each run in the output spreadsheets.
    BulkRunner names columns `(<workflow label>) <column>`; older runs have a
    bare `<column>`, which is the first workflow's."""
    suffix = f") {run_url_column}"
    ret = []
    for df in dfs:
        for col in df.columns:
            if col == run_url_column:
                workflow = default_workflow
            elif col.startswith("(") and col.endswith(suffix):
                workflow = col[1 : -len(suffix)]
            else:
                continue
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
    for sr in sub_runs:
        row = bulk_eco_cost_row(workflow=label_by_parent_id[sr.parent_id], sr=sr)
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

    gui.write(
        "##### 🌱 Eco Cost",
        help="Mean estimated environmental cost per run of each workflow, "
        "from the tokens each run's language models used. "
        "Confidence is the least sure run's.",
    )
    with gui.div(className="table-responsive"):
        gui.table(bulk_eco_cost_table(summaries, missing))
    if missing:
        gui.caption(
            "No estimate for "
            + ", ".join(f"**{w}**" for w in missing)
            + ": no language model tokens were recorded for "
            + ("its" if len(missing) == 1 else "their")
            + " runs (they may have failed)."
        )
    _render_eco_charts(summaries, rows)


def bulk_eco_cost_table(
    summaries: list[BulkEcoCostSummary], missing: list[str] = ()
) -> pd.DataFrame:
    import html

    import pandas as pd

    lowest = min((s.co2e_grams for s in summaries if s.co2e_grams), default=None)
    compare = len(summaries) > 1 and lowest
    records = [
        {
            "Workflow": html.escape(s.workflow),
            "Runs": s.runs,
            "Tokens In": f"{s.input_tokens:,.0f}",
            "Tokens Out": f"{s.output_tokens:,.0f}",
            "Carbon (g CO₂e)": _fmt(s.co2e_grams),
            "Water (mL)": _fmt(s.water_ml),
            "Energy (Wh)": _fmt(s.energy_wh),
            "Confidence": _fmt_confidence(s),
        }
        | ({"Carbon vs Lowest": f"×{s.co2e_grams / lowest:.1f}"} if compare else {})
        for s in summaries
    ]
    records += [
        {"Workflow": html.escape(w), "Runs": 0}
        | {k: "—" for k in records[0] if k not in ("Workflow", "Runs")}
        for w in missing
    ]
    return pd.DataFrame(records)


def _render_eco_charts(
    summaries: list[BulkEcoCostSummary], rows: list[BulkEcoCostRow]
) -> None:
    import plotly.graph_objects as go

    labels = [s.workflow for s in summaries]
    colors = [COLOR_PALETTE[i % len(COLOR_PALETTE)] for i in range(len(labels))]

    def bar_chart(title: str, traces: list) -> None:
        fig = go.Figure(
            data=traces,
            layout=dict(
                title=dict(text=title, font=dict(size=14)),
                barmode="group",
                height=300,
                margin=dict(l=0, r=0, t=40, b=0),
                legend=dict(orientation="h", y=-0.15, x=0),
            ),
        )
        apply_consistent_styling(fig)
        fig.update_layout(hovermode="closest")
        gui.plotly_chart(fig)

    def metric_bar(attr: str, unit: str) -> go.Bar:
        # mean per workflow, with the spread between its runs as the error bar
        return go.Bar(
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
            hovertemplate="%{y:.3g} " + unit + "<extra>%{x}</extra>",
        )

    if len(summaries) > 1:
        _render_head_to_head(summaries, colors)

    col1, col2 = gui.columns(2)
    with col1:
        bar_chart(
            "Tokens / run",
            [
                go.Bar(
                    name="In",
                    x=labels,
                    y=[s.input_tokens for s in summaries],
                    marker_color="#45B7D1",
                    hovertemplate="%{y:,.0f} in<extra>%{x}</extra>",
                ),
                go.Bar(
                    name="Out",
                    x=labels,
                    y=[s.output_tokens for s in summaries],
                    marker_color="#9B59B6",
                    hovertemplate="%{y:,.0f} out<extra>%{x}</extra>",
                ),
            ],
        )
    with col2:
        bar_chart("Carbon / run (g CO₂e)", [metric_bar("co2e_grams", "g")])
    col1, col2 = gui.columns(2)
    with col1:
        bar_chart("Water / run (mL)", [metric_bar("water_ml", "mL")])
    with col2:
        bar_chart("Energy / run (Wh)", [metric_bar("energy_wh", "Wh")])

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
                    hovertemplate="%{y:.3g} g<extra>%{x}</extra>",
                )
                for label, color in zip(labels, colors)
            ],
            layout=dict(
                title=dict(text="Carbon per run (g CO₂e)", font=dict(size=14)),
                showlegend=False,
                height=340,
                margin=dict(l=0, r=0, t=40, b=0),
            ),
        )
        apply_consistent_styling(fig)
        fig.update_layout(hovermode="closest")
        gui.plotly_chart(fig)


HEAD_TO_HEAD_METRICS = [
    # attr, label, unit
    ("co2e_grams", "Carbon", "g CO₂e"),
    ("water_ml", "Water", "mL"),
    ("energy_wh", "Energy", "Wh"),
    ("input_tokens", "Tokens In", "tokens"),
    ("output_tokens", "Tokens Out", "tokens"),
]


def head_to_head_shares(summaries: list[BulkEcoCostSummary]) -> dict[str, list[float]]:
    """Each workflow's mean as a % of the highest workflow's, per metric."""
    ret = {}
    for attr, _, _ in HEAD_TO_HEAD_METRICS:
        values = [getattr(s, attr) for s in summaries]
        top = max(values) or 1
        ret[attr] = [v / top * 100 for v in values]
    return ret


def _render_head_to_head(summaries: list[BulkEcoCostSummary], colors: list[str]):
    """Every workflow against the others on every metric, in one chart."""
    import plotly.graph_objects as go

    shares = head_to_head_shares(summaries)
    metric_labels = [label for _, label, _ in HEAD_TO_HEAD_METRICS]
    fig = go.Figure(
        data=[
            go.Bar(
                name=s.workflow,
                x=metric_labels,
                y=[shares[attr][i] for attr, _, _ in HEAD_TO_HEAD_METRICS],
                customdata=[
                    f"{_fmt(getattr(s, attr))} {unit}"
                    for attr, _, unit in HEAD_TO_HEAD_METRICS
                ],
                marker_color=colors[i],
                hovertemplate="%{customdata} (%{y:.0f}%)<extra>"
                + s.workflow
                + "</extra>",
            )
            for i, s in enumerate(summaries)
        ],
        layout=dict(
            title=dict(
                text="Workflows compared (% of the highest, per run)",
                font=dict(size=14),
            ),
            barmode="group",
            height=360,
            margin=dict(l=0, r=0, t=40, b=0),
            yaxis=dict(ticksuffix="%", range=[0, 105]),
            legend=dict(orientation="h", y=-0.12, x=0),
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
