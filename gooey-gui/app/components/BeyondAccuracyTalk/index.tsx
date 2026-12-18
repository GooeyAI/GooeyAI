import { useSearchParams } from "@remix-run/react";
import { useEffect, useRef, useState, type RefObject } from "react";
import { talkSections } from "./article-content";
import { Close, Hero, Measure, Work } from "./ArticleSections";
import { Compare, EcoCost, Sovereignty } from "./EcoCostArticle";
import { TalkPresenter, type PresenterSnapshot } from "./TalkPresenter";

const sections = {
  hero: Hero,
  work: Work,
  measure: Measure,
  ecocost: EcoCost,
  sovereignty: Sovereignty,
  compare: Compare,
  close: Close,
};

export function BeyondAccuracyTalk() {
  const [params] = useSearchParams();
  if (params.has("presenter")) return <TalkPresenter />;
  return <TalkArticle />;
}

function TalkArticle() {
  const article = useRef<HTMLElement>(null);
  useArticleMotion(article);
  usePresenter(article);
  return (
    <main className="beyond-accuracy gooey-ds-page" ref={article}>
      {talkSections.map(({ id, title }) => {
        const Content = sections[id];
        return (
          <section
            className="talk-section"
            key={id}
            id={id}
            aria-label={title}
            data-section={id}
          >
            <div className="talk-section-content">
              <Content />
            </div>
          </section>
        );
      })}
    </main>
  );
}

function useArticleMotion(article: RefObject<HTMLElement>) {
  useEffect(() => {
    if (!article.current || !("IntersectionObserver" in window)) return;
    const observer = new IntersectionObserver(
      (entries) => {
        for (const { isIntersecting, target } of entries) {
          if (!isIntersecting) continue;
          observer.unobserve(target);
          target.classList.add("talk-entered");
        }
      },
      { rootMargin: "0px 0px -12% 0px" }
    );
    for (const section of article.current.querySelectorAll(
      ".talk-section-content"
    )) {
      observer.observe(section);
    }
    return () => observer.disconnect();
  }, [article]);
}

function usePresenter(article: RefObject<HTMLElement>) {
  const presenter = useRef<Window | null>(null);
  const startedAt = useRef<number | null>(null);
  const [panels, setPanels] = useState({ notes: false, timer: false });

  useEffect(() => {
    const publish = () => {
      if (window.scrollY > 0) startedAt.current ??= Date.now();
      if (!presenter.current || presenter.current.closed) return;
      const current = sectionAtReadingLine(article.current);
      const snapshot: PresenterSnapshot = {
        type: "gooey-talk-state",
        section: current,
        ...panels,
        startedAt: startedAt.current,
      };
      presenter.current.postMessage(snapshot, window.location.origin);
    };

    const toggle = (panel: "notes" | "timer") => {
      if (!presenter.current || presenter.current.closed) {
        const url = new URL(window.location.href);
        url.hash = "";
        url.searchParams.set("presenter", "");
        presenter.current = window.open(
          url,
          "_blank",
          "popup,width=600,height=720"
        );
        if (!presenter.current) return;
        setPanels({ notes: panel === "notes", timer: panel === "timer" });
        return;
      }
      setPanels((current) => ({ ...current, [panel]: !current[panel] }));
    };

    const onMessage = (event: MessageEvent) => {
      if (
        event.origin !== window.location.origin ||
        event.source !== presenter.current
      )
        return;
      if (event.data?.type === "gooey-talk-ready") publish();
      if (event.data?.type !== "gooey-talk-command") return;
      if (event.data.key === "notes" || event.data.key === "timer")
        toggle(event.data.key);
    };

    const onKey = (event: KeyboardEvent) => {
      if (
        event.defaultPrevented ||
        event.repeat ||
        event.metaKey ||
        event.ctrlKey ||
        event.altKey
      )
        return;
      if (
        event.target instanceof HTMLElement &&
        event.target.closest(
          "textarea, [contenteditable=true], input:not([type=range],[type=radio],[type=checkbox])"
        )
      )
        return;
      switch (event.key.toLowerCase()) {
        case "n":
          toggle("notes");
          break;
        case "t":
          toggle("timer");
          break;
        case "f":
          void toggleFullscreen();
          break;
      }
    };

    publish();
    window.addEventListener("scroll", publish, { passive: true });
    window.addEventListener("resize", publish);
    window.addEventListener("message", onMessage);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("scroll", publish);
      window.removeEventListener("resize", publish);
      window.removeEventListener("message", onMessage);
      window.removeEventListener("keydown", onKey);
    };
  }, [article, panels]);
}

function sectionAtReadingLine(
  article: HTMLElement | null
): PresenterSnapshot["section"] {
  if (
    article &&
    article.getBoundingClientRect().bottom <= window.innerHeight + 1
  ) {
    return "close";
  }
  let current: PresenterSnapshot["section"] = "hero";
  for (const { id } of talkSections) {
    const node = article?.querySelector(`#${id}`);
    if (!node || node.getBoundingClientRect().top > window.innerHeight * 0.33)
      break;
    current = id;
  }
  return current;
}

async function toggleFullscreen() {
  try {
    if (document.fullscreenElement) await document.exitFullscreen();
    else await document.documentElement.requestFullscreen();
  } catch {
    // Fullscreen may be disabled in an embedded preview.
  }
}
