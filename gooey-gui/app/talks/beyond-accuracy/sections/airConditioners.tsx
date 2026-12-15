import clsx from "clsx";
import { useEffect, useState } from "react";
import { EcoChip } from "~/components/ModelPicker";
import type { ChartMode } from "../ClimateChart";
import { ClimateChart, valueAt } from "../ClimateChart";
import { formatInr } from "../rating";
import { StarLabel, Stars } from "../StarLabel";
import type { SectionProps } from "../TalkDeck";
import { Build, prefersReducedMotion, useSectionKeys } from "../TalkDeck";
import { talk } from "../talk-content";
import { useCountUp } from "../useCountUp";

/**
 * 6. AC showroom: two ACs alike on the tag. 1 / 2 (or a click) records the room's vote;
 * then the stars, then a year's bill. All numbers illustrative.
 */
export function ShowroomSection({ build, active }: SectionProps) {
  const content = talk.sections.showroom;
  const [vote, setVote] = useState<string | null>(null);
  const bills = content.cards.map(
    (c) => c.kwhPerYear * content.tariffInrPerKwh
  );
  const yearlyGap = Math.max(...bills) - Math.min(...bills);
  const gap = useCountUp(yearlyGap, active && build >= 2);
  const gapYears = useCountUp(yearlyGap * content.years, active && build >= 2);

  useSectionKeys(active, (e) => {
    const card = content.cards[Number(e.key) - 1];
    if (!card) return;
    setVote(card.id);
    return true;
  });

  return (
    <>
      <div className="talk-row">
        <h1 className="talk-heading">{content.heading}</h1>
        <span className="gooey-model-chip talk-mark talk-push">
          {content.illustrativeNote}
        </span>
      </div>
      <div className="talk-showroom">
        {content.cards.map((card, i) => (
          <AcCard
            key={card.id}
            index={i + 1}
            card={card}
            bill={card.kwhPerYear * content.tariffInrPerKwh}
            picked={vote === card.id}
            build={build}
            active={active}
            onPick={() => setVote(card.id)}
          />
        ))}
      </div>
      <Build build={build} at={2} className="talk-gap">
        <span className="talk-lead">
          {content.gapLabel}:{" "}
          <span className="talk-gap-value talk-tabular">{formatInr(gap)}</span>
        </span>
        <span className="talk-lead">
          {content.gapYearsLabel}:{" "}
          <span className="talk-gap-value talk-tabular">
            {formatInr(gapYears)}
          </span>
        </span>
      </Build>
      {build === 0 && <p className="talk-muted">{content.voteHint}</p>}
    </>
  );
}

function AcCard({
  index,
  card,
  bill,
  picked,
  build,
  active,
  onPick,
}: {
  index: number;
  card: { id: string; name: string; stars: number; kwhPerYear: number };
  bill: number;
  picked: boolean;
  build: number;
  active: boolean;
  onPick: () => void;
}) {
  const content = talk.sections.showroom;
  const shownBill = useCountUp(bill, active && build >= 2);
  return (
    <button
      type="button"
      className={clsx("talk-ac", picked && "talk-ac-picked")}
      aria-pressed={picked}
      onClick={onPick}
    >
      <span className="talk-ac-head">
        <span className="talk-ac-name">
          {index}. {card.name}
        </span>
        {picked && (
          <span className="gooey-model-chip">{content.voteBadge}</span>
        )}
      </span>
      <span className="talk-ac-specs">
        <span className="gooey-model-chip">{content.tonnage}</span>
        <span className="gooey-model-chip talk-tabular">
          {formatInr(content.priceInr)}
        </span>
      </span>
      <Build build={build} at={1} as="span" className="talk-row">
        <span className="talk-ac-stars">
          <Stars value={card.stars} />
        </span>
        <span className="gooey-model-chip talk-tabular">
          {card.kwhPerYear.toLocaleString("en-IN")} kWh / year
        </span>
      </Build>
      <Build build={build} at={2} as="span">
        <span className="talk-muted">{content.billLabel}</span>
        <span className="talk-ac-bill talk-tabular">
          {formatInr(shownBill)}
        </span>
      </Build>
    </button>
  );
}

/**
 * 7. Anatomy of the star label: stars, then energy per year, the hours it assumes and the
 * validity; the last build lays the AI mapping over it.
 */
export function AnatomySection({ build }: SectionProps) {
  const content = talk.sections.anatomy;
  const label = content.label;
  const sources = content.sourceKeys.map((k) => talk.sources[k].text);
  return (
    <>
      <h1 className="talk-heading">{content.heading}</h1>
      <div className="talk-anatomy">
        <StarLabel
          title={label.title}
          subtitle={label.subtitle}
          stars={label.stars}
          rows={[
            {
              id: "energy",
              label: content.rowLabels.energy,
              value: label.kwhPerYear,
              annotation: content.mapping.energy,
            },
            {
              id: "hours",
              label: content.rowLabels.assumptions,
              value: label.hours,
              annotation: content.mapping.assumptions,
            },
            {
              id: "validity",
              label: content.rowLabels.validity,
              value: label.validity,
            },
          ]}
          rowsShown={build}
          annotationsShown={build >= 4}
        />
        <div>
          <ol className="talk-parts">
            {content.parts.map((part, i) => (
              <li
                key={part}
                className={clsx(
                  i === Math.min(build, 3) && "talk-part-current",
                  i > build && "talk-part-todo"
                )}
              >
                {part}
              </li>
            ))}
          </ol>
          <Build
            build={build}
            at={4}
            as="p"
            className="talk-caption talk-anatomy-caption"
          >
            {content.mapping.caption}
          </Build>
        </div>
      </div>
      <p className="talk-source">Source: {sources.join("; ")}</p>
    </>
  );
}

/**
 * 8. ISEER: a slider over outdoor temperature (then, with L or the toggle, over languages).
 * The lab line stays flat; the real line falls. Builds step the slider; ↑/↓ move it.
 */
export function IseerSection({ build, active }: SectionProps) {
  const content = talk.sections.iseer;
  const temp = content.temperature;
  const langs = content.language.points;
  const presets: Array<{ mode: ChartMode; value: number }> = [
    ...temp.stops.map((value) => ({ mode: "temperature" as const, value })),
    { mode: "language", value: 0 },
    { mode: "language", value: langs.length - 1 },
    { mode: "language", value: langs.length - 1 },
  ];
  const preset = presets[Math.min(build, presets.length - 1)];
  // one state, so a mode never renders with the other axis' value (key handlers on
  // `window` are not batched in React 17)
  const [{ mode, value }, setChart] = useState(preset);
  const setValue = (next: number) => setChart((c) => ({ ...c, value: next }));

  // each build moves the slider to its stop; ↑/↓ and the toggle override until the next
  useEffect(() => {
    setChart({ mode: preset.mode, value: preset.value });
  }, [preset.mode, preset.value]);

  const series = {
    temperature: {
      points: temp.real,
      ticks: [25, 30, 35, 40, 45].map((t) => ({
        x: t,
        label: `${t}${temp.unit}`,
      })),
      min: temp.min,
      max: temp.max,
    },
    language: {
      points: langs.map((l, i): [number, number] => [i, l.value]),
      ticks: langs.map((l, i) => ({ x: i, label: l.label })),
      min: 0,
      max: langs.length - 1,
    },
  };
  const current = series[mode];
  const real = Math.round(valueAt(current, value));
  const words = mode === "temperature" ? temp : content.language;
  const switchMode = (next: ChartMode) =>
    setChart({ mode: next, value: series[next].min });

  useSectionKeys(active, (e) => {
    if (e.key === "ArrowUp" || e.key === "ArrowDown") {
      const next = value + (e.key === "ArrowUp" ? 1 : -1);
      setValue(Math.min(current.max, Math.max(current.min, next)));
      return true;
    }
    if (e.key === "l" || e.key === "L") {
      switchMode(mode === "temperature" ? "language" : "temperature");
      return true;
    }
  });

  const fill = ((value - current.min) / (current.max - current.min)) * 100;
  const valueText =
    mode === "temperature" ? `${value}${temp.unit}` : langs[value].label;
  return (
    <>
      <div className="talk-row">
        <h1 className="talk-heading">{content.heading}</h1>
        <span className="gooey-model-chip talk-mark talk-push">
          {content.illustrativeNote}
        </span>
      </div>
      <div className="talk-iseer">
        <div>
          <ClimateChart
            mode={mode}
            value={value}
            temperature={series.temperature}
            language={series.language}
            yLabel={words.yLabel}
          />
          <label className="talk-slider">
            <span className="talk-muted">{words.axisLabel}</span>
            <input
              type="range"
              min={current.min}
              max={current.max}
              step={1}
              value={value}
              aria-valuetext={valueText}
              style={{ ["--gooey-range-fill" as string]: `${fill}%` }}
              onChange={(e) => setValue(Number(e.target.value))}
            />
            <span className="talk-slider-value talk-tabular">{valueText}</span>
          </label>
        </div>
        <div className="talk-stats">
          <span className="gooey-model-segmented">
            {(["temperature", "language"] as const).map((m) => (
              <button
                key={m}
                type="button"
                aria-pressed={m === mode}
                onClick={() => switchMode(m)}
              >
                {content.toggle[m]}
              </button>
            ))}
          </span>
          <div className="gooey-eco-stat">
            <div className="gooey-eco-stat-label">
              <span className="talk-swatch talk-swatch-lab" />
              {words.labLabel}
            </div>
            <div className="gooey-eco-stat-value talk-tabular">100</div>
          </div>
          <div className="gooey-eco-stat" aria-live="polite">
            <div className="gooey-eco-stat-label">
              <span className="talk-swatch talk-swatch-real" />
              {words.realLabel}
            </div>
            <div
              className={clsx(
                "gooey-eco-stat-value talk-tabular",
                real < 100 && "talk-stat-down"
              )}
            >
              {real}
            </div>
          </div>
        </div>
      </div>
      <Build build={build} at={5} as="p" className="talk-caption">
        {content.caption}
      </Build>
      <p className="talk-source">
        {content.iseerNote} Source:{" "}
        {content.sourceKeys.map((k) => talk.sources[k].short).join("; ")}
      </p>
    </>
  );
}

/** 9. Timeline: one milestone a build; the last re-rates a 5-star AC as 4-star. */
export function TimelineSection({ build, active }: SectionProps) {
  const content = talk.sections.timeline;
  const last = content.milestones.length - 1;
  const [dropped, setDropped] = useState(false);

  // on the last build the stars hold for a beat, then one goes out
  useEffect(() => {
    if (build < last) {
      setDropped(false);
      return;
    }
    if (!active || prefersReducedMotion()) {
      setDropped(true);
      return;
    }
    setDropped(false);
    const id = window.setTimeout(() => setDropped(true), 900);
    return () => window.clearTimeout(id);
  }, [build, active, last]);

  const sources = [
    ...new Set(content.milestones.map((m) => talk.sources[m.sourceKey].short)),
  ];
  return (
    <>
      <h1 className="talk-heading">{content.heading}</h1>
      <ol className="talk-timeline">
        {content.milestones.map((m, i) => (
          <Build
            key={m.year}
            build={build}
            at={i}
            as="li"
            className="talk-milestone"
          >
            <span className="talk-milestone-dot" />
            <span className="talk-milestone-year">{m.year}</span>
            <span className="talk-milestone-text">{m.text}</span>
            {"lesson" in m && m.lesson && (
              <span className="gooey-model-chip talk-lesson">{m.lesson}</span>
            )}
          </Build>
        ))}
      </ol>
      <Build build={build} at={last} className="talk-timeline-foot">
        <StarLabel
          title={content.label.title}
          subtitle={dropped ? content.label.after : content.label.before}
          stars={dropped ? 4 : 5}
          rows={[]}
        />
      </Build>
      <p className="talk-source">Sources: {sources.join("; ")}</p>
    </>
  );
}

/**
 * 10. Defaults: the AC's 24°C beside the picker's "good enough for this task". ↑/↓ turn
 * the thermostat.
 */
export function DefaultsSection({ build, active }: SectionProps) {
  const content = talk.sections.defaults;
  const { thermostat, picker } = content;
  const [temp, setTemp] = useState<number>(thermostat.defaultC);
  const isDefault = temp === thermostat.defaultC;
  const smallest = [...talk.models].sort((a, b) => a.whPer1k - b.whPer1k)[0];
  const nudge = (by: number) =>
    setTemp((t) =>
      Math.min(thermostat.maxC, Math.max(thermostat.minC, t + by))
    );

  useSectionKeys(active, (e) => {
    if (e.key !== "ArrowUp" && e.key !== "ArrowDown") return;
    nudge(e.key === "ArrowUp" ? 1 : -1);
    return true;
  });

  return (
    <>
      <h1 className="talk-heading">{content.heading}</h1>
      <div className="talk-defaults">
        <div className="talk-thermostat">
          <span className="talk-eyebrow">{thermostat.label}</span>
          <div
            className={clsx(
              "talk-thermostat-dial",
              isDefault && "talk-thermostat-dial-default"
            )}
            role="status"
            aria-label={`${temp}°C${isDefault ? `, ${thermostat.chip}` : ""}`}
          >
            <span className="talk-thermostat-temp talk-tabular">{temp}°</span>
            <span
              className={clsx(
                "gooey-model-chip",
                !isDefault && "talk-label-hidden"
              )}
            >
              {thermostat.chip}
            </span>
          </div>
          <div className="talk-thermostat-controls">
            <button
              type="button"
              className="gooey-model-btn"
              aria-label="Cooler"
              onClick={() => nudge(-1)}
            >
              <i className="fa-solid fa-minus" aria-hidden="true" />
            </button>
            <button
              type="button"
              className="gooey-model-btn"
              aria-label="Warmer"
              onClick={() => nudge(1)}
            >
              <i className="fa-solid fa-plus" aria-hidden="true" />
            </button>
          </div>
        </div>
        <Build build={build} at={1} className="talk-defaults-side">
          <span className="talk-eyebrow">
            {talk.sections.whichModel.pickerTitle}
          </span>
          {/* the model picker's trigger, as the editor draws it */}
          <div className="gooey-model-trigger">
            <i
              className="fa-solid fa-robot gooey-model-icon gooey-model-icon-20"
              aria-hidden="true"
            />
            <span className="gooey-model-trigger-label">{picker.label}</span>
            <span className="gooey-model-trigger-end">
              <span className="gooey-model-chip">{picker.chip}</span>
              <EcoChip co2e={smallest.co2e} />
              <span className="gooey-model-divider" />
              <i className="fa-solid fa-chevron-down" aria-hidden="true" />
            </span>
          </div>
          <span className="talk-muted">{picker.effort}</span>
        </Build>
      </div>
      <Build build={build} at={2} as="p" className="talk-caption">
        {content.caption}
      </Build>
      <p className="talk-source">
        24°C default:{" "}
        {content.sourceKeys.map((k) => talk.sources[k].short).join("; ")}
      </p>
    </>
  );
}
