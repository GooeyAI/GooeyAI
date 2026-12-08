import { useCallback, useEffect, useState } from "react";
import type { ReactNode } from "react";
import { createPortal } from "react-dom";
import type {
  ArtifactFile,
  ArtifactPageProps,
} from "@gooey-types/artifact_props";
import type { CustomComponentProps } from "~/components";
import { useProvidePageControls } from "./RecipeTopBar/pageControls";

// Mobile is a phone-width frame, centred
const MOBILE_WIDTH = 390;
// Full screen's exit button only shows once the mouse reaches this strip at the top edge,
// so it never covers the page's own controls
const EXIT_EDGE_PX = 4;
// what the page's frame posts when Esc is pressed in it (see get_embeddable_html)
const FRAME_ESCAPE_MESSAGE = "gooey-artifact:escape";

// Files view highlights these, with the Prism the app already loads (see app.tsx), by
// file extension. Prism's names: markup is HTML.
const PRISM_LANGUAGES: Record<string, string> = {
  html: "markup",
  htm: "markup",
  css: "css",
  js: "javascript",
};

type View = "desktop" | "mobile" | "files";

const VIEWS: { key: View; label: string; icon: string }[] = [
  { key: "desktop", label: "Desktop", icon: "fa-regular fa-display" },
  { key: "mobile", label: "Mobile", icon: "fa-regular fa-mobile" },
  { key: "files", label: "Files", icon: "fa-regular fa-folder" },
];

/** An artifact's body: the page in a sandboxed frame at desktop or phone width, or its
 *  files, and a full screen view without the Gooey chrome (`?view=full` opens in it). Its tabs and buttons go in
 *  the top bar, which lists them in its menu below lg. */
export function ArtifactPage({
  title,
  srcdoc,
  src,
  sandbox,
  allow,
  files,
  empty_message,
}: CustomComponentProps & ArtifactPageProps) {
  const [view, setView] = useState<View>("desktop");
  const [fullScreen, setFullScreenState] = useState(false);
  // bumped to load the page again from the start
  const [frameKey, setFrameKey] = useState(0);
  // full screen is in the address as `?view=full`, so the link opens it full screen
  const setFullScreen = useCallback((on: boolean) => {
    setFullScreenState(on);
    const url = new URL(window.location.href);
    if (on) url.searchParams.set("view", "full");
    else url.searchParams.delete("view");
    // not a navigation: the page around the frame stays as it is
    window.history.replaceState(window.history.state, "", url);
  }, []);
  const exitFullScreen = useCallback(
    () => setFullScreen(false),
    [setFullScreen]
  );

  useEffect(() => {
    if (new URLSearchParams(window.location.search).get("view") === "full") {
      setFullScreenState(true);
    }
  }, []);

  const hasPage = Boolean(srcdoc || src);
  useProvidePageControls([
    ...VIEWS.map(({ key, label, icon }) => ({
      key,
      kind: "tab" as const,
      label,
      iconClass: icon,
      active: view === key,
      onPick: () => setView(key),
    })),
    {
      key: "open",
      kind: "action",
      // the frame can't use the camera or microphone; the page in its own tab can
      label: "Open in new tab",
      iconClass: "fa-regular fa-arrow-up-right-from-square",
      href: src ?? undefined,
      disabled: !src,
    },
    {
      key: "full-screen",
      kind: "action",
      label: "Full screen",
      iconClass: "fa-regular fa-expand",
      onPick: () => setFullScreen(true),
      disabled: !hasPage,
    },
    {
      key: "reload",
      kind: "action",
      label: "Reload the page",
      iconClass: "fa-regular fa-rotate-right",
      onPick: () => setFrameKey((key) => key + 1),
      disabled: !hasPage,
    },
  ]);
  const frame = hasPage ? (
    <iframe
      key={frameKey}
      // when set, the browser shows this instead of src, so the frame never hits an expired link
      srcDoc={srcdoc ?? undefined}
      src={srcdoc ? undefined : (src ?? undefined)}
      title={title}
      className="w-100 h-100 border-0 d-block"
      style={{ background: "#fff" }}
      sandbox={sandbox}
      allow={allow}
      allowFullScreen
    />
  ) : (
    <div className="d-flex align-items-center justify-content-center h-100 text-muted p-4 text-center">
      {empty_message}
    </div>
  );

  if (fullScreen) {
    return <ArtifactFullScreen frame={frame} onExit={exitFullScreen} />;
  }

  return (
    <div className="h-100 px-2 px-lg-0" style={{ minHeight: 0 }}>
      <div className="d-flex flex-column h-100 border rounded-3 overflow-hidden bg-body">
        <div className="flex-grow-1" style={{ minHeight: 0 }}>
          {view === "files" ? (
            <ArtifactFiles files={files} />
          ) : view === "mobile" ? (
            <div
              className="d-flex justify-content-center h-100 py-3"
              style={{ background: "var(--bs-tertiary-bg, #f3f4f6)" }}
            >
              <div
                className="border rounded-4 overflow-hidden shadow-sm bg-white"
                style={{
                  width: MOBILE_WIDTH,
                  maxWidth: "100%",
                  height: "100%",
                }}
              >
                {frame}
              </div>
            </div>
          ) : (
            frame
          )}
        </div>
      </div>
    </div>
  );
}

/**
 * The page over the whole browser tab, without Gooey's chrome; the browser's own stays.
 * Esc exits, from this window or from inside the frame (which passes it up, since its key
 * presses never reach us). The exit button only shows while the mouse is at the top edge.
 */
function ArtifactFullScreen({
  frame,
  onExit,
}: {
  frame: ReactNode;
  onExit: () => void;
}) {
  const [showExit, setShowExit] = useState(false);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onExit();
    };
    const onMessage = (event: MessageEvent) => {
      if (event.data === FRAME_ESCAPE_MESSAGE) onExit();
    };
    window.addEventListener("keydown", onKey);
    window.addEventListener("message", onMessage);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("message", onMessage);
    };
  }, [onExit]);

  // portalled: the workspace pane is transformed, which would pin a fixed child to the
  // pane instead of the window (full screen only turns on after mount, so body exists)
  return createPortal(
    <div
      className="position-fixed top-0 start-0 w-100 h-100 bg-white"
      style={{ zIndex: 1080 }}
    >
      {frame}
      {/* the mouse over the frame is the page's, not ours: this edge is where we see it,
          and it grows to hold the button, so moving onto the button keeps it shown */}
      <div
        className="position-absolute top-0 start-0 w-100 d-flex justify-content-center"
        style={{ minHeight: EXIT_EDGE_PX }}
        onMouseEnter={() => setShowExit(true)}
        onMouseLeave={() => setShowExit(false)}
      >
        {showExit && (
          <button
            type="button"
            className="my-2 btn btn-sm btn-light border shadow-sm"
            onClick={onExit}
            title="Exit full screen (Esc)"
          >
            <i className="fa-regular fa-compress me-1" />
            Exit full screen
          </button>
        )}
      </div>
    </div>,
    document.body
  );
}

function ArtifactFiles({ files }: { files: ArtifactFile[] }) {
  const [path, setPath] = useState(files[0]?.path);
  const file = files.find((entry) => entry.path === path) ?? files[0];

  return (
    <div
      className="d-flex bg-body overflow-hidden h-100"
      style={{ minHeight: 0 }}
    >
      <div
        className="border-end bg-body-tertiary p-2 overflow-auto flex-shrink-0"
        style={{ width: 220 }}
      >
        {files.map((entry) => (
          <button
            key={entry.path}
            type="button"
            onClick={() => setPath(entry.path)}
            className={`btn btn-sm w-100 d-flex align-items-center gap-2 text-start rounded-2 border-0 ${
              entry.path === file?.path ? "bg-body-secondary" : ""
            }`}
          >
            <i className="fa-regular fa-file-lines" aria-hidden="true" />
            <span className="flex-grow-1 text-truncate">{entry.path}</span>
            <span className="text-muted small">{entry.size_label}</span>
          </button>
        ))}
      </div>
      <div className="d-flex flex-column flex-grow-1" style={{ minWidth: 0 }}>
        {file && (
          <div className="d-flex align-items-center gap-3 border-bottom px-3 py-2 small">
            <span className="fw-semibold flex-grow-1 text-truncate">
              {file.path}
            </span>
            {file.download_url && (
              <a
                href={file.download_url}
                className="text-reset text-decoration-none"
              >
                <i className="fa-regular fa-download me-1" />
                Download
              </a>
            )}
          </div>
        )}
        <div className="flex-grow-1 overflow-auto" style={{ minHeight: 0 }}>
          {file?.content != null ? (
            <FileCode path={file.path} code={file.content} />
          ) : (
            <div className="text-muted p-4">
              {file
                ? "This file can't be shown here; download it to look at it."
                : "No files yet."}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

/** A text file, highlighted where its language is one we know. */
function FileCode({ path, code }: { path: string; code: string }) {
  const language = PRISM_LANGUAGES[path.split(".").pop()?.toLowerCase() ?? ""];
  const highlighted = useHighlightedCode(code, language);

  // the app caps a <pre>'s height; here the file view's own pane scrolls instead
  return (
    <pre
      className="m-0 p-3 small"
      style={{ maxHeight: "none", overflow: "visible" }}
    >
      {/* the theme's white text shadow and black text are unreadable in dark mode */}
      <code
        className={language ? `language-${language}` : undefined}
        style={{ color: "inherit", textShadow: "none" }}
        {...(highlighted != null
          ? { dangerouslySetInnerHTML: { __html: highlighted } }
          : { children: code })}
      />
    </pre>
  );
}

/** `code` as Prism's highlighted HTML (which escapes it), or null before the language
 *  has loaded or for a language we don't highlight, to show as plain text. */
function useHighlightedCode(code: string, language?: string): string | null {
  const [highlighted, setHighlighted] = useState<string | null>(null);

  useEffect(() => {
    setHighlighted(null);
    const Prism = (window as { Prism?: any }).Prism;
    if (!language || !Prism) return;
    let cancelled = false;
    const highlight = () => {
      const grammar = Prism.languages[language];
      if (cancelled || !grammar) return;
      if (language === "markup") inlineStyleAndScript(Prism);
      setHighlighted(Prism.highlight(code, grammar, language));
    };
    // the autoloader fetches grammars as they're asked for; HTML's <style> and <script>
    // are only highlighted once CSS and JS have loaded too
    const autoloader = Prism.plugins?.autoloader;
    if (autoloader) {
      autoloader.loadLanguages(["markup", "css", "javascript"], highlight);
    } else {
      highlight();
    }
    return () => {
      cancelled = true;
    };
  }, [code, language]);

  return highlighted;
}

/** CSS and JS only add themselves to HTML's <style> and <script> when they load after
 *  HTML, and the autoloader may load them in either order. */
function inlineStyleAndScript(Prism: any) {
  const markup = Prism.languages.markup;
  if (!markup.style && Prism.languages.css) {
    markup.tag.addInlined("style", "css");
  }
  if (!markup.script && Prism.languages.javascript) {
    markup.tag.addInlined("script", "javascript");
  }
}
