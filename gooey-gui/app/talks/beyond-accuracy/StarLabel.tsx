import clsx from "clsx";
import type { ReactNode } from "react";

export type StarLabelRow = {
  id: string;
  label: ReactNode;
  value: ReactNode;
  /** a 1-5 rating drawn at the end of the row */
  stars?: number;
  /** a call-out shown under the row when the label's annotations are on */
  annotation?: ReactNode;
};

/**
 * An Indian star-label style card: a dark header, a row of 1-5 stars, then labelled rows.
 * The same card is the AC label (section 7), the timeline's re-rated AC (section 9) and the
 * AI label (section 12), so the rhyme between them is visual.
 */
export function StarLabel({
  title,
  subtitle,
  stars,
  starsShown = true,
  rows,
  rowsShown = rows.length,
  annotationsShown = false,
  footnote,
}: {
  title: ReactNode;
  subtitle?: ReactNode;
  stars: number;
  starsShown?: boolean;
  rows: StarLabelRow[];
  /** builds: how many rows are visible, in order */
  rowsShown?: number;
  annotationsShown?: boolean;
  footnote?: ReactNode;
}) {
  return (
    <figure className="talk-label">
      <header className="talk-label-head">
        <div className="talk-label-title">{title}</div>
        {subtitle && <div className="talk-label-subtitle">{subtitle}</div>}
      </header>
      <div
        className={clsx("talk-label-stars", !starsShown && "talk-label-hidden")}
      >
        <Stars value={stars} />
      </div>
      {rows.length > 0 && (
        <dl className="talk-label-rows">
          {rows.map((row, i) => (
            <div
              key={row.id}
              className={clsx(
                "talk-label-row",
                i >= rowsShown && "talk-label-hidden"
              )}
              aria-hidden={i >= rowsShown}
            >
              <dt>{row.label}</dt>
              <dd>
                {row.value}
                {row.stars !== undefined && <Stars value={row.stars} />}
              </dd>
              {row.annotation && (
                <div
                  className={clsx(
                    "talk-label-annotation",
                    !annotationsShown && "talk-label-hidden"
                  )}
                  aria-hidden={!annotationsShown}
                >
                  <i className="fa-solid fa-arrow-right" aria-hidden="true" />
                  {row.annotation}
                </div>
              )}
            </div>
          ))}
        </dl>
      )}
      {footnote && (
        <figcaption className="talk-label-foot">{footnote}</figcaption>
      )}
    </figure>
  );
}

/** Five stars, `value` of them filled; a change of `value` fades between them. */
export function Stars({ value }: { value: number }) {
  return (
    <span
      className="talk-stars"
      role="img"
      aria-label={`${value} out of 5 stars`}
    >
      {[1, 2, 3, 4, 5].map((n) => (
        <i
          key={n}
          className={clsx(
            "talk-star",
            n <= value ? "fa-solid fa-star talk-star-on" : "fa-regular fa-star"
          )}
          aria-hidden="true"
        />
      ))}
    </span>
  );
}
