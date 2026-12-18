import { useEffect, useState } from "react";
import { talkChrome, talkSections, type SectionId } from "./article-content";

export type PresenterSnapshot = {
  type: "gooey-talk-state";
  section: SectionId;
  notes: boolean;
  timer: boolean;
  startedAt: number | null;
};

const presenterKeys: Record<string, string> = {
  n: "notes",
  t: "timer",
};

export function TalkPresenter() {
  const [snapshot, setSnapshot] = useState<PresenterSnapshot | null>(null);

  useEffect(() => {
    const opener = window.opener as Window | null;
    if (!opener) return;
    const origin = window.location.origin;
    const onMessage = (event: MessageEvent) => {
      if (event.origin !== origin || event.source !== opener) return;
      if (event.data?.type === "gooey-talk-state") setSnapshot(event.data);
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.repeat || event.altKey || event.ctrlKey || event.metaKey)
        return;
      const key = presenterKeys[event.key.toLowerCase()];
      if (!key) return;
      event.preventDefault();
      opener.postMessage({ type: "gooey-talk-command", key }, origin);
    };

    window.addEventListener("message", onMessage);
    window.addEventListener("keydown", onKey);
    opener.postMessage({ type: "gooey-talk-ready" }, origin);
    return () => {
      window.removeEventListener("message", onMessage);
      window.removeEventListener("keydown", onKey);
    };
  }, []);

  const section =
    talkSections.find(({ id }) => id === snapshot?.section) ?? talkSections[0];
  return (
    <main className="beyond-accuracy gooey-ds-page talk-presenter">
      <header className="d-flex align-items-center justify-content-between gap-3">
        <h1 className="talk-heading">{talkChrome.presenter}</h1>
        <button
          type="button"
          className="btn btn-outline-secondary m-0"
          onClick={() => window.close()}
        >
          {talkChrome.closePresenter}
        </button>
      </header>
      {!snapshot && <p>{talkChrome.waiting}</p>}
      {snapshot && !snapshot.notes && !snapshot.timer && (
        <p>{talkChrome.panelsHidden}</p>
      )}
      {snapshot?.timer && (
        <TalkTimer startedAt={snapshot.startedAt} target={section.time} />
      )}
      {snapshot?.notes && (
        <section className="talk-card">
          <div className="talk-caption">{section.time}</div>
          <h2>{section.title}</h2>
          <ul className="mb-0">
            {section.notes.map((note) => (
              <li key={note}>{note}</li>
            ))}
          </ul>
        </section>
      )}
      <p className="talk-caption mb-0">{talkChrome.controls}</p>
    </main>
  );
}

function TalkTimer({
  startedAt,
  target,
}: {
  startedAt: number | null;
  target: string;
}) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    if (startedAt === null) return;
    setNow(Date.now());
    const interval = window.setInterval(() => setNow(Date.now()), 250);
    return () => window.clearInterval(interval);
  }, [startedAt]);

  let seconds = 0;
  if (startedAt !== null)
    seconds = Math.max(0, Math.floor((now - startedAt) / 1000));
  const elapsed = `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
  return (
    <section className="talk-card d-flex align-items-baseline justify-content-between gap-3">
      <div>
        <div className="talk-caption">{talkChrome.elapsed}</div>
        <output className="talk-timer">{elapsed}</output>
      </div>
      <span className="talk-caption">
        {talkChrome.target} {target}
      </span>
    </section>
  );
}
