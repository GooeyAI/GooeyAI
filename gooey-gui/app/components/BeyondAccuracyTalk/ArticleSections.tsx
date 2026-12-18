import { storyContent, talkChrome, talkSections } from "./article-content";

export function Hero() {
  const { kicker, title, byline, event, scorecard } = storyContent.hero;
  return (
    <header className="talk-hero">
      <div className="talk-hero-copy talk-stack">
        <img
          className="talk-logo"
          src={talkChrome.logo}
          alt={talkChrome.brand}
        />
        <h1 className="talk-display">
          <span className="talk-gradient-text">{kicker}</span>
          <span className="d-block">{title}</span>
        </h1>
        <div>
          <p className="talk-byline mb-1">{byline}</p>
          <p className="talk-caption mb-0">{event}</p>
        </div>
        <Contents />
      </div>
      <figure className="talk-scorecard mb-0" aria-label={scorecard.title}>
        <figcaption className="talk-eyebrow">{scorecard.title}</figcaption>
        <ul className="list-unstyled mb-0">
          {scorecard.rows.map(({ label, icon, known }, index) => (
            <li
              key={label}
              className="talk-scorecard-row"
              data-known={known}
              style={{ animationDelay: `${index * 140}ms` }}
            >
              <i className={icon} aria-hidden="true" />
              <span>{label}</span>
              {known && (
                <span className="talk-chip talk-chip-ok">
                  <i className="fa-solid fa-check" aria-hidden="true" />
                  {scorecard.known}
                </span>
              )}
              {!known && (
                <span className="talk-chip talk-chip-missing">
                  <i className="fa-solid fa-question" aria-hidden="true" />
                  {scorecard.unknown}
                </span>
              )}
            </li>
          ))}
        </ul>
      </figure>
    </header>
  );
}

export function Work() {
  const copy = storyContent.work;
  const { agent } = copy;
  return (
    <div className="talk-stack">
      <SectionHeading title={copy.title} intro={copy.intro} />
      <div className="talk-work-grid">
        <a className="talk-agent-card" href={agent.href}>
          <span className="talk-icon-badge talk-icon-badge-lg">
            <i className={agent.icon} aria-hidden="true" />
          </span>
          <span className="talk-eyebrow">{agent.tagline}</span>
          <span className="talk-agent-title">{agent.title}</span>
          <span className="talk-agent-description">{agent.description}</span>
          <span className="talk-agent-features">
            {agent.features.map(({ icon, label }) => (
              <span className="talk-chip" key={label}>
                <i className={icon} aria-hidden="true" />
                {label}
              </span>
            ))}
          </span>
        </a>
        <div className="talk-work-side">
          {copy.cards.map(({ title, description, href, icon }) => (
            <a className="talk-card talk-tool-card" href={href} key={href}>
              <span className="talk-icon-badge">
                <i className={icon} aria-hidden="true" />
              </span>
              <span>
                <span className="talk-tool-title">{title}</span>
                <span className="talk-tool-description">{description}</span>
              </span>
            </a>
          ))}
        </div>
      </div>
      <dl className="talk-stats">
        {copy.stats.map(({ value, label, source }) => (
          <div className="talk-stat" key={label}>
            <dt className="talk-stat-value">{value}</dt>
            <dd className="mb-0">
              {label}
              <SourceLink {...source} />
            </dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

export function Measure() {
  const copy = storyContent.measure;
  return (
    <div className="talk-stack talk-measure">
      <blockquote className="talk-statement mb-0">
        <p className="talk-display mb-0">{copy.title}</p>
        <footer>
          <SourceLink label={copy.attribution} url={copy.url} />
        </footer>
      </blockquote>
      <p className="talk-prose mb-0">{copy.copy}</p>
      <ol className="talk-columns-graphic list-unstyled mb-0">
        {copy.columns.map(({ label, icon, ranked }) => (
          <li key={label} data-ranked={ranked}>
            <i className={icon} aria-hidden="true" />
            <strong>{label}</strong>
            <span className="talk-caption">
              {ranked && copy.ranked}
              {!ranked && copy.unranked}
            </span>
            <span className="talk-column-bars" aria-hidden="true">
              <span />
              <span />
              <span />
            </span>
          </li>
        ))}
      </ol>
    </div>
  );
}

export function Close() {
  const copy = storyContent.close;
  return (
    <footer className="talk-hero talk-close">
      <div className="talk-hero-copy talk-stack">
        <img
          className="talk-logo"
          src={talkChrome.logo}
          alt={talkChrome.brand}
        />
        <h2 className="talk-display">
          <span className="d-block">{copy.kicker}</span>
          <span className="talk-gradient-text">{copy.title}</span>
        </h2>
        <ol className="talk-close-questions mb-0">
          {copy.questions.map((question) => (
            <li key={question}>{question}</li>
          ))}
        </ol>
      </div>
      <a className="talk-qr-card" href={copy.link}>
        <img className="talk-qr" src={copy.qr} alt={copy.qrAlt} />
        <span>{copy.linkLabel}</span>
      </a>
    </footer>
  );
}

export function SectionHeading({
  title,
  intro,
}: {
  title: string;
  intro?: string;
}) {
  return (
    <div className="talk-section-heading">
      <h2 className="talk-heading">{title}</h2>
      {intro && <p className="talk-prose mb-0">{intro}</p>}
    </div>
  );
}

export function SourceLink({ label, url }: { label: string; url: string }) {
  return (
    <a className="talk-source" href={url}>
      {label}
      <i
        className="fa-solid fa-arrow-up-right-from-square"
        aria-hidden="true"
      />
    </a>
  );
}

function Contents() {
  return (
    <nav className="talk-contents" aria-label={talkChrome.contents}>
      {talkSections.map(
        ({ id, nav }) =>
          nav && (
            <a key={id} href={`#${id}`}>
              {nav}
            </a>
          )
      )}
    </nav>
  );
}
