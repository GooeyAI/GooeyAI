import clsx from "clsx";

export type ChartMode = "temperature" | "language";

type Series = {
  /** x positions, in the axis' own units */
  points: Array<[number, number]>;
  ticks: Array<{ x: number; label: string }>;
  min: number;
  max: number;
};

// the chart's own drawing box; it scales with its column
const W = 560;
const H = 300;
const PLOT = { left: 56, right: 536, top: 16, bottom: 252 };
const Y_MIN = 40;
const Y_MAX = 105;
const Y_TICKS = [50, 75, 100];

/**
 * Two lines against one x axis: a flat "lab" line at 100 and a "real" line that falls
 * away. Both axes are drawn and cross-fade when `mode` changes; `value` is the cursor, in
 * the current axis' units.
 */
export function ClimateChart({
  mode,
  value,
  temperature,
  language,
  yLabel,
}: {
  mode: ChartMode;
  value: number;
  temperature: Series;
  language: Series;
  yLabel: string;
}) {
  return (
    <svg
      className="talk-chart"
      viewBox={`0 0 ${W} ${H}`}
      role="img"
      aria-label={`${yLabel}: lab line flat at 100, real-world line ${Math.round(
        valueAt(mode === "temperature" ? temperature : language, value)
      )} at the cursor`}
    >
      {Y_TICKS.map((y) => (
        <g key={y}>
          <line
            className="talk-chart-grid"
            x1={PLOT.left}
            x2={PLOT.right}
            y1={yPos(y)}
            y2={yPos(y)}
          />
          <text
            className="talk-chart-axis"
            x={PLOT.left - 8}
            y={yPos(y) + 4}
            textAnchor="end"
          >
            {y}
          </text>
        </g>
      ))}
      <text
        className="talk-chart-axis"
        x={PLOT.left}
        y={PLOT.top - 4}
        textAnchor="start"
      >
        {yLabel}
      </text>
      <ChartLayer
        series={temperature}
        value={value}
        on={mode === "temperature"}
      />
      <ChartLayer series={language} value={value} on={mode === "language"} />
    </svg>
  );
}

function ChartLayer({
  series,
  value,
  on,
}: {
  series: Series;
  value: number;
  on: boolean;
}) {
  const x = (v: number) =>
    PLOT.left +
    ((v - series.min) / (series.max - series.min)) * (PLOT.right - PLOT.left);
  const real = series.points
    .map(([px, py]) => `${x(px)},${yPos(py)}`)
    .join(" ");
  const cursor = Math.min(series.max, Math.max(series.min, value));
  return (
    <g
      className={clsx("talk-chart-layer", !on && "talk-chart-layer-off")}
      aria-hidden={!on}
    >
      {series.ticks.map((tick) => (
        <text
          key={tick.label}
          className="talk-chart-axis"
          x={x(tick.x)}
          y={PLOT.bottom + 24}
          textAnchor="middle"
        >
          {tick.label}
        </text>
      ))}
      <line
        className="talk-chart-lab"
        x1={x(series.min)}
        x2={x(series.max)}
        y1={yPos(100)}
        y2={yPos(100)}
      />
      <polyline className="talk-chart-real" points={real} />
      <line
        className="talk-chart-cursor"
        x1={x(cursor)}
        x2={x(cursor)}
        y1={PLOT.top}
        y2={PLOT.bottom}
      />
      <circle
        className="talk-chart-dot-lab"
        cx={x(cursor)}
        cy={yPos(100)}
        r={7}
      />
      <circle
        className="talk-chart-dot-real"
        cx={x(cursor)}
        cy={yPos(valueAt(series, cursor))}
        r={8}
      />
    </g>
  );
}

/** The real line's value at `x`, straight between its points. */
export function valueAt(series: Series, x: number) {
  const pts = series.points;
  if (x <= pts[0][0]) return pts[0][1];
  for (let i = 1; i < pts.length; i++) {
    const [x1, y1] = pts[i];
    if (x <= x1) {
      const [x0, y0] = pts[i - 1];
      return y0 + ((x - x0) / (x1 - x0)) * (y1 - y0);
    }
  }
  return pts[pts.length - 1][1];
}

function yPos(y: number) {
  return (
    PLOT.bottom - ((y - Y_MIN) / (Y_MAX - Y_MIN)) * (PLOT.bottom - PLOT.top)
  );
}
