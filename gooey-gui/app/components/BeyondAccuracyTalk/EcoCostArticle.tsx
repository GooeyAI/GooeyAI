import { useState } from "react";
import { EcoImpactPanel } from "../EcoModal";
import {
  compareContent,
  ecoContent,
  models,
  sovereigntyContent,
} from "./article-content";
import { SectionHeading, SourceLink } from "./ArticleSections";

const number = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 3 });
const usd = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
});

export function EcoCost() {
  const copy = ecoContent;
  const [exampleId, setExampleId] = useState(copy.examples[0].id);
  const example =
    copy.examples.find(({ id }) => id === exampleId) || copy.examples[0];
  return (
    <div className="talk-stack">
      <SectionHeading title={copy.title} intro={copy.intro} />
      <div className="talk-eco-layout">
        <div className="talk-stack">
          <fieldset className="talk-segmented">
            <legend className="talk-eyebrow">{copy.pick}</legend>
            {copy.examples.map(({ id, label, place }) => (
              <label key={id}>
                <input
                  type="radio"
                  name="talk-ecocost-example"
                  value={id}
                  checked={exampleId === id}
                  onChange={() => setExampleId(id)}
                />
                <span>
                  <strong>{label}</strong>
                  <span className="talk-caption d-block">{place}</span>
                </span>
              </label>
            ))}
          </fieldset>
          <aside className="talk-callout">
            <i
              className="fa-solid fa-plug-circle-exclamation"
              aria-hidden="true"
            />
            <div>
              <strong>{copy.regionTitle}</strong>
              <p className="mb-0">{copy.regionCopy}</p>
            </div>
          </aside>
          <p className="talk-caption mb-0">{copy.caveat}</p>
          <div className="d-flex flex-wrap gap-3">
            <SourceLink label={copy.source.label} url={copy.source.url} />
            <SourceLink
              label={copy.source.codeLabel}
              url={copy.source.codeUrl}
            />
          </div>
        </div>
        <article className="gooey-eco-modal-content talk-eco-panel">
          <div className="gooey-eco-modal-head">
            <div>
              <h3 className="gooey-eco-modal-title">{copy.panelTitle}</h3>
              <div className="gooey-eco-modal-sub">
                <span>{example.label}</span>
              </div>
            </div>
          </div>
          <div className="gooey-eco-modal-body">
            <EcoImpactPanel
              key={example.id}
              eco_cost={example.eco_cost}
              cost_note={example.cost_note}
            />
          </div>
        </article>
      </div>
    </div>
  );
}

export function Sovereignty() {
  const copy = sovereigntyContent;
  return (
    <div className="talk-stack">
      <SectionHeading title={copy.title} />
      <blockquote className="talk-quote mb-0">
        <i className="fa-solid fa-quote-left" aria-hidden="true" />
        <p className="mb-0">{copy.quote}</p>
        <footer className="talk-caption">{copy.attribution}</footer>
      </blockquote>
      <div className="talk-pillars">
        {copy.pillars.map(({ icon, title, copy: body }, index) => (
          <article className="talk-card talk-pillar" key={title}>
            <span className="talk-pillar-index">0{index + 1}</span>
            <span className="talk-icon-badge">
              <i className={icon} aria-hidden="true" />
            </span>
            <h3 className="talk-subheading">{title}</h3>
            <p className="mb-0">{body}</p>
          </article>
        ))}
      </div>
      <SourceLink label={copy.source} url={copy.url} />
    </div>
  );
}

type Language = (typeof compareContent.languages)[number];

export function Compare() {
  const copy = compareContent;
  const [language, setLanguage] = useState<Language>(copy.languages[0]);
  const [requireSelfRun, setRequireSelfRun] = useState(false);
  return (
    <div className="talk-stack">
      <SectionHeading title={copy.title} intro={copy.intro} />
      <div className="talk-controls">
        <fieldset className="talk-segmented talk-segmented-inline">
          <legend className="talk-eyebrow">{copy.language}</legend>
          {copy.languages.map((option) => (
            <label key={option.id}>
              <input
                type="radio"
                name="talk-compare-language"
                value={option.id}
                checked={language.id === option.id}
                onChange={() => setLanguage(option)}
              />
              <span>
                <strong>{option.label}</strong>
              </span>
            </label>
          ))}
        </fieldset>
        <label className="talk-switch">
          <input
            type="checkbox"
            role="switch"
            checked={requireSelfRun}
            onChange={(event) => setRequireSelfRun(event.currentTarget.checked)}
          />
          <span className="talk-switch-track" aria-hidden="true" />
          <span>{copy.requirement}</span>
        </label>
      </div>
      <p className="talk-caption mb-0" aria-live="polite">
        {requireSelfRun && copy.required}
        {!requireSelfRun && copy.optional}
      </p>
      <div className="talk-model-grid">
        {models.map((model) => (
          <ModelCard
            key={model.id}
            model={model}
            language={language}
            hidden={requireSelfRun && !model.canSelfRun}
          />
        ))}
      </div>
      <aside className="talk-callout">
        <i className="fa-solid fa-clipboard-check" aria-hidden="true" />
        <p className="mb-0">{copy.test}</p>
      </aside>
      <p className="talk-caption mb-0">{copy.caveat}</p>
    </div>
  );
}

function ModelCard({
  model,
  language,
  hidden,
}: {
  model: (typeof models)[number];
  language: Language;
  hidden: boolean;
}) {
  const copy = compareContent;
  const { price, run } = model;
  let cost: string = copy.selfHostCost;
  if (price && run) {
    const total =
      (run.input * price.inputPerMillion +
        run.output * price.outputPerMillion) /
      1000;
    cost = `${usd.format(total)} ${copy.costPerThousand}`;
  }
  let evaluation = `${copy.prompt} ${language.label}.`;
  if (model.method === "translation") {
    evaluation = `${copy.translation} ${language.label} (${language.code}).`;
  }
  let badge = (
    <span className="talk-chip">
      <i className="fa-solid fa-cloud" aria-hidden="true" />
      API only
    </span>
  );
  if (model.canSelfRun) {
    badge = (
      <span className="talk-chip talk-chip-ok">
        <i className="fa-solid fa-house-signal" aria-hidden="true" />
        Self-run
      </span>
    );
  }
  return (
    <article className="talk-card talk-model-card" hidden={hidden}>
      <header className="talk-model-head">
        <span className="talk-icon-badge">
          <i className={model.icon} aria-hidden="true" />
        </span>
        <h3 className="talk-subheading">{model.title}</h3>
        {badge}
      </header>
      <dl className="talk-model-facts mb-0">
        <div>
          <dt>{copy.quality}</dt>
          <dd>{evaluation}</dd>
        </div>
        <div>
          <dt>{copy.cost}</dt>
          <dd>{cost}</dd>
        </div>
        <div>
          <dt>{copy.energy}</dt>
          {run && (
            <dd>
              {run.energy} · {number.format(run.input)} {copy.input} /{" "}
              {number.format(run.output)} {copy.output}
            </dd>
          )}
          {!run && <dd>{copy.noEnergy}</dd>}
        </div>
        <div>
          <dt>{copy.deployment}</dt>
          <dd>{model.deployment}</dd>
        </div>
      </dl>
      <SourceLink {...model.source} />
    </article>
  );
}
