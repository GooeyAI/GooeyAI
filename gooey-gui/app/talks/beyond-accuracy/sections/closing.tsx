import { useEffect, useRef, useState } from "react";
import { flagEmoji, formatWh } from "~/components/ecoScale";
import fallbackScreenshot from "../demo-fallback.svg";
import { QrCode } from "../QrCode";
import { formatInr, rateModel } from "../rating";
import { StarLabel, Stars } from "../StarLabel";
import type { SectionProps } from "../TalkDeck";
import { Build, useSectionKeys } from "../TalkDeck";
import type { LangId, TaskId } from "../talk-content";
import { talk } from "../talk-content";
import { TalkModelList } from "../TalkModelList";

/**
 * 11. Live demo: Enter (or the button) opens the demo URL in a new tab. B swaps in the
 * backup screenshot if the live app won't load.
 */
export function DemoSection({ active, fallback }: SectionProps) {
  const content = talk.sections.demo;
  const buttonRef = useRef<HTMLButtonElement>(null);
  const open = () => window.open(content.url, "_blank", "noopener");

  // on stage, the button holds focus so a clicker's Enter, or the presenter's, opens it
  useEffect(() => {
    if (active && !fallback) buttonRef.current?.focus({ preventScroll: true });
  }, [active, fallback]);

  useSectionKeys(active, (e) => {
    if (e.key !== "Enter" || document.activeElement === buttonRef.current)
      return;
    open();
    return true;
  });

  return (
    <>
      <h1 className="talk-heading">{content.heading}</h1>
      <button
        ref={buttonRef}
        type="button"
        className="gooey-model-btn gooey-model-btn-primary talk-demo-button"
        onClick={open}
      >
        <i
          className="fa-solid fa-arrow-up-right-from-square"
          aria-hidden="true"
        />
        {content.button}
      </button>
      <p className="talk-muted">{content.hint}</p>
      <p className="talk-source">{content.url}</p>
      {fallback && (
        <div className="talk-demo-fallback">
          <img src={fallbackScreenshot} alt={content.fallbackAlt} />
          <span className="gooey-model-chip talk-mark">
            {content.fallbackLabel}
          </span>
        </div>
      )}
    </>
  );
}

/**
 * 12. A star label for AI: three models' labels for a chosen task and language. 1-3 pick
 * the task; E / H / K the language.
 */
export function AiLabelSection({ active }: SectionProps) {
  const content = talk.sections.aiLabel;
  const [task, setTask] = useState<TaskId>(content.defaultTask);
  const [lang, setLang] = useState<LangId>(content.defaultLanguage);
  const language =
    talk.languages.find((l) => l.id === lang) ?? talk.languages[0];
  const models = content.modelIds.map(
    (id) => talk.models.find((m) => m.id === id) ?? talk.models[0]
  );

  useSectionKeys(active, (e) => {
    const pickedTask = content.tasks[Number(e.key) - 1];
    if (pickedTask) {
      setTask(pickedTask.id);
      return true;
    }
    const pickedLang = talk.languages.find(
      (l) => l.label[0].toLowerCase() === e.key.toLowerCase()
    );
    if (pickedLang) {
      setLang(pickedLang.id);
      return true;
    }
  });

  return (
    <>
      <h1 className="talk-heading">{content.heading}</h1>
      <div className="talk-ailabel-controls">
        <span className="talk-row">
          <span className="talk-muted">{content.taskLabel}</span>
          <span className="gooey-model-segmented">
            {content.tasks.map((t) => (
              <button
                key={t.id}
                type="button"
                aria-pressed={t.id === task}
                onClick={() => setTask(t.id)}
              >
                {t.label}
              </button>
            ))}
          </span>
        </span>
        <span className="talk-row">
          <span className="talk-muted">{content.languageLabel}</span>
          <span className="gooey-model-segmented">
            {talk.languages.map((l) => (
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
        </span>
      </div>
      <div className="talk-ailabel-grid" aria-live="polite">
        {models.map((model) => {
          const rating = rateModel(model, task, lang);
          return (
            <StarLabel
              key={model.id}
              title={model.label}
              subtitle={model.creator}
              stars={rating.overall}
              rows={[
                {
                  id: "quality",
                  label: `${content.rows.quality} ${language.label}`,
                  value: `${rating.quality} / 100`,
                  stars: rating.stars.quality,
                },
                {
                  id: "cost",
                  label: `${content.rows.cost} · ${content.rows.per1k}`,
                  value: formatInr(rating.inrPer1k),
                  stars: rating.stars.cost,
                },
                {
                  id: "energy",
                  label: `${content.rows.energy} · ${content.rows.per1k}`,
                  value: formatWh(rating.whPer1k),
                  stars: rating.stars.energy,
                },
                {
                  id: "sovereignty",
                  label: content.rows.sovereignty,
                  value: `${flagEmoji(model.countryCode)} ${model.builtIn}`,
                  stars: rating.stars.sovereignty,
                },
              ]}
            />
          );
        })}
      </div>
      <p className="talk-source">{content.assumptions}</p>
    </>
  );
}

/**
 * 13. Close: section 2's list, then re-sorted by the full label, the closing line, and a
 * QR code to gooey.ai.
 */
export function CloseSection({ build }: SectionProps) {
  const content = talk.sections.close;
  const ratings = new Map(
    talk.models.map((m) => [m.id, rateModel(m, content.task, content.language)])
  );
  const byAccuracy = [...talk.models].sort((a, b) => b.accuracy - a.accuracy);
  const byLabel = [...talk.models].sort(
    (a, b) =>
      ratings.get(b.id)!.score - ratings.get(a.id)!.score ||
      b.accuracy - a.accuracy
  );
  const resorted = build >= 1;
  return (
    <>
      <Build build={build} at={2} as="p" className="talk-heading">
        {content.line}
      </Build>
      <div className="talk-close">
        <TalkModelList
          order={resorted ? byLabel : byAccuracy}
          withMetrics
          overline={resorted ? content.overlineAfter : content.overlineBefore}
          score={(model) =>
            resorted ? (
              <Stars value={ratings.get(model.id)!.overall} />
            ) : (
              <span className="gooey-model-chip talk-tabular">
                {talk.sections.whichModel.accuracyLabel} {model.accuracy}
              </span>
            )
          }
        />
        <Build build={build} at={3} className="talk-close-side">
          <QrCode value={content.url} label={`QR code: ${content.urlText}`} />
          <a className="talk-close-link" href={content.url}>
            {content.urlText}
          </a>
          <span className="talk-lead">{content.thanks}</span>
        </Build>
      </div>
    </>
  );
}
