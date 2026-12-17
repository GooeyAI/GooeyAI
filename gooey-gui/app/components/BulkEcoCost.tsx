import "./BulkEcoCost.css";

import { useEffect, useState } from "react";
import type {
  BulkEcoCostProps,
  BulkEcoCostReport,
  BulkEcoCostSummary,
  BulkEcoEstimate,
} from "@gooey-types/bulk_eco_cost_props";
import { EcoModalFrame, HelpTip, RunBilling, Tile, Tip } from "./EcoModal";
import { loadEcoCost } from "./bulkProgress/ecoCost";
import {
  carbonEquivalent,
  energyEquivalent,
  formatGrams,
  formatMl,
  formatTokens,
  formatWh,
  waterEquivalent,
} from "./ecoScale";

export function BulkEcoCost({
  credits,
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
              {!cache_key && (
                <>
                  {has_results && <span className="gooey-eco-dot" />}
                  <span>
                    {has_results ? "Run cost" : "Estimated run cost"}: {cost}
                  </span>
                </>
              )}
            </>
          }
        >
          {cache_key ? (
            <Estimate
              key={cache_key}
              bulkRunUrl={bulk_run_url}
              cacheKey={cache_key}
              cost={cost}
            />
          ) : (
            <NoEstimate has_results={has_results} has_run_url={has_run_url} />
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
        Eco cost is worked out from the link to each run, so the output needs a{" "}
        <strong>Run URL</strong> column.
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
}: {
  bulkRunUrl: string;
  cacheKey: string;
  cost: string;
}) {
  const [result, setResult] = useState<
    BulkEcoCostReport | "empty" | "error" | null
  >(null);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let active = true;
    loadEcoCost(bulkRunUrl, cacheKey).then(
      (eco) => active && setResult(eco ?? "empty"),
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
  if (result === "empty")
    return (
      <div className="gooey-bulk-eco-howto">
        <h3 className="gooey-eco-h3">No eco cost for this run</h3>
        <p>
          Eco cost is estimated from language model usage, and none was recorded
          for the workflow runs in this output. They may have failed, or not
          used a language model.
        </p>
        <p className="gooey-bulk-eco-howto-note">Run cost: {cost}</p>
      </div>
    );
  return <EcoReport eco={result} cost={cost} />;
}

/** The batch's totals, laid out like the agent's eco modal, then the same
 * figures averaged per run so the workflows can be compared. */
function EcoReport({ eco, cost }: { eco: BulkEcoCostReport; cost: string }) {
  const { co2e_grams, water_ml, energy_wh, workflows } = eco;
  const water = waterEquivalent(water_ml.value);
  const energy = energyEquivalent(energy_wh.value);
  return (
    <>
      <div className="gooey-eco-headline">
        <div className="gooey-eco-stat">
          <div className="gooey-eco-stat-label">Total cost</div>
          <div className="gooey-eco-stat-value">{cost}</div>
          <div className="gooey-eco-stat-range">
            {plural(eco.runs, "run")} with estimates ·{" "}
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
        {CHARTS.map((chart) => (
          <BarChart key={chart.title} {...chart} workflows={workflows} />
        ))}
        <SpreadChart workflows={workflows} />
      </div>

      <div className="gooey-eco-foot">
        <ConfidencePill
          level={eco.confidence}
          label={`${eco.confidence} confidence`}
        />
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
            <th scope="col">
              Carbon (CO<sub>2</sub>e)
            </th>
            {compare && <th scope="col">vs lowest</th>}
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
  label = level,
  counts = {},
}: {
  level: BulkEcoCostSummary["confidence"];
  label?: string;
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
        <span>{label}</span>
      </span>
    </Tip>
  );
}

type Chart = {
  title: string;
  icon: string;
  tone: "green" | "blue" | "amber" | "ink";
  format: (n: number) => string;
  /** Tokens are counted, not estimated, so only they have no range. */
  read: (w: BulkEcoCostSummary) => {
    value: number;
    min?: number;
    max?: number;
  };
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

/** One bar per workflow at its average, with a line over its likely range. */
function BarChart({
  title,
  icon,
  tone,
  format,
  read,
  workflows,
}: Chart & { workflows: BulkEcoCostSummary[] }) {
  const bars = workflows.map(read);
  const pct = scale(bars.map((b) => b.max ?? b.value));
  const hasRange = bars.some((b) => b.max !== undefined);
  return (
    <ChartCard
      title={title}
      icon={icon}
      tone={tone}
      note={hasRange ? "average, line shows likely range" : "average"}
    >
      {bars.map(({ value, min, max }, i) => (
        <ChartRow
          key={workflows[i].workflow_title}
          label={workflows[i].workflow_title}
          value={format(value)}
          tip={
            min !== undefined && max !== undefined
              ? `${format(value)} on average, likely ${format(min)} – ${format(max)}`
              : `${format(value)} on average`
          }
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

/** One dot per run, to show how much a workflow's carbon varies. */
function SpreadChart({ workflows }: { workflows: BulkEcoCostSummary[] }) {
  const pct = scale(workflows.flatMap((w) => w.run_co2e_grams));
  return (
    <ChartCard
      title="Carbon spread (CO₂e)"
      icon="fa-solid fa-cloud"
      tone="green"
      note="one dot per run"
    >
      {workflows.map((w) => {
        const range = formatRange(
          {
            min: Math.min(...w.run_co2e_grams),
            max: Math.max(...w.run_co2e_grams),
          },
          formatGrams
        );
        return (
          <ChartRow
            key={w.workflow_title}
            label={w.workflow_title}
            value={range}
            tip={`${plural(w.runs, "run")}, ${range}`}
          >
            {w.run_co2e_grams.map((g, i) => (
              <span
                key={i}
                className="gooey-bulk-eco-point"
                style={{ left: pct(g) }}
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
  note,
  children,
}: Pick<Chart, "title" | "icon" | "tone"> & {
  note: string;
  children: React.ReactNode;
}) {
  return (
    <section className={`gooey-bulk-eco-chart gooey-bulk-eco-${tone}`}>
      <h4 className="gooey-bulk-eco-chart-title">
        <i className={icon} aria-hidden="true" />
        <span>{title}</span>
        <span className="gooey-bulk-eco-chart-note">{note}</span>
      </h4>
      {children}
    </section>
  );
}

function ChartRow({
  label,
  value,
  tip,
  children,
}: {
  label: string;
  value: string;
  tip: string;
  children: React.ReactNode;
}) {
  return (
    <Tip
      content={
        <>
          <strong>{label}</strong>
          <div>{tip}</div>
        </>
      }
    >
      <div className="gooey-bulk-eco-row">
        <div className="gooey-bulk-eco-row-head">
          <span className="gooey-bulk-eco-row-label">{label}</span>
          <span className="gooey-bulk-eco-value">{value}</span>
        </div>
        <div className="gooey-bulk-eco-track" aria-hidden="true">
          {children}
        </div>
      </div>
    </Tip>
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
