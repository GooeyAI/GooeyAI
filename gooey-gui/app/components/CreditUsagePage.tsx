import "./CreditUsagePage.css";

import { Link, useNavigate } from "@remix-run/react";
import { useLayoutEffect, useRef, useState } from "react";

import type { CustomComponentProps } from "~/components";
import { lazyImport } from "~/lazyImports";
import type {
  CreditUsagePageProps,
  CreditUsageRangeOption,
  CreditUsageSeries,
} from "@gooey-types/credit_usage_props";
import { OwnerFilter } from "./OwnerFilter";

const Plot = lazyImport(
  () => import("react-plotly.js").then((mod) => mod.default)
  // @ts-ignore
).default;

// narrowest a month or a day gets in the chart before it scrolls sideways
const MIN_PERIOD_WIDTH = { month: 44, day: 22 };
const TOOLTIP_WIDTH = 240;
const TOOLTIP_GAP = 8;
// recipes past the chart's palette fold into one grey "Other" series
const OTHER_COLOR = "#a3a29c";

type Period = CreditUsagePageProps["period"];

type ChartHover = {
  index: number;
  band: { left: number; width: number; top: number; height: number };
  barTop: number;
  chartWidth: number;
  plotTop: number;
  plotBottom: number;
};

export function CreditUsagePage({
  title,
  workspace_name,
  mine_only,
  owner_options,
  period,
  periods,
  series,
  billing_href,
  current_month,
  today,
  month_options,
  range_href,
  presets,
  chart,
}: CustomComponentProps & CreditUsagePageProps) {
  const totals = periods.map((_, i) =>
    series.reduce((sum, s) => sum + s.usd[i], 0)
  );
  const grandTotal = totals.reduce((a, b) => a + b, 0);
  // the months the range covers, for the pickers
  const startMonth = periods[0].slice(0, 7);
  const endMonth = periods[periods.length - 1].slice(0, 7);
  const rangeLabel =
    period === "day"
      ? formatMonth(startMonth, true)
      : `${formatMonth(startMonth)} – ${formatMonth(endMonth)}`;

  return (
    <div className="credit-usage my-4">
      <div className="d-flex flex-wrap align-items-center justify-content-between gap-3 mb-2">
        <h2 className="my-0">{title}</h2>
        <div className="d-flex flex-wrap align-items-center gap-2">
          <OwnerFilter options={owner_options} />
          <button
            type="button"
            className="btn btn-theme btn-secondary"
            disabled={!series.length}
            onClick={() =>
              downloadCsv(workspace_name, mine_only, period, periods, series)
            }
          >
            <i className="fa-regular fa-download me-2" aria-hidden="true" />
            Download CSV
          </button>
        </div>
      </div>
      <p className="text-muted mb-4">
        What{" "}
        {mine_only ? (
          <>
            <b>you</b> spent in <b>{workspace_name}</b>
          </>
        ) : (
          <>
            <b>{workspace_name}</b> spent
          </>
        )}{" "}
        {period === "day" ? `each day of ${rangeLabel}` : "each month"}, by
        recipe, in USD. Dates are in UTC.
        {billing_href && (
          <>
            {" "}
            See <Link to={billing_href}>Billing</Link> for purchases and your
            balance.
          </>
        )}
      </p>

      <UsageRangeFilter
        start={startMonth}
        end={endMonth}
        monthOptions={month_options}
        rangeHref={range_href}
        presets={presets}
      />

      {series.length ? (
        <>
          <UsageStats
            period={period}
            periods={periods}
            currentMonth={current_month}
            today={today}
            totals={totals}
            grandTotal={grandTotal}
          />
          {chart && (
            <UsageChart
              chart={chart}
              period={period}
              periods={periods}
              series={series}
              totals={totals}
            />
          )}
          <UsageTable
            period={period}
            periods={periods}
            series={series}
            totals={totals}
            grandTotal={grandTotal}
          />
        </>
      ) : (
        <p className="text-muted">Nothing spent in {rangeLabel}.</p>
      )}
    </div>
  );
}

function UsageRangeFilter({
  start,
  end,
  monthOptions,
  rangeHref,
  presets,
}: {
  start: string;
  end: string;
  monthOptions: string[];
  rangeHref: string;
  presets: CreditUsageRangeOption[];
}) {
  const navigate = useNavigate();

  // keeps the url's other params, like the Just me filter
  const setRange = (newStart: string, newEnd: string) => {
    const [path, query = ""] = rangeHref.split("?");
    const params = new URLSearchParams(query);
    params.set("start", newStart);
    params.set("end", newEnd);
    navigate(`${path}?${params}`);
  };

  return (
    <div className="credit-usage-filter">
      <div
        className="credit-usage-presets"
        role="group"
        aria-label="Date range"
      >
        {presets.map((preset) => (
          <Link
            key={preset.title}
            to={preset.href}
            className={preset.active ? "active" : undefined}
            aria-current={preset.active ? "true" : undefined}
          >
            {preset.title}
          </Link>
        ))}
      </div>
      <div className="d-flex align-items-center gap-2">
        <MonthSelect
          label="From"
          value={start}
          options={monthOptions}
          onChange={(value) => setRange(value, end)}
        />
        <span className="text-muted">to</span>
        <MonthSelect
          label="To"
          value={end}
          options={monthOptions}
          onChange={(value) => setRange(start, value)}
        />
      </div>
    </div>
  );
}

function MonthSelect({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: string;
  options: string[];
  onChange: (value: string) => void;
}) {
  return (
    <select
      // navigates by url; keep the page's form from also submitting its state
      data-submit-disabled
      className="form-select form-select-sm"
      aria-label={label}
      value={value}
      onChange={(e) => onChange(e.target.value)}
    >
      {[...options].reverse().map((month) => (
        <option key={month} value={month}>
          {formatMonth(month)}
        </option>
      ))}
    </select>
  );
}

function UsageStats({
  period,
  periods,
  currentMonth,
  today,
  totals,
  grandTotal,
}: {
  period: Period;
  periods: string[];
  currentMonth: string;
  today: string;
  totals: number[];
  grandTotal: number;
}) {
  const peak = totals.indexOf(Math.max(...totals));
  if (period === "day") {
    // days still to come in this month don't count towards the average
    const todayIndex = periods.indexOf(today);
    const elapsed = todayIndex >= 0 ? todayIndex + 1 : periods.length;
    return (
      <div className="credit-usage-stats">
        <Stat
          label={`Total, ${formatMonth(periods[0].slice(0, 7), true)}`}
          value={grandTotal}
        />
        <Stat label="Daily average" value={grandTotal / elapsed} />
        {todayIndex >= 0 ? (
          <Stat label="Today so far" value={totals[todayIndex]} />
        ) : (
          <Stat
            label={`Peak day, ${formatPeriod(periods[peak], period, true)}`}
            value={totals[peak]}
          />
        )}
      </div>
    );
  }
  const last = periods.length - 1;
  return (
    <div className="credit-usage-stats">
      <Stat
        label={`Total, ${periods.length} ${periods.length === 1 ? "month" : "months"}`}
        value={grandTotal}
      />
      <Stat label="Monthly average" value={grandTotal / periods.length} />
      {periods[last] === currentMonth ? (
        <Stat
          label={`${formatMonth(periods[last])} so far`}
          value={totals[last]}
        />
      ) : (
        <Stat
          label={`Peak month, ${formatMonth(periods[peak])}`}
          value={totals[peak]}
        />
      )}
    </div>
  );
}

function Stat({ label, value }: { label: string; value: number }) {
  return (
    <div className="credit-usage-stat">
      <div className="credit-usage-stat-label">{label}</div>
      <div className="credit-usage-stat-value">{formatUsd(value)}</div>
    </div>
  );
}

function UsageChart({
  chart,
  period,
  periods,
  series,
  totals,
}: {
  chart: Record<string, any>;
  period: Period;
  periods: string[];
  series: CreditUsageSeries[];
  totals: number[];
}) {
  const [hover, setHover] = useState<ChartHover | null>(null);

  // plotly draws the bars; the band behind the hovered period and the tooltip
  // are ours, placed with the hovered point's axes
  const onHover = (event: any) => {
    const point = event.points?.[0];
    if (!point) return;
    const xa = point.xaxis;
    const ya = point.yaxis;
    const index = point.pointIndex;
    const center = xa._offset + xa.d2p(point.x);
    const slot = Math.abs(
      xa.d2p(nextPeriod(periods[index], period)) -
        xa.d2p(periodStart(periods[index], period))
    );
    const graph = event.event?.target?.closest?.(".js-plotly-plot");
    setHover({
      index,
      band: {
        left: center - slot / 2,
        width: slot,
        top: ya._offset,
        height: ya._length,
      },
      barTop: ya._offset + ya.d2p(totals[index]),
      chartWidth: graph?.offsetWidth ?? xa._offset + xa._length,
      plotTop: ya._offset,
      plotBottom: ya._offset + ya._length,
    });
  };

  return (
    <>
      <UsageLegend series={series} />
      {/* scrolls sideways on narrow screens rather than squeezing the bars */}
      <div className="credit-usage-chart-scroll">
        <div
          className="credit-usage-chart"
          style={{
            minWidth: `${periods.length * MIN_PERIOD_WIDTH[period]}px`,
          }}
          onMouseLeave={() => setHover(null)}
        >
          {hover && (
            <div className="credit-usage-hover-band" style={hover.band} />
          )}
          <Plot
            data={chart.data}
            layout={chart.layout}
            style={{ width: "100%" }}
            config={{ displayModeBar: false }}
            onHover={onHover}
            onUnhover={() => setHover(null)}
          />
          {hover && (
            <UsageTooltip
              hover={hover}
              label={formatPeriod(periods[hover.index], period, true)}
              series={series}
              total={totals[hover.index]}
            />
          )}
        </div>
      </div>
    </>
  );
}

function UsageLegend({ series }: { series: CreditUsageSeries[] }) {
  const items = series
    .filter((s) => s.color)
    .map((s) => ({ id: s.id, title: s.title, color: s.color! }));
  if (series.some((s) => !s.color)) {
    items.push({ id: "other", title: "Other", color: OTHER_COLOR });
  }
  return (
    <div className="credit-usage-legend">
      {items.map((item) => (
        <span key={item.id} className="credit-usage-legend-item">
          <span
            className="credit-usage-swatch"
            style={{ background: item.color }}
          />
          {item.title}
        </span>
      ))}
    </div>
  );
}

function UsageTooltip({
  hover,
  label,
  series,
  total,
}: {
  hover: ChartHover;
  label: string;
  series: CreditUsageSeries[];
  total: number;
}) {
  const i = hover.index;
  const rows = series
    .filter((s) => s.usd[i] > 0)
    .sort((a, b) => b.usd[i] - a.usd[i]);

  // beside the band, flipping to its left when there's no room on the right,
  // and level with the top of the bar where it fits
  const { band } = hover;
  const right = band.left + band.width + TOOLTIP_GAP;
  const left =
    right + TOOLTIP_WIDTH <= hover.chartWidth
      ? right
      : Math.max(0, band.left - TOOLTIP_GAP - TOOLTIP_WIDTH);
  // level with the top of the bar, but kept inside the plot so it never covers
  // the axis labels; the height is measured once the tooltip has rendered
  const ref = useRef<HTMLDivElement>(null);
  const [height, setHeight] = useState(0);
  useLayoutEffect(() => {
    setHeight(ref.current?.offsetHeight ?? 0);
  }, [i]);
  const top = Math.max(
    hover.plotTop,
    Math.min(hover.barTop, hover.plotBottom - height)
  );

  return (
    <div
      ref={ref}
      className="credit-usage-tooltip"
      style={{ left, top, width: TOOLTIP_WIDTH }}
    >
      <div className="credit-usage-tooltip-month">{label}</div>
      <div className="credit-usage-tooltip-total">{formatUsd(total)}</div>
      <hr />
      {rows.map((s) => (
        <div key={s.id} className="credit-usage-tooltip-row">
          <span
            className="credit-usage-swatch"
            style={{ background: s.color ?? OTHER_COLOR }}
          />
          <span className="credit-usage-tooltip-name">{s.title}</span>
          <span>{formatUsd(s.usd[i])}</span>
        </div>
      ))}
    </div>
  );
}

function UsageTable({
  period,
  periods,
  series,
  totals,
  grandTotal,
}: {
  period: Period;
  periods: string[];
  series: CreditUsageSeries[];
  totals: number[];
  grandTotal: number;
}) {
  return (
    <div className="table-responsive">
      <table className="table table-sm credit-usage-table">
        <thead>
          <tr>
            <th>Recipe</th>
            {periods.map((p) => (
              <th key={p} className="text-end">
                {formatPeriod(p, period)}
              </th>
            ))}
            <th className="text-end">Total</th>
          </tr>
        </thead>
        <tbody>
          {series.map((s) => (
            <tr key={s.id}>
              <td>{s.title}</td>
              {s.usd.map((c, i) => (
                <td key={periods[i]} className="text-end">
                  {c ? formatUsd(c) : <span className="text-muted">–</span>}
                </td>
              ))}
              <td className="text-end fw-semibold">{formatUsd(sum(s.usd))}</td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr className="fw-semibold">
            <td>Total</td>
            {totals.map((t, i) => (
              <td key={periods[i]} className="text-end">
                {formatUsd(t)}
              </td>
            ))}
            <td className="text-end">{formatUsd(grandTotal)}</td>
          </tr>
        </tfoot>
      </table>
    </div>
  );
}

function downloadCsv(
  workspaceName: string,
  mineOnly: boolean,
  period: Period,
  periods: string[],
  series: CreditUsageSeries[]
) {
  const escape = (value: string) => `"${value.replace(/"/g, '""')}"`;
  const rows = [
    ["Recipe", ...periods, "Total"],
    ...series.map((s) => [
      escape(s.title),
      ...s.usd.map(toCsvUsd),
      toCsvUsd(sum(s.usd)),
    ]),
    [
      "Total",
      ...periods.map((_, i) => toCsvUsd(sum(series.map((s) => s.usd[i])))),
      toCsvUsd(sum(series.flatMap((s) => s.usd))),
    ],
  ];
  const blob = new Blob([rows.map((r) => r.join(",")).join("\n")], {
    type: "text/csv",
  });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `${workspaceName}${mineOnly ? " (just me)" : ""} ${period === "day" ? "daily" : "monthly"} usage (USD) ${periods[0]} to ${periods[periods.length - 1]}.csv`;
  a.click();
  URL.revokeObjectURL(url);
}

// the date a period starts on, and the one the next period starts on, as
// plotly's date axis reads them
function periodStart(value: string, period: Period) {
  return period === "month" ? `${value}-01` : value;
}

function nextPeriod(value: string, period: Period) {
  const [year, m, d] = periodStart(value, period).split("-").map(Number);
  const next =
    period === "month"
      ? new Date(Date.UTC(year, m, 1))
      : new Date(Date.UTC(year, m - 1, d + 1));
  return next.toISOString().slice(0, 10);
}

// a month as "Dec 2026" (or "December 2026"); a day as "12" in the table and
// axis, or "Sat, Dec 12, 2026" in full
function formatPeriod(value: string, period: Period, long = false) {
  if (period === "month") return formatMonth(value, long);
  const [year, m, d] = value.split("-").map(Number);
  if (!long) return String(d);
  return new Date(Date.UTC(year, m - 1, d)).toLocaleDateString("en-US", {
    weekday: "short",
    month: "short",
    day: "numeric",
    year: "numeric",
    timeZone: "UTC",
  });
}

function formatMonth(month: string, long = false) {
  const [year, m] = month.split("-").map(Number);
  return new Date(Date.UTC(year, m - 1, 1)).toLocaleDateString("en-US", {
    month: long ? "long" : "short",
    year: "numeric",
    timeZone: "UTC",
  });
}

function formatUsd(value: number) {
  return value.toLocaleString("en-US", { style: "currency", currency: "USD" });
}

// plain numbers, so spreadsheets can sum them
function toCsvUsd(value: number) {
  return value.toFixed(2);
}

function sum(values: number[]) {
  return values.reduce((a, b) => a + b, 0);
}
