import { useNavigate } from "@remix-run/react";
import { useEffect, useRef, useState } from "react";
import { useDebouncedCallback } from "use-debounce";
import type {
  ArtifactCard,
  ArtifactGridProps,
} from "@gooey-types/artifact_props";
import type { CustomComponentProps } from "~/components";

// The thumbnail shows the page as a desktop browser would, scaled down to the card.
const THUMB_WIDTH = 1280;
const THUMB_HEIGHT = 800;

/** The Artifacts page: a workspace's artifacts, with search. */
export function ArtifactGrid({
  subtitle,
  new_href,
  search_value = "",
  cards,
  empty_message,
}: CustomComponentProps & ArtifactGridProps) {
  const navigate = useNavigate();
  const searchRef = useRef<HTMLInputElement>(null);
  const runSearch = useDebouncedCallback((q: string) => {
    // replace, so Back leaves the page instead of stepping through searches
    navigate(q ? `?${new URLSearchParams({ q })}` : "?", { replace: true });
  }, 400);

  // follow the address when something else changes it, but not over someone's typing
  useEffect(() => {
    const input = searchRef.current;
    if (input && input !== document.activeElement) input.value = search_value;
  }, [search_value]);

  return (
    <div className="d-flex flex-column gap-4 py-4 px-1">
      <div className="d-flex align-items-start justify-content-between gap-3 flex-wrap">
        <div>
          <h1 className="mb-1" style={{ fontSize: 32, fontWeight: 500 }}>
            Artifacts
          </h1>
          <div className="text-muted">{subtitle}</div>
        </div>
        <div className="d-flex align-items-center gap-2 flex-wrap">
          {/* Not a form of its own: the page is already inside the Gooey form. */}
          <div className="position-relative" style={{ minWidth: 240 }}>
            <i
              className="fa-regular fa-magnifying-glass text-muted position-absolute"
              style={{ left: 12, top: "50%", transform: "translateY(-50%)" }}
            />
            <input
              ref={searchRef}
              type="search"
              // the search is in the address, so typing needn't post the page's form
              data-submit-disabled
              defaultValue={search_value}
              onChange={(event) => runSearch(event.currentTarget.value.trim())}
              onKeyDown={(event) => {
                if (event.key !== "Enter") return;
                event.preventDefault();
                runSearch.flush();
              }}
              placeholder="Search..."
              className="form-control"
              style={{ paddingLeft: 36, borderRadius: 9, height: 38 }}
            />
          </div>
          <a
            href={new_href}
            className="btn btn-dark d-inline-flex align-items-center gap-2 fw-semibold"
            style={{ borderRadius: 9 }}
          >
            <i className="fa-regular fa-plus" />
            New
          </a>
        </div>
      </div>

      {cards.length ? (
        <div
          className="d-grid gap-3"
          style={{
            gridTemplateColumns: "repeat(auto-fill, minmax(240px, 1fr))",
          }}
        >
          {cards.map((card) => (
            <Card key={card.href} card={card} />
          ))}
        </div>
      ) : (
        <div className="text-muted py-5 text-center">{empty_message}</div>
      )}
    </div>
  );
}

function Card({ card }: { card: ArtifactCard }) {
  return (
    <a
      href={card.href}
      className="border rounded-3 bg-body overflow-hidden d-flex flex-column text-reset text-decoration-none"
    >
      <Thumbnail srcdoc={card.thumbnail_srcdoc} title={card.title} />
      <div className="d-flex flex-column gap-1 px-3 py-2 border-top">
        <span className="fw-semibold text-truncate">{card.title}</span>
        <div className="d-flex align-items-center justify-content-between gap-2 small text-muted">
          <span className="text-truncate">
            <i className="fa-regular fa-globe me-1" aria-hidden="true" />
            {card.meta}
          </span>
          {card.author_initial && (
            <span
              className="rounded-circle border d-inline-flex align-items-center justify-content-center flex-shrink-0"
              style={{ width: 20, height: 20, fontSize: 11 }}
              title={card.author_name}
            >
              {card.author_initial}
            </span>
          )}
        </div>
      </div>
    </a>
  );
}

function Thumbnail({
  srcdoc,
  title,
}: {
  srcdoc?: string | null;
  title: string;
}) {
  const boxRef = useRef<HTMLDivElement>(null);
  const [scale, setScale] = useState(0.2);
  useEffect(() => {
    const box = boxRef.current;
    if (!box) return;
    const observer = new ResizeObserver(([entry]) =>
      setScale(entry.contentRect.width / THUMB_WIDTH)
    );
    observer.observe(box);
    return () => observer.disconnect();
  }, []);
  return (
    <div
      ref={boxRef}
      className="position-relative overflow-hidden bg-body-tertiary"
      style={{ aspectRatio: `${THUMB_WIDTH} / ${THUMB_HEIGHT}` }}
    >
      {srcdoc ? (
        <iframe
          srcDoc={srcdoc}
          title={`Preview of ${title}`}
          tabIndex={-1}
          sandbox="allow-scripts"
          className="border-0 position-absolute top-0 start-0"
          style={{
            width: THUMB_WIDTH,
            height: THUMB_HEIGHT,
            transform: `scale(${scale})`,
            transformOrigin: "0 0",
            pointerEvents: "none",
            background: "#fff",
          }}
        />
      ) : (
        <div className="position-absolute top-50 start-50 translate-middle text-muted">
          <i className="fa-regular fa-globe fa-2x" aria-hidden="true" />
        </div>
      )}
    </div>
  );
}
