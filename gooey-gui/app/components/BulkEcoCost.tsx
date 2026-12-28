import "./BulkEcoCost.css";

import { useEffect, useState } from "react";
import type {
  BulkEcoCostProps,
  BulkEcoCostReport,
  BulkEcoCostSummary,
  BulkEcoEstimate,
  BulkWorkflowCost,
} from "@gooey-types/bulk_eco_cost_props";
import { EcoModalFrame, HelpTip, RunBilling, Tile, Tip } from "./EcoModal";
import { type BulkCosts, loadEcoCost } from "./bulkProgress/ecoCost";
import {
  carbonEquivalent,
  energyEquivalent,
  formatGrams,
  formatMl,
  formatTokens,
  formatUsd,
  formatWh,
  waterEquivalent,
} from "./ecoScale";

export function BulkEcoCost({
  credits,
  cost_usd,
  billing,
  bulk_run_url,
  cache_key,
  has_results,
  has_run_url,
}: BulkEcoCostProps) {
  const [open, setOpen] = useState(false);
  const cost = `${credits} ${credits === 1 ? "credit" : "credits"}`;
  return (
    <div className="text-muted">
      Run cost ={" "}
      <button
        type="button"
        className="btn btn-link p-0 border-0 align-baseline"
        aria-haspopup="dialog"
        title="View run cost and environmental impact"
        onClick={() => setOpen(true)}
      >
        {cost}
      </button>
      {open && (
        <EcoModalFrame
          wide={!!cache_key}
          onClose={() => setOpen(false)}
          subtitle={
            <>
              {/* before the first run there is nobody to name yet */}
              {has_results && <RunBilling billing={billing} />}
            </>
          }
        >
          {cache_key ? (
            <Estimate
              key={cache_key}
              bulkRunUrl={bulk_run_url}
              cacheKey={cache_key}
              cost={cost}
              costUsd={cost_usd}
            />
          ) : (
            <>
              <TotalCost
                label={has_results ? "Total cost" : "Estimated cost"}
                cost={cost}
                costUsd={cost_usd}
              />
              <NoEstimate has_results={has_results} has_run_url={has_run_url} />
            </>
          )}
        </EcoModalFrame>
      )}
    </div>
  );
}

/** Estimates are looked up from the run links in the output CSV, so without
 * that column there is nothing to show; say how to add it. */
function NoEstimate({
  has_results,
  has_run_url,
}: {
  has_results: boolean;
  has_run_url: boolean;
}) {
  if (has_results && has_run_url) {
    return (
      <p className="text-muted mb-0">
        No environmental estimates are available for this run yet.
      </p>
    );
  }
  return (
    <div className="gooey-bulk-eco-howto">
      <h3 className="gooey-eco-h3">
        {has_results
          ? "This run’s output has no Run URL column"
          : "See the environmental impact of your run"}
      </h3>
      <p>
        Eco cost and the cost charts are worked out from the link to each run,
        so the output needs a <strong>Run URL</strong> column.
      </p>
      <ol>
        <li>
          Close this window and scroll to <strong>Output Columns</strong>, below
          your input spreadsheet.
        </li>
        <li>
          Open the dropdown and select <strong>Run URL</strong>.
        </li>
        <li>
          Press <strong>Run</strong>. When it finishes, open the run cost again.
        </li>
      </ol>
      {has_results && (
        <p className="gooey-bulk-eco-howto-note">
          The column can’t be added to this run, and running again uses credits.
        </p>
      )}
    </div>
  );
}

function Estimate({
  bulkRunUrl,
  cacheKey,
  cost,
  costUsd,
}: {
  bulkRunUrl: string;
  cacheKey: string;
  cost: string;
  costUsd: number;
}) {
  const [result, setResult] = useState<BulkCosts | "error" | null>(null);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let active = true;
    loadEcoCost(bulkRunUrl, cacheKey).then(
      (costs) => active && setResult(costs),
      () => active && setResult("error")
    );
    return () => {
      active = false;
    };
  }, [bulkRunUrl, cacheKey, attempt]);

  if (result === "error") {
    return (
      <div className="small text-muted mb-3">
        Run cost · {cost}. Couldn’t load eco cost.{" "}
        <button
          className="btn btn-link btn-sm p-0"
          type="button"
          onClick={() => {
            setResult(null);
            setAttempt(attempt + 1);
          }}
        >
          Retry
        </button>
      </div>
    );
  }
  if (!result) {
    return (
      <div
        className="d-flex align-items-center gap-2 small text-muted mb-3"
        role="status"
      >
        <span className="spinner-border spinner-border-sm" aria-hidden="true" />
        Calculating eco cost…
      </div>
    );
  }
  if (!result.eco_cost)
    return (
      <>
        <TotalCost label="Total cost" cost={cost} costUsd={costUsd} />
        <div className="gooey-bulk-eco-charts">
          <BarChart {...COST_CHART} workflows={result.costs} />
          <SpreadChart {...COST_SPREAD_CHART} workflows={result.costs} />
        </div>
        <p className="small text-muted mb-0">
          Eco cost isn’t available for these runs.{" "}
          {result.costs.length
            ? "It only covers language models we can estimate."
            : "None of them were charged, so they may have failed."}{" "}
          <a href={result.methodology_url} target="_blank" rel="noreferrer">
            How we estimate
          </a>
        </p>
      </>
    );
  return (
    <EcoReport
      eco={result.eco_cost}
      costs={result.costs}
      cost={cost}
      costUsd={costUsd}
    />
  );
}

function TotalCost({
  label,
  cost,
  costUsd,
}: {
  label: string;
  cost: string;
  costUsd: number;
}) {
  return (
    <div className="gooey-eco-stat">
      <div className="gooey-eco-stat-label">{label}</div>
      <div className="gooey-eco-stat-value">{formatUsd(costUsd)}</div>
      <div className="gooey-eco-stat-range">{cost}</div>
    </div>
  );
}

/** The batch's totals, laid out like the agent's eco modal, then the same
 * figures averaged per run so the workflows can be compared. */
function EcoReport({
  eco,
  costs,
  cost,
  costUsd,
}: {
  eco: BulkEcoCostReport;
  costs: BulkWorkflowCost[];
  cost: string;
  costUsd: number;
}) {
  const { co2e_grams, water_ml, energy_wh, workflows } = eco;
  // the table's own costs, so the two agree, then the workflows it leaves out
  const estimated = new Set(workflows.map((w) => w.workflow_title));
  const chartCosts = [
    ...workflows,
    ...costs.filter((c) => !estimated.has(c.workflow_title)),
  ];
  const water = waterEquivalent(water_ml.value);
  const energy = energyEquivalent(energy_wh.value);
  return (
    <>
      <div className="gooey-eco-headline">
        <div className="gooey-eco-stat">
          <div className="gooey-eco-stat-label">Total cost</div>
          <div className="gooey-eco-stat-value">{formatUsd(costUsd)}</div>
          <div className="gooey-eco-stat-range">
            {cost} · {plural(eco.runs, "run")} with estimates ·{" "}
            {plural(workflows.length, "workflow")}
          </div>
        </div>
        <div className="gooey-eco-stat">
          <div className="gooey-eco-stat-label">
            Eco cost{" "}
            <HelpTip
              content="Estimates cover language model usage only."
              label="What the eco cost covers"
            />
          </div>
          <div className="gooey-eco-stat-value gooey-eco-green">
            {formatGrams(co2e_grams.value)}{" "}
            <span className="gooey-eco-unit">
              CO<sub>2</sub>e
            </span>
          </div>
          <div className="gooey-eco-stat-range">
            range {formatRange(co2e_grams, formatGrams)}
          </div>
        </div>
      </div>

      <h3 className="gooey-eco-h3">Environmental impact</h3>
      <div className="gooey-eco-tiles">
        <Tile
          icon="fa-solid fa-cloud"
          tone="ink"
          value={formatGrams(co2e_grams.value)}
          unit={
            <>
              CO<sub>2</sub>e
            </>
          }
          line1={carbonEquivalent(co2e_grams.value)}
          line2={`${formatGrams(co2e_grams.value / eco.runs)} per run`}
        />
        <Tile
          icon="fa-solid fa-droplet"
          tone="blue"
          value={`≈ ${water.value}`}
          unit={water.unit}
          line1="estimated water footprint"
          line2={`${formatMl(water_ml.value / eco.runs)} per run`}
        />
        <Tile
          icon="fa-solid fa-bolt"
          tone="amber"
          value={energy.value}
          unit={energy.unit}
          line1={energy.caption}
          line2={`${formatWh(energy_wh.value)} at the meter`}
        />
      </div>

      <h3 className="gooey-eco-h3">
        <span>Average per run, by workflow</span>
        <HelpTip
          content="Averages include only runs with estimates. A run can cover several input rows. Lower is better."
          label="How the averages are worked out"
        />
      </h3>
      <WorkflowTable workflows={workflows} />
      <div className="gooey-bulk-eco-charts">
        <BarChart {...COST_CHART} workflows={chartCosts} />
        {CHARTS.map((chart) => (
          <BarChart key={chart.title} {...chart} workflows={workflows} />
        ))}
        <SpreadChart {...COST_SPREAD_CHART} workflows={chartCosts} />
        {SPREAD_CHARTS.map((chart) => (
          <SpreadChart key={chart.title} {...chart} workflows={workflows} />
        ))}
      </div>

      <div className="gooey-eco-foot">
        <a
          href={eco.methodology_url}
          target="_blank"
          rel="noreferrer"
          className="gooey-eco-card-link"
        >
          How this is estimated <i className="fa-regular fa-arrow-up-right" />
        </a>
      </div>
    </>
  );
}

function WorkflowTable({ workflows }: { workflows: BulkEcoCostSummary[] }) {
  const lowest = Math.min(
    ...workflows.map((w) => w.co2e_grams.value).filter((g) => g > 0)
  );
  const compare = workflows.length > 1 && isFinite(lowest);
  return (
    <div className="gooey-bulk-eco-table">
      <table>
        <thead>
          <tr>
            <th scope="col">Workflow</th>
            <th scope="col">Cost</th>
            <th scope="col">
              Carbon (CO<sub>2</sub>e)
            </th>
            {compare && <th scope="col">vs lowest carbon</th>}
            <th scope="col">Water</th>
            <th scope="col">Energy</th>
            <th scope="col">Tokens in</th>
            <th scope="col">Tokens out</th>
            <th scope="col">Runs</th>
            <th scope="col">Confidence</th>
          </tr>
        </thead>
        <tbody>
          {workflows.map((w) => (
            <tr key={w.workflow_title}>
              <th scope="row">{w.workflow_title}</th>
              <td className="gooey-bulk-eco-value">{formatUsd(w.cost_usd)}</td>
              <EstimateCell estimate={w.co2e_grams} format={formatGrams} />
              {compare && <td>×{(w.co2e_grams.value / lowest).toFixed(1)}</td>}
              <EstimateCell estimate={w.water_ml} format={formatMl} />
              <EstimateCell estimate={w.energy_wh} format={formatWh} />
              <td>{formatTokens(w.input_tokens)}</td>
              <td>{formatTokens(w.output_tokens)}</td>
              <td>{w.runs}</td>
              <td>
                <ConfidencePill
                  level={w.confidence}
                  counts={w.confidence_counts}
                />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function EstimateCell({
  estimate,
  format,
}: {
  estimate: BulkEcoEstimate;
  format: (n: number) => string;
}) {
  return (
    <td>
      <div className="gooey-bulk-eco-value">{format(estimate.value)}</div>
      <div className="gooey-bulk-eco-range">
        {formatRange(estimate, format)}
      </div>
    </td>
  );
}

function ConfidencePill({
  level,
  counts = {},
}: {
  level: BulkEcoCostSummary["confidence"];
  counts?: BulkEcoCostSummary["confidence_counts"];
}) {
  const mixed = Object.keys(counts).length > 1;
  const breakdown = Object.entries(counts).map(([k, n]) => `${n} ${k}`);
  return (
    <Tip
      content={`Runs by confidence: ${breakdown.join(", ")}`}
      disabled={!mixed}
    >
      <span
        className={`gooey-eco-pill gooey-eco-pill-${level}`}
        tabIndex={mixed ? 0 : undefined}
      >
        <span>{level}</span>
      </span>
    </Tip>
  );
}

type Chart<W = BulkEcoCostSummary> = {
  title: string;
  icon: string;
  tone: "green" | "blue" | "amber" | "ink" | "cost";
  format: (n: number) => string;
  /** Costs and tokens are recorded, not estimated, so they have no range. */
  read: (w: W) => {
    value: number;
    min?: number;
    max?: number;
  };
};

type SpreadChartSpec<W = BulkEcoCostSummary> = Omit<Chart, "read"> & {
  read: (w: W) => number[];
};

// every charged run has a cost, so these also show without eco estimates
const COST_CHART: Chart<BulkWorkflowCost> = {
  title: "Cost",
  icon: "fa-solid fa-coins",
  tone: "cost",
  format: formatUsd,
  read: (w) => ({ value: w.cost_usd }),
};

const COST_SPREAD_CHART: SpreadChartSpec<BulkWorkflowCost> = {
  title: "Cost spread",
  icon: "fa-solid fa-coins",
  tone: "cost",
  format: formatUsd,
  read: (w) => w.run_cost_usd,
};

const CHARTS: Chart[] = [
  {
    title: "Carbon (CO₂e)",
    icon: "fa-solid fa-cloud",
    tone: "green",
    format: formatGrams,
    read: (w) => w.co2e_grams,
  },
  {
    title: "Water",
    icon: "fa-solid fa-droplet",
    tone: "blue",
    format: formatMl,
    read: (w) => w.water_ml,
  },
  {
    title: "Energy",
    icon: "fa-solid fa-bolt",
    tone: "amber",
    format: formatWh,
    read: (w) => w.energy_wh,
  },
  {
    title: "Tokens in",
    icon: "fa-solid fa-arrow-right-to-bracket",
    tone: "ink",
    format: formatTokens,
    read: (w) => ({ value: w.input_tokens }),
  },
  {
    title: "Tokens out",
    icon: "fa-solid fa-arrow-right-from-bracket",
    tone: "ink",
    format: formatTokens,
    read: (w) => ({ value: w.output_tokens }),
  },
];

const SPREAD_CHARTS: SpreadChartSpec[] = [
  {
    title: "Carbon spread (CO₂e)",
    icon: "fa-solid fa-cloud",
    tone: "green",
    format: formatGrams,
    read: (w) => w.run_co2e_grams,
  },
];

/** One bar per workflow at its average, with a line over its likely range. */
function BarChart<W extends { workflow_title: string }>({
  title,
  icon,
  tone,
  format,
  read,
  workflows,
}: Chart<W> & { workflows: W[] }) {
  if (!workflows.length) return null;
  const bars = workflows.map(read);
  const pct = scale(bars.map((b) => b.max ?? b.value));
  const hasRange = bars.some((b) => b.max !== undefined);
  return (
    <ChartCard
      title={title}
      icon={icon}
      tone={tone}
      help={
        hasRange
          ? "Average per run. The line shows the likely range."
          : "Average per run."
      }
    >
      {bars.map(({ value, min, max }, i) => (
        <ChartRow
          key={workflows[i].workflow_title}
          label={workflows[i].workflow_title}
          value={format(value)}
        >
          <span className="gooey-bulk-eco-bar" style={{ width: pct(value) }} />
          {min !== undefined && max !== undefined && (
            <span
              className="gooey-bulk-eco-whisker"
              style={{ left: pct(min), width: pct(max - min) }}
            />
          )}
        </ChartRow>
      ))}
    </ChartCard>
  );
}

/** One dot per run, to show how much a workflow's runs vary. */
function SpreadChart<W extends { workflow_title: string }>({
  title,
  icon,
  tone,
  format,
  read,
  workflows,
}: SpreadChartSpec<W> & { workflows: W[] }) {
  if (!workflows.length) return null;
  const pct = scale(workflows.flatMap(read));
  return (
    <ChartCard
      title={title}
      icon={icon}
      tone={tone}
      help="Each dot is one run. Runs with the same value overlap."
    >
      {workflows.map((w) => {
        const values = read(w);
        const range = formatRange(
          { min: Math.min(...values), max: Math.max(...values) },
          format
        );
        return (
          <ChartRow
            key={w.workflow_title}
            label={w.workflow_title}
            value={range}
          >
            {values.map((n, i) => (
              <span
                key={i}
                className="gooey-bulk-eco-point"
                style={{ left: pct(n) }}
              />
            ))}
          </ChartRow>
        );
      })}
    </ChartCard>
  );
}

function ChartCard({
  title,
  icon,
  tone,
  help,
  children,
}: Pick<Chart, "title" | "icon" | "tone"> & {
  help: string;
  children: React.ReactNode;
}) {
  return (
    <section className={`gooey-bulk-eco-chart gooey-bulk-eco-${tone}`}>
      <h4 className="gooey-bulk-eco-chart-title">
        <i className={icon} aria-hidden="true" />
        <span>{title}</span>
        <HelpTip content={help} label={`How to read ${title}`} />
      </h4>
      {children}
    </section>
  );
}

function ChartRow({
  label,
  value,
  children,
}: {
  label: string;
  value: string;
  children: React.ReactNode;
}) {
  return (
    <div className="gooey-bulk-eco-row">
      <div className="gooey-bulk-eco-row-head">
        <span className="gooey-bulk-eco-row-label">{label}</span>
        <span className="gooey-bulk-eco-value">{value}</span>
      </div>
      <div className="gooey-bulk-eco-track" aria-hidden="true">
        {children}
      </div>
    </div>
  );
}

/** Places a value along a track that starts at zero and ends at the largest. */
function scale(values: number[]): (n: number) => string {
  const max = Math.max(...values) || 1;
  return (n) => `${(n / max) * 100}%`;
}

function formatRange(
  { min, max }: { min: number; max: number },
  format: (n: number) => string
): string {
  const [low, high] = [format(min), format(max)];
  return low === high ? low : `${low} – ${high}`;
}

function plural(n: number, noun: string): string {
  return `${n.toLocaleString("en-US")} ${noun}${n === 1 ? "" : "s"}`;
}
