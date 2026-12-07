import { useCallback, useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { createPortal } from "react-dom";
import type { WebsiteFile, WebsitePageProps } from "@gooey-types/website_props";
import type { CustomComponentProps } from "~/components";
import { GooeyTooltip } from "./GooeyTooltip";
import { TOPBAR_PAGE_ACTIONS_ID, TOPBAR_PAGE_TABS_ID } from "./RecipeTopBar";

// Mobile is a phone-width frame, centred
const MOBILE_WIDTH = 390;
// Full screen's exit button only shows once the mouse reaches the top edge: this strip of
// it, so it never covers the page's own controls. It goes this long after the mouse leaves.
const EXIT_EDGE_PX = 4;
const EXIT_HIDE_MS = 600;
// how long the passive "Press Esc" hint shows on entering full screen
const EXIT_HINT_MS = 2000;
// what the page's frame posts when Esc is pressed in it (see get_embeddable_html)
const FRAME_ESCAPE_MESSAGE = "gooey-website:escape";

// Files view highlights these, with the Prism the app already loads (see app.tsx), by
// file extension. Prism's names: markup is HTML.
const PRISM_LANGUAGES: Record<string, string> = {
  html: "markup",
  htm: "markup",
  css: "css",
  js: "javascript",
};

// the app caps a <pre>'s height; here the file view's own pane scrolls instead
const FILE_CODE_PRE_STYLE = { maxHeight: "none", overflow: "visible" };

type View = "desktop" | "mobile" | "files";
// in the top bar, or in the page's own row below lg, where the bar has no room for them
type Placement = "topbar" | "inline";

const VIEWS: { key: View; label: string; icon: string }[] = [
  { key: "desktop", label: "Desktop", icon: "fa-regular fa-display" },
  { key: "mobile", label: "Mobile", icon: "fa-regular fa-mobile" },
  { key: "files", label: "Files", icon: "fa-regular fa-folder" },
];

/** A website's body: the page in a sandboxed frame at desktop or phone width, or its
 *  files, and a full screen view without the Gooey chrome (`?view=full` opens in it).
 *  Its tabs and buttons go in the top bar; below lg, in a row above the page. */
export function WebsitePage({
  title,
  srcdoc,
  src,
  sandbox,
  allow,
  files,
  sandbox_path,
  empty_message,
}: CustomComponentProps & WebsitePageProps) {
  const [view, setView] = useState<View>("desktop");
  const [fullScreen, setFullScreen] = useState(false);
  // bumped to load the page again from the start
  const [frameKey, setFrameKey] = useState(0);
  const slots = useTopBarSlots();
  const exitFullScreen = useCallback(() => setFullScreen(false), []);

  useEffect(() => {
    if (new URLSearchParams(window.location.search).get("view") === "full") {
      setFullScreen(true);
    }
  }, []);

  const hasPage = Boolean(srcdoc || src);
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
    return <WebsiteFullScreen frame={frame} onExit={exitFullScreen} />;
  }

  const controls = (placement: Placement) => ({
    tabs: <ViewTabs view={view} onChange={setView} placement={placement} />,
    actions: (
      <PageActions
        src={src}
        hasPage={hasPage}
        placement={placement}
        onFullScreen={() => setFullScreen(true)}
        onReload={() => setFrameKey((key) => key + 1)}
      />
    ),
  });
  const topbar = controls("topbar");
  const inline = controls("inline");

  return (
    <div className="h-100 px-2 px-lg-0" style={{ minHeight: 0 }}>
      {slots.tabs && createPortal(topbar.tabs, slots.tabs)}
      {slots.actions && createPortal(topbar.actions, slots.actions)}
      <div className="d-flex flex-column h-100 border rounded-3 overflow-hidden bg-body">
        <div className="d-flex d-lg-none align-items-center gap-2 px-2 py-2 border-bottom">
          {inline.tabs}
          <div className="flex-grow-1" />
          {inline.actions}
        </div>
        <div className="flex-grow-1" style={{ minHeight: 0 }}>
          {view === "files" ? (
            <WebsiteFiles files={files} sandboxPath={sandbox_path} />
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

/** The top bar's slots for this page's tabs and buttons, once the bar has drawn them. */
function useTopBarSlots() {
  const [slots, setSlots] = useState<{
    tabs: HTMLElement | null;
    actions: HTMLElement | null;
  }>({ tabs: null, actions: null });

  // every render: the bar re-renders with the page, and may have swapped its elements
  useEffect(() => {
    const tabs = document.getElementById(TOPBAR_PAGE_TABS_ID);
    const actions = document.getElementById(TOPBAR_PAGE_ACTIONS_ID);
    setSlots((prev) =>
      prev.tabs === tabs && prev.actions === actions ? prev : { tabs, actions }
    );
  });
  return slots;
}

function ViewTabs({
  view,
  onChange,
  placement,
}: {
  view: View;
  onChange: (view: View) => void;
  placement: Placement;
}) {
  if (placement === "inline") {
    return (
      <div className="btn-group btn-group-sm" role="group" aria-label="View">
        {VIEWS.map(({ key, label, icon }) => (
          <button
            key={key}
            type="button"
            className={`btn ${view === key ? "btn-dark" : "btn-outline-secondary"}`}
            onClick={() => onChange(key)}
          >
            <i className={`${icon} me-1`} />
            {label}
          </button>
        ))}
      </div>
    );
  }
  // the bar's own tab style, so they read as the page's tabs
  return (
    <>
      {VIEWS.map(({ key, label, icon }) => (
        <GooeyTooltip key={key} content={label} placement="bottom" fitContent>
          <button
            type="button"
            className={`gooey-topbar-tab ${view === key ? "gooey-topbar-tab-active" : ""}`}
            onClick={() => onChange(key)}
            aria-pressed={view === key}
            aria-label={label}
          >
            <i className={`${icon} gooey-topbar-tab-icon`} />
            <span className="gooey-topbar-tab-label">{label}</span>
          </button>
        </GooeyTooltip>
      ))}
    </>
  );
}

/** Open in new tab, Full screen and Reload, as icon buttons named by their tooltips. */
function PageActions({
  src,
  hasPage,
  placement,
  onFullScreen,
  onReload,
}: {
  src?: string | null;
  hasPage: boolean;
  placement: Placement;
  onFullScreen: () => void;
  onReload: () => void;
}) {
  const className =
    placement === "topbar"
      ? "gooey-topbar-integration"
      : "btn btn-sm btn-outline-secondary";
  return (
    <>
      <PageAction
        label={
          src
            ? "Open in new tab, where the page can use the camera and microphone"
            : "Open in new tab"
        }
        icon="fa-arrow-up-right-from-square"
        className={className}
        href={src ?? undefined}
      />
      <PageAction
        label="Full screen"
        icon="fa-expand"
        className={className}
        onClick={hasPage ? onFullScreen : undefined}
      />
      <PageAction
        label="Reload the page"
        icon="fa-rotate-right"
        className={className}
        onClick={hasPage ? onReload : undefined}
      />
    </>
  );
}

/** A link with `href`, a button with `onClick`, and greyed out with neither. Disabled with
 *  aria-disabled rather than `disabled`, which would swallow the hover its tooltip needs. */
function PageAction({
  label,
  icon,
  className,
  href,
  onClick,
}: {
  label: string;
  icon: string;
  className: string;
  href?: string;
  onClick?: () => void;
}) {
  const content = <i className={`fa-regular ${icon}`} />;
  return (
    <GooeyTooltip content={label} placement="bottom" fitContent>
      {href ? (
        <a
          className={className}
          href={href}
          target="_blank"
          rel="noopener noreferrer"
          aria-label={label}
        >
          {content}
        </a>
      ) : (
        <button
          type="button"
          className={`${className} gooey-page-action`}
          onClick={onClick}
          aria-label={label}
          aria-disabled={!onClick}
        >
          {content}
        </button>
      )}
    </GooeyTooltip>
  );
}

/**
 * The page over the whole browser tab, without Gooey's chrome; the browser's own stays.
 * Esc exits, from this window or from inside the frame (which passes it up, since its key
 * presses never reach us). The exit button only shows while the mouse is at the top edge,
 * so it never sits on the page's own controls; a hint that takes no clicks says so at first.
 */
function WebsiteFullScreen({
  frame,
  onExit,
}: {
  frame: ReactNode;
  onExit: () => void;
}) {
  const hideTimer = useRef<ReturnType<typeof setTimeout>>();
  const [showExit, setShowExit] = useState(false);
  const [showHint, setShowHint] = useState(true);

  const revealExit = useCallback(() => {
    clearTimeout(hideTimer.current);
    setShowExit(true);
  }, []);
  const hideExit = useCallback(() => {
    clearTimeout(hideTimer.current);
    hideTimer.current = setTimeout(() => setShowExit(false), EXIT_HIDE_MS);
  }, []);

  useEffect(() => {
    const hintTimer = setTimeout(() => setShowHint(false), EXIT_HINT_MS);
    return () => {
      clearTimeout(hintTimer);
      clearTimeout(hideTimer.current);
    };
  }, []);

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
      {/* the mouse over the frame is the page's, not ours: this edge is where we see it */}
      <div
        className="position-absolute top-0 start-0 w-100"
        style={{ height: EXIT_EDGE_PX }}
        onMouseEnter={revealExit}
        onMouseLeave={hideExit}
      />
      <div
        className="position-absolute top-0 start-50 translate-middle-x mt-2 px-3 py-2 rounded-pill bg-dark text-white small"
        style={{
          opacity: showHint && !showExit ? 0.85 : 0,
          transition: "opacity 300ms ease",
          pointerEvents: "none",
        }}
      >
        Press Esc to exit full screen
      </div>
      {showExit && (
        <button
          type="button"
          className="position-absolute top-0 start-50 translate-middle-x mt-2 btn btn-sm btn-light border shadow-sm"
          onMouseEnter={revealExit}
          onMouseLeave={hideExit}
          onClick={onExit}
          title="Exit full screen (Esc)"
        >
          <i className="fa-regular fa-compress me-1" />
          Exit full screen
        </button>
      )}
    </div>,
    document.body
  );
}

function WebsiteFiles({
  files,
  sandboxPath,
}: {
  files: WebsiteFile[];
  sandboxPath?: string | null;
}) {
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
        {sandboxPath && <CopyPath path={sandboxPath} />}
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
            <span className="text-muted">
              {file.type_label} · {file.size_label}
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

/** A text file with line numbers, highlighted where its language is one we know. */
function FileCode({ path, code }: { path: string; code: string }) {
  const language = PRISM_LANGUAGES[path.split(".").pop()?.toLowerCase() ?? ""];
  const highlighted = useHighlightedCode(code, language);
  const lineCount = code.split("\n").length;

  // one block for the whole file, not a row per line, so a comment or string over several
  // lines is highlighted as one; the numbers are a column beside it, in the same line height
  return (
    <div className="d-flex font-monospace small" style={{ lineHeight: 1.5 }}>
      <pre
        className="m-0 px-3 text-muted text-end user-select-none flex-shrink-0"
        style={FILE_CODE_PRE_STYLE}
        aria-hidden="true"
      >
        {Array.from({ length: lineCount }, (_, i) => i + 1).join("\n")}
      </pre>
      <pre className="m-0 pe-3 flex-grow-1" style={FILE_CODE_PRE_STYLE}>
        {/* the theme's own font, size and white text shadow would put the lines out of
            step with the numbers, and its black text is unreadable in dark mode */}
        <code
          className={language ? `language-${language}` : undefined}
          style={{
            font: "inherit",
            lineHeight: "inherit",
            color: "inherit",
            textShadow: "none",
          }}
          {...(highlighted != null
            ? { dangerouslySetInnerHTML: { __html: highlighted } }
            : { children: code })}
        />
      </pre>
    </div>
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

/** The folder as a function sees it, to paste into a function's `site_dir` variable. */
function CopyPath({ path }: { path: string }) {
  const [copied, setCopied] = useState(false);
  const copy = () =>
    navigator.clipboard?.writeText(path).then(
      () => {
        setCopied(true);
        setTimeout(() => setCopied(false), 1500);
      },
      () => {}
    );
  return (
    <button
      type="button"
      className="btn btn-sm w-100 text-start text-muted border-0 mb-1"
      onClick={copy}
      title="Copy this folder's path, for a function's site_dir variable"
    >
      <i className="fa-regular fa-copy me-1" />
      <span className="font-monospace small">{copied ? "Copied" : path}</span>
    </button>
  );
}
