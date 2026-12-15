import clsx from "clsx";
import type { ComponentType } from "react";
import { useCallback, useEffect, useRef, useState } from "react";

/** What every section is rendered with. */
export type SectionProps = {
  /** the current build, 0 to `builds - 1`; past sections sit on their last build */
  build: number;
  active: boolean;
  /** the live demo's backup screenshot is showing (B) */
  fallback: boolean;
};

export type DeckSection = {
  id: string;
  title: string;
  /** how many states the section steps through before → moves on; 1 for none */
  builds: number;
  /** target time on the clock, "m:ss" */
  at: string;
  notes: readonly string[];
  /** still shows placeholder product data */
  todo?: boolean;
  center?: boolean;
  Component: ComponentType<SectionProps>;
};

// the stage's own size; it is zoomed to fit the screen (2x on 1920x1080)
const STAGE_W = 960;
const STAGE_H = 540;

const NEXT_KEYS = ["ArrowRight", " ", "PageDown"];
const PREV_KEYS = ["ArrowLeft", "PageUp", "Backspace"];

type Position = { section: number; build: number };

/**
 * A step-through talk: full-stage sections, each with builds. → / Space / PageDown go
 * forward a build, then a section; ← / PageUp / Backspace go back. N notes, F fullscreen,
 * O overview, T timer, B the demo's backup screenshot. ↑/↓, letters and digits are left to
 * the section on stage (see `useSectionKeys`).
 */
export function TalkDeck({
  sections,
  demoSectionId,
  todoMarks,
  todoLabel,
  durationMinutes,
}: {
  sections: DeckSection[];
  demoSectionId: string;
  todoMarks: boolean;
  todoLabel: string;
  durationMinutes: number;
}) {
  const [pos, setPos] = useState<Position>({ section: 0, build: 0 });
  const [notesOpen, setNotesOpen] = useState(false);
  const [timerShown, setTimerShown] = useState(false);
  const [overviewOpen, setOverviewOpen] = useState(false);
  const [fallback, setFallback] = useState(false);
  const scale = useStageScale();
  const elapsed = useElapsed(pos);

  useHashPosition(pos, setPos, sections);

  const step = useCallback(
    (by: 1 | -1) =>
      setPos((p) => {
        const builds = sections[p.section].builds;
        if (by > 0 && p.build < builds - 1) return { ...p, build: p.build + 1 };
        if (by < 0 && p.build > 0) return { ...p, build: p.build - 1 };
        const section = p.section + by;
        if (section < 0 || section >= sections.length) return p;
        // going back lands on the previous section's last build
        return { section, build: by > 0 ? 0 : sections[section].builds - 1 };
      }),
    [sections]
  );
  const jump = (section: number) => {
    setPos({ section, build: 0 });
    setOverviewOpen(false);
  };

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      // the overview takes every key while it's open
      if (overviewOpen) return;
      const key = e.key;
      if (NEXT_KEYS.includes(key) || PREV_KEYS.includes(key)) {
        // and keeps them from a focused slider or button
        e.preventDefault();
        step(NEXT_KEYS.includes(key) ? 1 : -1);
      } else if (key === "Home" || key === "End") {
        e.preventDefault();
        setPos({ section: key === "Home" ? 0 : sections.length - 1, build: 0 });
      } else if (key === "n" || key === "N") {
        setNotesOpen((open) => !open);
      } else if (key === "t" || key === "T") {
        setTimerShown((shown) => !shown);
      } else if (key === "o" || key === "O") {
        setOverviewOpen(true);
      } else if (key === "f" || key === "F") {
        toggleFullscreen();
      } else if (key === "b" || key === "B") {
        // on the demo it toggles; anywhere else it jumps there with the screenshot up
        const demo = sections.findIndex((s) => s.id === demoSectionId);
        if (pos.section === demo) {
          setFallback((on) => !on);
        } else {
          setFallback(true);
          setPos({ section: demo, build: 0 });
        }
      } else {
        return;
      }
      e.stopImmediatePropagation();
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [overviewOpen, step, sections, demoSectionId, pos.section]);

  const current = sections[pos.section];
  const totalSteps = sections.reduce((n, s) => n + s.builds, 0);
  const doneSteps =
    sections.slice(0, pos.section).reduce((n, s) => n + s.builds, 0) +
    pos.build +
    1;

  return (
    <div className="talk-viewport gooey-ds-page">
      <div
        className="talk-stage"
        style={{ zoom: scale }}
        aria-roledescription="presentation"
      >
        {sections.map((section, i) => {
          let build = 0;
          if (i === pos.section) build = pos.build;
          else if (i < pos.section) build = section.builds - 1;
          const active = i === pos.section;
          return (
            <section
              key={section.id}
              className={clsx(
                "talk-section",
                active && "talk-section-active",
                i < pos.section && "talk-section-before",
                section.center && "talk-section-center"
              )}
              aria-hidden={!active}
              aria-label={`${i + 1}. ${section.title}`}
            >
              <section.Component
                build={build}
                active={active}
                fallback={fallback}
              />
            </section>
          );
        })}

        {todoMarks && current.todo && (
          <span className="gooey-model-chip talk-mark talk-todo-mark">
            {todoLabel}
          </span>
        )}
        {timerShown && (
          <span
            className="gooey-model-chip talk-timer talk-tabular"
            aria-label="Elapsed time"
          >
            {formatClock(elapsed)} / {durationMinutes}:00
          </span>
        )}
        <div
          className="talk-progress"
          style={{ width: `${(doneSteps / totalSteps) * 100}%` }}
          role="progressbar"
          aria-valuemin={0}
          aria-valuemax={totalSteps}
          aria-valuenow={doneSteps}
          aria-label="Talk progress"
        />
        {notesOpen && (
          <SpeakerNotes sections={sections} pos={pos} elapsed={elapsed} />
        )}
        {overviewOpen && (
          <Overview
            sections={sections}
            current={pos.section}
            onJump={jump}
            onClose={() => setOverviewOpen(false)}
          />
        )}
      </div>
    </div>
  );
}

/**
 * Runs `handler` for keys pressed while `active`. Navigation keys never reach it. Return
 * true from the handler to claim the key.
 */
export function useSectionKeys(
  active: boolean,
  handler: (e: KeyboardEvent) => boolean | void
) {
  const ref = useRef(handler);
  ref.current = handler;
  useEffect(() => {
    if (!active) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      if (ref.current(e)) e.preventDefault();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [active]);
}

/** A build: shown from build `at` on, holding its space before then. */
export function Build({
  build,
  at,
  className,
  children,
  as: Tag = "div",
}: {
  build: number;
  at: number;
  className?: string;
  children: React.ReactNode;
  as?: "div" | "p" | "span" | "li";
}) {
  const shown = build >= at;
  return (
    <Tag
      className={clsx("talk-build", shown && "talk-build-shown", className)}
      aria-hidden={!shown}
    >
      {children}
    </Tag>
  );
}

/** Whether the viewer asked for less motion. */
export function prefersReducedMotion() {
  return (
    typeof window !== "undefined" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

function SpeakerNotes({
  sections,
  pos,
  elapsed,
}: {
  sections: DeckSection[];
  pos: Position;
  elapsed: number;
}) {
  const section = sections[pos.section];
  const next = sections[pos.section + 1];
  const late = elapsed > parseClock(section.at) + 60;
  return (
    <aside className="talk-notes" aria-label="Speaker notes">
      <div className="talk-notes-head">
        <span className="talk-eyebrow">
          {pos.section + 1} / {sections.length} · build {pos.build + 1} /{" "}
          {section.builds}
        </span>
        <strong>{section.title}</strong>
        <span className="gooey-model-chip talk-tabular">
          target {section.at}
        </span>
        <span
          className={clsx(
            "gooey-model-chip talk-tabular",
            late && "talk-notes-late"
          )}
        >
          elapsed {formatClock(elapsed)}
        </span>
        {next && (
          <span className="talk-muted" style={{ marginLeft: "auto" }}>
            Next: {next.title}
          </span>
        )}
      </div>
      <ul>
        {section.notes.map((note) => (
          <li key={note}>{note}</li>
        ))}
      </ul>
    </aside>
  );
}

function Overview({
  sections,
  current,
  onJump,
  onClose,
}: {
  sections: DeckSection[];
  current: number;
  onJump: (section: number) => void;
  onClose: () => void;
}) {
  const [focus, setFocus] = useState(current);
  const refs = useRef<Array<HTMLButtonElement | null>>([]);
  const columns = 5;

  useEffect(() => {
    refs.current[focus]?.focus({ preventScroll: true });
  }, [focus]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const moves: Record<string, number> = {
        ArrowRight: 1,
        ArrowLeft: -1,
        ArrowDown: columns,
        ArrowUp: -columns,
      };
      if (e.key in moves) {
        setFocus((f) =>
          Math.min(sections.length - 1, Math.max(0, f + moves[e.key]))
        );
      } else if (e.key === "Enter" || e.key === " ") {
        onJump(focus);
      } else if (e.key === "Escape" || e.key === "o" || e.key === "O") {
        onClose();
      } else {
        return;
      }
      e.preventDefault();
      e.stopImmediatePropagation();
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [focus, sections.length, onJump, onClose]);

  return (
    <div
      className="talk-overview"
      role="dialog"
      aria-modal="true"
      aria-label="All sections"
    >
      <span className="talk-eyebrow">
        Overview · arrows to move · Enter to jump · O to close
      </span>
      <div className="talk-overview-grid">
        {sections.map((section, i) => (
          <button
            key={section.id}
            ref={(el) => (refs.current[i] = el)}
            type="button"
            className={clsx(
              "talk-overview-card",
              i === current && "talk-overview-current"
            )}
            onClick={() => onJump(i)}
            onFocus={() => setFocus(i)}
          >
            <span className="talk-eyebrow">
              {i + 1} · {section.at}
            </span>
            {section.title}
          </button>
        ))}
      </div>
    </div>
  );
}

// the zoom that fits the 960x540 stage to the window
function useStageScale() {
  const [scale, setScale] = useState(1);
  useEffect(() => {
    const fit = () =>
      setScale(
        Math.min(window.innerWidth / STAGE_W, window.innerHeight / STAGE_H)
      );
    fit();
    window.addEventListener("resize", fit);
    return () => window.removeEventListener("resize", fit);
  }, []);
  return scale;
}

// seconds since the talk left the title (or since load, if it opened elsewhere)
function useElapsed(pos: Position) {
  const [start, setStart] = useState<number | null>(null);
  const [now, setNow] = useState(0);
  const started = start !== null;
  useEffect(() => {
    if (!started && (pos.section > 0 || pos.build > 0)) setStart(Date.now());
  }, [started, pos]);
  useEffect(() => {
    if (!started) return;
    const id = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, [started]);
  return started ? Math.max(0, Math.floor((now - start) / 1000)) : 0;
}

// keeps `#section.build` (1-based) in the URL, so a reload stays on the same step
function useHashPosition(
  pos: Position,
  setPos: (pos: Position) => void,
  sections: DeckSection[]
) {
  const read = useRef(false);
  useEffect(() => {
    const match = /^#(\d+)(?:\.(\d+))?$/.exec(window.location.hash);
    if (match) {
      const section = clamp(Number(match[1]) - 1, 0, sections.length - 1);
      const build = clamp(
        Number(match[2] ?? 1) - 1,
        0,
        sections[section].builds - 1
      );
      setPos({ section, build });
    }
    read.current = true;
  }, [setPos, sections]);
  useEffect(() => {
    if (!read.current) return;
    window.history.replaceState(
      null,
      "",
      `#${pos.section + 1}.${pos.build + 1}`
    );
  }, [pos]);
}

function toggleFullscreen() {
  const request = document.fullscreenElement
    ? document.exitFullscreen()
    : document.documentElement.requestFullscreen();
  // refused (e.g. no user gesture) - nothing to do on stage
  request?.catch(() => {});
}

function formatClock(seconds: number) {
  const m = Math.floor(seconds / 60);
  const s = String(seconds % 60).padStart(2, "0");
  return `${m}:${s}`;
}

function parseClock(clock: string) {
  const [m, s] = clock.split(":").map(Number);
  return m * 60 + s;
}

function clamp(n: number, min: number, max: number) {
  return Math.min(max, Math.max(min, Number.isFinite(n) ? n : min));
}
