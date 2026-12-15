import clsx from "clsx";
import { useState } from "react";
import { formatWh } from "~/components/ecoScale";
import { RegionChips } from "~/components/ModelPicker";
import type { LangId } from "../talk-content";
import { talk } from "../talk-content";
import { formatInr } from "../rating";
import type { SectionProps } from "../TalkDeck";
import { Build, useSectionKeys } from "../TalkDeck";
import { TalkModelList } from "../TalkModelList";

const byAccuracy = [...talk.models].sort((a, b) => b.accuracy - a.accuracy);

/** 1. Title */
export function TitleSection() {
  const { meta } = talk;
  const content = talk.sections.title;
  return (
    <div className="talk-title">
      <span className="talk-eyebrow">
        {meta.event} · {meta.date}
      </span>
      <h1 className="talk-heading">{content.heading}</h1>
      <p className="talk-lead">{content.subheading}</p>
      <div className="talk-title-byline">
        <span className="talk-lead">{meta.speaker}</span>
        <span className="talk-lead talk-title-brand">{meta.org}</span>
      </div>
    </div>
  );
}

/** 2. Which model? The picker's list, sorted by one number. */
export function WhichModelSection({ build }: SectionProps) {
  const content = talk.sections.whichModel;
  return (
    <>
      <h1 className="talk-heading">{content.heading}</h1>
      <TalkModelList
        order={byAccuracy}
        header={content.pickerTitle}
        overline={content.listOverline}
        score={(model) => (
          <span className="gooey-model-chip talk-tabular">
            {content.accuracyLabel} {model.accuracy}
          </span>
        )}
      />
      <Build build={build} at={1} as="p" className="talk-caption">
        {content.caption}
      </Build>
    </>
  );
}

/**
 * 3. Hidden costs: pick a model (click, or ↑/↓), then each build adds a layer. H / K
 * switch the language layer.
 */
export function HiddenCostsSection({ build, active }: SectionProps) {
  const content = talk.sections.hiddenCosts;
  const [selectedId, setSelectedId] = useState<string>(content.defaultModelId);
  const [lang, setLang] = useState<LangId>("hi");
  const model = talk.models.find((m) => m.id === selectedId) ?? talk.models[0];
  const layers = content.layers;
  const langs = talk.languages.filter((l) => l.id !== "en");

  useSectionKeys(active, (e) => {
    if (e.key === "ArrowUp" || e.key === "ArrowDown") {
      const i = byAccuracy.findIndex((m) => m.id === selectedId);
      const next = i + (e.key === "ArrowDown" ? 1 : -1);
      if (next >= 0 && next < byAccuracy.length)
        setSelectedId(byAccuracy[next].id);
      return true;
    }
    const picked = langs.find(
      (l) => l.label[0].toLowerCase() === e.key.toLowerCase()
    );
    if (picked) {
      setLang(picked.id);
      return true;
    }
  });

  const quality = model.quality[lang];
  return (
    <>
      <h1 className="talk-heading">{content.heading}</h1>
      <div className="talk-split">
        <TalkModelList
          order={byAccuracy}
          overline={content.prompt}
          selectedId={selectedId}
          onSelect={setSelectedId}
          score={(m) => (
            <span className="gooey-model-chip talk-tabular">
              {talk.sections.whichModel.accuracyLabel} {m.accuracy}
            </span>
          )}
        />
        <div className="talk-stats" aria-live="polite">
          <Build build={build} at={1} className="gooey-eco-stat">
            <div className="gooey-eco-stat-label">
              <i className="fa-solid fa-indian-rupee-sign" aria-hidden="true" />{" "}
              {layers.cost.label} · {layers.cost.unit}
            </div>
            <div className="gooey-eco-stat-value talk-tabular">
              {formatInr(model.inrPer1k)}
            </div>
          </Build>
          <Build build={build} at={2} className="gooey-eco-stat">
            <div className="gooey-eco-stat-label">
              <i className="fa-solid fa-bolt" aria-hidden="true" />{" "}
              {layers.energy.label} · {layers.energy.unit}
            </div>
            <div className="gooey-eco-stat-value gooey-eco-green talk-tabular">
              {formatWh(model.whPer1k)}
            </div>
          </Build>
          <Build build={build} at={3} className="gooey-eco-stat">
            <div className="gooey-eco-stat-label talk-row">
              <span>
                <i className="fa-solid fa-language" aria-hidden="true" />{" "}
                {layers.language.label}
              </span>
              <span className="gooey-model-segmented talk-push">
                {langs.map((l) => (
                  <button
                    key={l.id}
                    type="button"
                    aria-pressed={l.id === lang}
                    onClick={() => setLang(l.id)}
                  >
                    {l.label}
                  </button>
                ))}
              </span>
            </div>
            <div className="talk-stat-compare">
              <span className="talk-stat-from talk-tabular">
                {model.accuracy}
              </span>
              <span
                className={clsx(
                  "gooey-eco-stat-value talk-tabular",
                  quality < model.accuracy && "talk-stat-down"
                )}
              >
                {quality}
              </span>
              <span className="talk-muted">{layers.language.unit}</span>
            </div>
          </Build>
          <Build build={build} at={4} className="gooey-eco-stat">
            <div className="gooey-eco-stat-label">
              <i className="fa-solid fa-flag" aria-hidden="true" />{" "}
              {layers.sovereignty.label}
            </div>
            <dl className="talk-stat-sovereign">
              <dt>{layers.sovereignty.builtLabel}</dt>
              <dd className="talk-row">
                <RegionChips
                  region={{
                    name: model.id,
                    label: model.builtIn,
                    country_code: model.countryCode,
                    area: null,
                    price: null,
                    co2e: null,
                    zero_data_retention: false,
                  }}
                />
                {model.builtIn}
              </dd>
              <dt>{layers.sovereignty.controlLabel}</dt>
              <dd>{model.controlledBy}</dd>
            </dl>
          </Build>
        </div>
      </div>
    </>
  );
}

/** 4. Scale: data centres in 2030 against Japan today. */
export function ScaleSection({ build }: SectionProps) {
  const content = talk.sections.scale;
  const { today, dc2030, japan } = content.bars;
  const source = talk.sources[content.sourceKey];
  return (
    <>
      <h1 className="talk-heading">{content.heading}</h1>
      <div className="talk-bars">
        <ScaleBar
          label={today.label}
          value={today.note}
          share={today.share}
          shown
          tone="talk-bar-today"
        />
        <ScaleBar
          label={dc2030.label}
          value={dc2030.valueText}
          share={1}
          shown={build >= 1}
          tone="talk-bar-ai"
        />
        <ScaleBar
          label={japan.label}
          value={japan.note}
          share={japan.share}
          shown={build >= 2}
          tone="talk-bar-country"
        />
      </div>
      <Build build={build} at={3} as="p" className="talk-caption">
        {content.driver}
      </Build>
      <p className="talk-source">Source: {source.text}</p>
    </>
  );
}

function ScaleBar({
  label,
  value,
  share,
  shown,
  tone,
}: {
  label: string;
  value: string;
  share: number;
  shown: boolean;
  tone: string;
}) {
  return (
    <div
      className={clsx("talk-build", shown && "talk-build-shown")}
      aria-hidden={!shown}
    >
      <div className="talk-bar-head">
        <span className="talk-lead">{label}</span>
        <span className="talk-bar-value talk-tabular">{value}</span>
      </div>
      <div className="talk-bar-track">
        <div
          className={clsx("talk-bar-fill", tone)}
          style={{ width: shown ? `${share * 100}%` : 0 }}
        />
      </div>
    </div>
  );
}

/** 5. The turn: one line on an empty stage. */
export function TurnSection({ build }: SectionProps) {
  return (
    <Build build={build} at={1} as="p" className="talk-heading">
      {talk.sections.turn.line}
    </Build>
  );
}
